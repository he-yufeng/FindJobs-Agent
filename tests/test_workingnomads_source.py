"""Working Nomads 公开远程岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.workingnomads_source as wn_source
from findjobs.job_source import WorkingNomadsJobSource, job_key
from findjobs.workingnomads_source import (
    WORKINGNOMADS_API_URL,
    WORKINGNOMADS_UA,
    WorkingNomadsSource,
    _iso_time,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(wn_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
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


def _raw(**overrides):
    raw = {
        'url': 'https://www.workingnomads.com/job/go/2104337/',
        'title': 'Senior Python Engineer',
        'description': '<h1>About Us</h1><p>Build <strong>APIs</strong> &amp; ship them.</p>',
        'company_name': 'Acme Corp',
        'category_name': 'Backend Development',
        'location': 'Anywhere in the World',
        'tags': 'python,backend,python',
        'pub_date': '2026-12-17T04:16:56-05:00',
    }
    raw.update(overrides)
    return raw


def test_fetch_parses_json_and_normalizes_fields():
    session = _FakeSession([_FakeResp(payload=[_raw()])])
    jobs = WorkingNomadsSource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['WN_2104337']
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Acme Corp'
    assert job['job_title'] == 'Senior Python Engineer'
    assert job['category'] == 'Backend Development'
    assert job['location'] == 'Anywhere in the World'
    assert job['job_type'] == ''
    assert job['job_description'] == 'About Us Build APIs & ship them.'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == job['source_url'] == (
        'https://www.workingnomads.com/job/go/2104337/'
    )
    assert job['publication_date'] == '2026-12-17T09:16:56Z'
    assert job['expiry_date'] == ''
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['skills'] == ['python', 'backend']
    assert job['tags'] == ['python', 'backend', 'Backend Development']
    assert job_key(job) == 'Acme Corp|WN_2104337'
    assert session.headers['User-Agent'] == WORKINGNOMADS_UA
    assert session.calls[0][0] == WORKINGNOMADS_API_URL


def test_fetch_skips_bad_rows_dedupes_and_respects_limit():
    payload = [
        _raw(),
        _raw(title=''),
        _raw(url='https://www.workingnomads.com/job/go/22/', title='Data Engineer', company_name='Beta'),
        _raw(company_name='Duplicate'),
    ]
    session = _FakeSession([_FakeResp(payload=payload)])
    jobs = WorkingNomadsSource(limit=10, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == ['WN_2104337', 'WN_22']

    session = _FakeSession([_FakeResp(payload=payload)])
    limited = WorkingNomadsSource(limit=1, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in limited] == ['WN_2104337']

    session = _FakeSession([])
    assert WorkingNomadsSource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_fetch_handles_missing_fields_and_empty_url_identity():
    payload = [
        {'title': 'Only a title', 'description': '', 'pub_date': 'bad date'},
        {'title': 'Only a title', 'company_name': 'Different'},
        _raw(url='', company_name='No URL', title='No URL Job', tags=None, category_name=None),
    ]
    session = _FakeSession([_FakeResp(payload=payload)])
    jobs = WorkingNomadsSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 3
    assert jobs[0]['job_id'] == ''
    assert jobs[0]['company_name'] == ''
    assert jobs[0]['job_description'] == ''
    assert jobs[0]['publication_date'] == 'bad date'
    assert jobs[0]['apply_url'] == ''
    assert jobs[0]['source_url'] == WORKINGNOMADS_API_URL
    assert jobs[0]['skills'] == [] and jobs[0]['tags'] == []
    assert jobs[2]['job_title'] == 'No URL Job'
    assert jobs[2]['job_id'] == ''
    assert jobs[2]['skills'] == []
    assert jobs[2]['tags'] == []


def test_retries_server_transport_and_malformed_json_then_succeeds(monkeypatch):
    monkeypatch.setattr(wn_source.time, 'sleep', lambda *_: None)
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(payload=ValueError('bad json')),
        _FakeResp(payload=[_raw()]),
    ])
    jobs = WorkingNomadsSource(
        limit=1, max_retries=4, session=session, request_interval=0
    ).fetch()
    assert [job['job_id'] for job in jobs] == ['WN_2104337']
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(payload={'jobs': []}),
        _FakeResp(payload=None),
    ):
        session = _FakeSession([response])
        assert WorkingNomadsSource(
            limit=10, max_retries=1, session=session, request_interval=0
        ).fetch() == []
        assert len(session.calls) == 1


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'WN_1'}]

    monkeypatch.setattr(wn_source, 'WorkingNomadsSource', _Stub)
    wrapped = WorkingNomadsJobSource({'max_jobs': 5})
    assert wrapped.name == 'workingnomads'
    assert wrapped.fetch()[0]['job_id'] == 'WN_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'workingnomads.json'
    monkeypatch.setattr(wn_source, 'ROOT_DIR', tmp_path)
    wn_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'WN_1'


def test_iso_time_helper():
    assert _iso_time('2026-12-17T04:16:56-05:00') == '2026-12-17T09:16:56Z'
    assert _iso_time('2026-12-17T09:16:56Z') == '2026-12-17T09:16:56Z'
    assert _iso_time('bad') == 'bad'
    assert _iso_time('') == '' and _iso_time(None) == ''
