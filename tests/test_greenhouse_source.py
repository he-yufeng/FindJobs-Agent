"""Greenhouse 招聘板源适配器测试（fake session，不打外网）。"""

import json
import logging

import pytest
import requests

import findjobs.greenhouse_source as greenhouse_source
from findjobs.greenhouse_source import (
    DEFAULT_COMPANIES,
    GreenhouseApiSource,
    clean_html,
)
from findjobs.job_source import GreenhouseJobSource, job_key

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(greenhouse_source.time, 'sleep', lambda *_: None)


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

    def get(self, url, params=None, timeout=None, **_kw):
        self.calls.append({'url': url, 'params': params, 'timeout': timeout})
        item = self.routes.get(url, _FakeResp(500))
        if isinstance(item, list):
            assert item, f'no fake responses left for {url}'
            item = item.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _url(company: str) -> str:
    return f'https://boards-api.greenhouse.io/v1/boards/{company}/jobs'


def _ok(jobs):
    return _FakeResp(200, {'jobs': jobs, 'meta': {'total': len(jobs)}})


def _job_payload(job_id=123, title='Engineer', company='Acme', **over):
    payload = {
        'id': job_id,
        'internal_job_id': 456,
        'title': title,
        'company_name': company,
        'location': {'name': 'San Francisco, CA | Seattle, WA'},
        'absolute_url': f'https://job-boards.greenhouse.io/acme/jobs/{job_id}',
        'first_published': '2026-10-19T11:17:24-04:00',
        'updated_at': '2026-12-10T15:06:58-05:00',
        'requisition_id': 'REQ-1',
        'content': (
            '&lt;p&gt;Build &lt;strong&gt;things&lt;/strong&gt;.&lt;/p&gt;'
            '&lt;p&gt;Own outcomes.&lt;/p&gt;'
        ),
        'departments': [{'id': 1, 'name': 'Engineering', 'parent_id': None, 'child_ids': []}],
        'offices': [{'id': 2, 'name': 'San Francisco, CA', 'location': 'US'}],
        'metadata': [],
    }
    payload.update(over)
    return payload


def _source_for(company: str, jobs) -> GreenhouseApiSource:
    session = _FakeSession({_url(company): _ok(jobs)})
    return GreenhouseApiSource(companies=[company], session=session, request_interval=0)


def test_fetch_normalizes_to_canonical_keys_and_maps_fields():
    url = _url('acme')
    session = _FakeSession({url: _ok([_job_payload(123)])})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    jobs = source.fetch()
    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Acme'
    assert job['job_title'] == 'Engineer'
    assert job['job_id'] == 'GH_123'
    assert job['category'] == 'Engineering'
    assert job['location'] == 'San Francisco, CA | Seattle, WA'
    assert job['job_type'] == ''
    assert job['job_description'] == 'Build things. Own outcomes.'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == 'https://job-boards.greenhouse.io/acme/jobs/123'
    assert job['source_url'] == url
    assert job['publication_date'] == '2026-10-19T11:17:24-04:00'
    assert job['updated_at'] == '2026-12-10T15:06:58-05:00'
    assert session.calls == [{'url': url, 'params': {'content': 'true'}, 'timeout': 60}]
    assert session.headers['User-Agent'] == greenhouse_source.GREENHOUSE_UA


def test_clean_html_decodes_escaped_html_to_plain_text():
    raw = (
        '&lt;p&gt;Build &lt;strong&gt;things&lt;/strong&gt;.&lt;/p&gt;'
        '&lt;ul&gt;&lt;li&gt;C++ &amp;amp; Rust&lt;/li&gt;&lt;li&gt;Go&lt;/li&gt;&lt;/ul&gt;'
        '&lt;p&gt;a &amp;lt; b &amp;amp; c&lt;/p&gt;'
    )
    assert clean_html(raw) == 'Build things. C++ & Rust Go a < b & c'
    assert clean_html('<p>x &amp; y</p>') == 'x & y'
    assert clean_html('') == ''
    assert clean_html(None) == ''


def test_multiple_departments_are_joined_and_blank_names_skipped():
    payload = _job_payload(departments=[
        {'name': 'Engineering'}, {'name': 'Research'}, {'id': 9}, 'bad',
    ])
    job = _source_for('acme', [payload]).fetch()[0]
    assert job['category'] == 'Engineering, Research'


def test_missing_or_odd_fields_degrade_to_empty_strings():
    source = _source_for('acme', [{
        'id': 7,
        'title': 'Only title',
        'content': None,
        'location': None,
        'departments': 'not-a-list',
    }])
    jobs = source.fetch()
    assert len(jobs) == 1
    job = jobs[0]
    assert job['company_name'] == 'acme'  # 缺 company_name 回退板 token
    assert job['job_id'] == 'GH_7'
    assert job['location'] == ''
    assert job['category'] == ''
    assert job['job_description'] == ''
    assert job['publication_date'] == ''
    assert job['updated_at'] == ''


def test_job_without_id_falls_back_to_title_location_identity():
    source = _source_for('acme', [{
        'id': None,
        'title': 'Dev',
        'company_name': 'Acme',
        'location': {'name': 'Remote'},
    }])
    job = source.fetch()[0]
    assert job['job_id'] == ''
    assert job_key(job) == 'Acme|Dev|Remote'


def test_non_dict_job_entries_are_skipped():
    source = _source_for('acme', [None, 'bad', _job_payload(5)])
    assert [j['job_id'] for j in source.fetch()] == ['GH_5']


def test_404_company_skips_without_error(caplog):
    url = _url('ghost')
    session = _FakeSession({url: _FakeResp(404, {'status': 404, 'error': 'Job not found'})})
    source = GreenhouseApiSource(companies=['ghost'], session=session, request_interval=0)
    with caplog.at_level(logging.WARNING):
        assert source.fetch() == []
    assert len(session.calls) == 1
    assert any('404' in r.message for r in caplog.records)


def test_403_skips_without_retry():
    url = _url('acme')
    session = _FakeSession({url: _FakeResp(403)})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert source.fetch() == []
    assert len(session.calls) == 1


def test_429_then_success_retries():
    url = _url('acme')
    session = _FakeSession({url: [_FakeResp(429), _ok([_job_payload(1)])]})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert [j['job_id'] for j in source.fetch()] == ['GH_1']
    assert len(session.calls) == 2


def test_5xx_then_success_retries():
    url = _url('acme')
    session = _FakeSession({url: [_FakeResp(502), _ok([_job_payload(2)])]})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert [j['job_id'] for j in source.fetch()] == ['GH_2']
    assert len(session.calls) == 2


def test_network_error_then_success_retries():
    url = _url('acme')
    session = _FakeSession({url: [requests.ConnectionError('down'), _ok([_job_payload(3)])]})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert [j['job_id'] for j in source.fetch()] == ['GH_3']
    assert len(session.calls) == 2


def test_invalid_json_then_success_retries():
    url = _url('acme')
    session = _FakeSession({url: [_FakeResp(200, json_error=True), _ok([_job_payload(4)])]})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert [j['job_id'] for j in source.fetch()] == ['GH_4']
    assert len(session.calls) == 2


def test_retry_exhaustion_skips_company_and_keeps_next_one(caplog):
    bad, good = _url('bad'), _url('good')
    session = _FakeSession({
        bad: _FakeResp(500),
        good: _ok([_job_payload(9, company='Good')]),
    })
    source = GreenhouseApiSource(
        companies=['bad', 'good'], max_retries=2, session=session, request_interval=0
    )
    with caplog.at_level(logging.ERROR):
        jobs = source.fetch()
    assert [j['company_name'] for j in jobs] == ['Good']
    assert [c['url'] for c in session.calls] == [bad, bad, good]
    assert any('重试耗尽' in r.message for r in caplog.records)


def test_invalid_json_exhaustion_returns_empty(caplog):
    url = _url('acme')
    session = _FakeSession({url: _FakeResp(200, json_error=True)})
    source = GreenhouseApiSource(
        companies=['acme'], max_retries=2, session=session, request_interval=0
    )
    with caplog.at_level(logging.ERROR):
        assert source.fetch() == []
    assert len(session.calls) == 2
    assert any('重试耗尽' in r.message for r in caplog.records)


@pytest.mark.parametrize('payload', [
    {'meta': {'total': 0}}, {'jobs': None}, {'jobs': 'nope'}, [],
])
def test_malformed_payload_returns_empty(payload):
    url = _url('acme')
    session = _FakeSession({url: _FakeResp(200, payload)})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert source.fetch() == []


def test_empty_board_returns_empty():
    url = _url('acme')
    session = _FakeSession({url: _FakeResp(200, {'jobs': [], 'meta': {'total': 0}})})
    source = GreenhouseApiSource(companies=['acme'], session=session, request_interval=0)
    assert source.fetch() == []


def test_limit_caps_across_companies():
    routes = {}
    for i in range(3):
        routes[_url(f'c{i}')] = _ok([
            _job_payload(i * 10 + n, company=f'Co{i}') for n in range(3)
        ])
    session = _FakeSession(routes)
    source = GreenhouseApiSource(
        companies=['c0', 'c1', 'c2'], limit=4, session=session, request_interval=0
    )
    jobs = source.fetch()
    assert len(jobs) == 4
    assert {j['company_name'] for j in jobs} == {'Co0', 'Co1'}
    assert len(session.calls) == 2  # 到 limit 后不再请求后面的公司


def test_non_positive_limit_skips_network():
    session = _FakeSession({_url('acme'): _ok([_job_payload(1)])})
    source = GreenhouseApiSource(companies=['acme'], limit=0, session=session, request_interval=0)
    assert source.fetch() == []
    assert session.calls == []


def test_registry_wrapper_passes_companies_string_and_limit(monkeypatch):
    captured = {}

    class _Stub:
        def __init__(self, companies=None, limit=300):
            captured['companies'] = companies
            captured['limit'] = limit

        def fetch(self):
            return []

    monkeypatch.setattr('findjobs.greenhouse_source.GreenhouseApiSource', _Stub)
    GreenhouseJobSource({'companies': 'anthropic, scaleai', 'max_jobs': 50}).fetch()
    assert captured['companies'] == ['anthropic', 'scaleai']
    assert captured['limit'] == 50


def test_registry_wrapper_defaults(monkeypatch):
    captured = {}

    class _Stub:
        def __init__(self, companies=None, limit=300):
            captured['companies'] = companies
            captured['limit'] = limit

        def fetch(self):
            return []

    monkeypatch.setattr('findjobs.greenhouse_source.GreenhouseApiSource', _Stub)
    GreenhouseJobSource({}).fetch()
    assert captured['companies'] is None
    assert captured['limit'] == 300


def test_default_companies_are_live_known_slugs():
    assert 'anthropic' in DEFAULT_COMPANIES
    assert 'cohere' not in DEFAULT_COMPANIES  # 404 已证不在 Greenhouse


def test_cli_writes_jobs_and_passes_options(tmp_path, monkeypatch):
    captured = {}

    class _Stub:
        def __init__(self, companies=None, limit=300):
            captured['companies'] = companies
            captured['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Anthropic', 'job_title': 'Eng', 'job_id': 'GH_1'}]

    monkeypatch.setattr(greenhouse_source, 'GreenhouseApiSource', _Stub)
    out = tmp_path / 'gh_raw.json'
    greenhouse_source.main(['-c', 'anthropic, scaleai', '-m', '25', '-f', str(out)])
    assert captured == {'companies': ['anthropic', 'scaleai'], 'limit': 25}
    assert json.loads(out.read_text(encoding='utf-8')) == [
        {'company_name': 'Anthropic', 'job_title': 'Eng', 'job_id': 'GH_1'}
    ]


def test_cli_defaults_to_all_default_companies(tmp_path, monkeypatch):
    captured = {}

    class _Stub:
        def __init__(self, companies=None, limit=300):
            captured['companies'] = companies
            captured['limit'] = limit

        def fetch(self):
            return []

    monkeypatch.setattr(greenhouse_source, 'GreenhouseApiSource', _Stub)
    out = tmp_path / 'gh_default.json'
    greenhouse_source.main(['-f', str(out)])
    assert captured == {'companies': None, 'limit': 300}
    assert json.loads(out.read_text(encoding='utf-8')) == []
