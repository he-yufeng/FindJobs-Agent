"""Arbeitnow 公开岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.arbeitnow_source as arbeitnow_source
from findjobs.arbeitnow_source import ARBEITNOW_API_URL, ARBEITNOW_UA, ArbeitnowApiSource, _iso_time
from findjobs.job_source import ArbeitnowJobSource, job_key

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(arbeitnow_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError('not json')
        return self._payload


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _raw(slug='senior-backend-123', **over):
    job = {
        'slug': slug,
        'company_name': 'Acme GmbH',
        'title': 'Senior Backend Engineer',
        'description': '&lt;p&gt;Build &lt;strong&gt;APIs&lt;/strong&gt; &amp;amp; services&lt;/p&gt;',
        'remote': True,
        'url': f'https://www.arbeitnow.com/jobs/companies/acme/{slug}',
        'tags': ['Software Development', 'Remote'],
        'job_types': ['Full Time'],
        'location': 'Berlin',
        'created_at': 1797544527,
    }
    job.update(over)
    return job


def _page(rows, next_link=None):
    return {
        'data': rows,
        'links': {'next': next_link},
        'meta': {'current_page': 1, 'per_page': 300},
    }


def test_fetch_normalizes_arbeitnow_fields_and_cleans_html():
    session = _FakeSession([_FakeResp(payload=_page([_raw()]))])
    jobs = ArbeitnowApiSource(session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Acme GmbH'
    assert job['job_title'] == 'Senior Backend Engineer'
    assert job['job_id'] == 'AN_senior-backend-123'
    assert job['category'] == 'Software Development, Remote'
    assert job['location'] == 'Berlin'
    assert job['job_type'] == 'Full Time'
    assert job['job_description'] == 'Build APIs & services'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == 'https://www.arbeitnow.com/jobs/companies/acme/senior-backend-123'
    assert job['source_url'] == job['apply_url']
    assert job['publication_date'] == '2026-12-17T21:55:27Z'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['tags'] == ['Software Development', 'Remote']
    assert job['job_types'] == ['Full Time']
    assert job_key(job) == 'Acme GmbH|AN_senior-backend-123'
    assert session.headers['User-Agent'] == ARBEITNOW_UA
    assert session.calls[0][0] == ARBEITNOW_API_URL
    assert session.calls[0][1]['params'] == {'page': 1}


def test_fetch_paginates_dedupes_and_stops_when_next_is_missing():
    session = _FakeSession([
        _FakeResp(payload=_page([_raw('a'), _raw('b')], next_link=f'{ARBEITNOW_API_URL}?page=2')),
        _FakeResp(payload=_page([_raw('b'), _raw('c')])),
    ])
    jobs = ArbeitnowApiSource(limit=5, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['AN_a', 'AN_b', 'AN_c']
    assert [call[1]['params'] for call in session.calls] == [{'page': 1}, {'page': 2}]


def test_fetch_stops_on_a_repeated_page_instead_of_looping():
    session = _FakeSession([
        _FakeResp(payload=_page([_raw('a')], next_link=f'{ARBEITNOW_API_URL}?page=2')),
        _FakeResp(payload=_page([_raw('a')], next_link=f'{ARBEITNOW_API_URL}?page=3')),
    ])
    jobs = ArbeitnowApiSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    assert len(session.calls) == 2


def test_fetch_stops_at_limit_without_requesting_another_page():
    session = _FakeSession([
        _FakeResp(payload=_page([_raw('a'), _raw('b'), _raw('c')], next_link=f'{ARBEITNOW_API_URL}?page=2')),
    ])
    jobs = ArbeitnowApiSource(limit=2, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['AN_a', 'AN_b']
    assert len(session.calls) == 1


def test_retries_server_transport_and_malformed_json_then_succeeds():
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(json_error=True),
        _FakeResp(payload=_page([_raw('a')])),
    ])
    jobs = ArbeitnowApiSource(limit=1, max_retries=4, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['AN_a']
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(payload=['not-a-dict']),
        _FakeResp(payload={'data': 'not-a-list'}),
        _FakeResp(payload={'links': {}, 'data': None}),
    ):
        session = _FakeSession([response])
        assert ArbeitnowApiSource(limit=10, session=session, request_interval=0).fetch() == []
        assert len(session.calls) == 1


def test_missing_fields_bad_rows_and_invalid_time_do_not_crash():
    raw = _raw(
        slug='', company_name='', title='', description='<p>Raw <b>HTML</b></p>',
        remote='False', tags='bad', job_types=[None, '', 'Part Time'], location=None,
        url='', created_at='bad',
    )
    session = _FakeSession([_FakeResp(payload=_page([raw, 'not-a-dict']))])
    jobs = ArbeitnowApiSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert job['job_id'] == ''
    assert job['company_name'] == '' and job['job_title'] == ''
    assert job['category'] == '' and job['job_type'] == 'Part Time'
    assert job['location'] == ''
    assert job['job_description'] == 'Raw HTML'
    assert job['apply_url'] == '' and job['source_url'] == ARBEITNOW_API_URL
    assert job['remote'] is False and job['workplace_type'] == ''
    assert job['publication_date'] == 'bad'
    assert job['tags'] == [] and job['job_types'] == ['Part Time']


def test_limit_zero_skips_requests():
    session = _FakeSession([])
    assert ArbeitnowApiSource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'AN_1'}]

    monkeypatch.setattr(arbeitnow_source, 'ArbeitnowApiSource', _Stub)
    wrapped = ArbeitnowJobSource({'max_jobs': 5})
    assert wrapped.name == 'arbeitnow'
    assert wrapped.fetch()[0]['job_id'] == 'AN_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'arbeitnow.json'
    monkeypatch.setattr(arbeitnow_source, 'ROOT_DIR', tmp_path)
    arbeitnow_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'AN_1'


def test_iso_time_converts_seconds_and_preserves_other_values():
    assert _iso_time(1797544527) == '2026-12-17T21:55:27Z'
    assert _iso_time('1797544527') == '2026-12-17T21:55:27Z'
    assert _iso_time('bad') == 'bad'
    assert _iso_time(None) == ''
