"""美团招聘公开 JSON 源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.meituan_source as meituan_source
from findjobs.job_source import MeituanJobSource, job_key
from findjobs.meituan_source import MEITUAN_API_URL, MEITUAN_UA, MeituanApiSource, _iso_time

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(meituan_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status=200, payload=None, json_error=False):
        self.status_code = status
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError('not json')
        return self._payload


class _FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None, **_kw):
        self.calls.append({'url': url, 'json': json, 'timeout': timeout, 'headers': headers or {}})
        page = (json or {}).get('page', {}).get('pageNo')
        item = self.routes.get((url, page), self.routes.get(url, _FakeResp(500)))
        if isinstance(item, list):
            assert item, f'no fake responses left for {url} page {page}'
            item = item.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _raw(job_id='4697320043', title='AI全栈工程师', **over):
    job = {
        'jobUnionId': job_id,
        'name': title,
        'jobFamily': '技术类',
        'jobFamilyGroup': '软件',
        'cityList': [{'name': '北京市'}, {'name': '上海市'}, {'name': '北京市'}],
        'jobDuty': '岗位职责\n1. 参与 AI 应用开发。',
        'jobRequirement': '岗位要求\n1. 本科及以上学历。',
        'refreshTime': 1786960999000,
        'firstPostTime': None,
        'projectName': None,
    }
    job.update(over)
    return job


def _payload(page_no=1, jobs=None, total_page=2, total_count=21, status=1):
    return {
        'status': status,
        'message': '成功',
        'data': {
            'list': jobs if jobs is not None else [],
            'page': {
                'pageNo': page_no,
                'pageSize': 20,
                'totalPage': total_page,
                'totalCount': total_count,
            },
        },
    }


def test_fetch_paginates_with_nested_page_and_normalizes_fields():
    session = _FakeSession({
        (MEITUAN_API_URL, 1): _FakeResp(200, _payload(1, [_raw(), _raw('4697280304', 'AI后端开发工程师')], total_page=2, total_count=21)),
        (MEITUAN_API_URL, 2): _FakeResp(200, _payload(2, [_raw('5000372611', '产品经理')], total_page=2, total_count=21)),
    })
    source = MeituanApiSource(limit=5, session=session, request_interval=0)

    jobs = source.fetch()

    assert [j['job_id'] for j in jobs] == ['MT_4697320043', 'MT_4697280304', 'MT_5000372611']
    first = jobs[0]
    assert RAW_KEYS <= set(first)
    assert first['company_name'] == '美团'
    assert first['job_title'] == 'AI全栈工程师'
    assert first['category'] == '技术类 / 软件'
    assert first['location'] == '北京市, 上海市'
    assert first['job_description'] == '岗位职责 1. 参与 AI 应用开发。'
    assert first['job_requirements'] == '岗位要求 1. 本科及以上学历。'
    assert first['apply_url'] == 'https://zhaopin.meituan.com/web/position/detail?jobUnionId=4697320043'
    assert first['source_url'] == first['apply_url']
    assert first['publication_date'] == '2026-08-17T10:03:19Z'
    assert first['updated_at'] == '2026-08-17T10:03:19Z'
    assert job_key(first) == '美团|MT_4697320043'
    assert [c['json'] for c in session.calls] == [
        {'page': {'pageNo': 1, 'pageSize': 20}},
        {'page': {'pageNo': 2, 'pageSize': 20}},
    ]
    assert all(c['url'] == MEITUAN_API_URL for c in session.calls)
    assert session.headers['User-Agent'] == MEITUAN_UA
    assert session.calls[0]['headers']['Referer'] == 'https://zhaopin.meituan.com/web/social'


def test_duplicate_page_stops_instead_of_looping_forever():
    session = _FakeSession({
        (MEITUAN_API_URL, 1): _FakeResp(200, _payload(1, [_raw()], total_page=5, total_count=100)),
        (MEITUAN_API_URL, 2): _FakeResp(200, _payload(2, [_raw()], total_page=5, total_count=100)),
    })
    source = MeituanApiSource(limit=10, session=session, request_interval=0)

    assert len(source.fetch()) == 1
    assert len(session.calls) == 2


def test_total_page_stops_pagination_without_next_request():
    session = _FakeSession({
        (MEITUAN_API_URL, 1): _FakeResp(200, _payload(1, [_raw()], total_page=1, total_count=1)),
    })
    source = MeituanApiSource(limit=10, session=session, request_interval=0)

    assert len(source.fetch()) == 1
    assert len(session.calls) == 1


def test_retries_server_and_transport_errors_then_succeeds():
    session = _FakeSession({
        (MEITUAN_API_URL, 1): [_FakeResp(503), requests.ConnectionError('down'), _FakeResp(200, _payload(1, [_raw()], total_page=1))],
    })
    source = MeituanApiSource(limit=1, max_retries=3, session=session, request_interval=0)

    assert len(source.fetch()) == 1
    assert len(session.calls) == 3


def test_status_error_and_malformed_payload_return_empty():
    for payload in (
        _payload(1, [_raw()], status=0),
        {'status': 1, 'data': {'list': 'not-a-list'}},
        {'status': 1, 'data': None},
        ['not-a-dict'],
    ):
        session = _FakeSession({(MEITUAN_API_URL, 1): _FakeResp(200, payload)})
        source = MeituanApiSource(limit=10, session=session, request_interval=0)
        assert source.fetch() == []
        assert len(session.calls) == 1


def test_missing_id_and_invalid_times_normalize_without_crashing():
    raw = _raw('', cityList='bad', jobDuty=None, jobRequirement=None, refreshTime='bad', firstPostTime=None)
    session = _FakeSession({(MEITUAN_API_URL, 1): _FakeResp(200, _payload(1, [raw, 'not-a-dict'], total_page=1))})
    source = MeituanApiSource(limit=10, session=session, request_interval=0)

    jobs = source.fetch()

    assert len(jobs) == 1
    assert jobs[0]['job_id'] == ''
    assert jobs[0]['location'] == ''
    assert jobs[0]['job_description'] == ''
    assert jobs[0]['job_requirements'] == ''
    assert jobs[0]['publication_date'] == 'bad'
    assert jobs[0]['source_url'] == MEITUAN_API_URL


def test_limit_zero_skips_requests():
    session = _FakeSession({})
    source = MeituanApiSource(limit=0, session=session)

    assert source.fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': '美团', 'job_id': 'MT_1'}]

    monkeypatch.setattr(meituan_source, 'MeituanApiSource', _Stub)
    wrapped = MeituanJobSource({'max_jobs': 5})
    assert wrapped.fetch()[0]['job_id'] == 'MT_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'meituan.json'
    monkeypatch.setattr(meituan_source, 'ROOT_DIR', tmp_path)
    meituan_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'MT_1'


def test_iso_time_accepts_numeric_string_and_preserves_other_values():
    assert _iso_time('1786960999000') == '2026-08-17T10:03:19Z'
    assert _iso_time('2026-12-01') == '2026-12-01'
    assert _iso_time(None) == ''
