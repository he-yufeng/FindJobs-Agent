"""Remote OK 公开远程岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.remoteok_source as remoteok_source
from findjobs.job_source import RemoteOkJobSource, job_key
from findjobs.remoteok_source import (
    REMOTEOK_API_URL,
    REMOTEOK_UA,
    RemoteOkApiSource,
    _iso_time,
    _salary_text,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(remoteok_source.time, 'sleep', lambda *_: None)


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


def _raw(**over):
    job = {
        'slug': 'remote-head-of-marketing-garden3d-1139114',
        'id': '1139114',
        'epoch': 1797526339,
        'date': '2026-12-17T16:52:19+00:00',
        'company': 'garden3d',
        'position': 'Head of Marketing & Communications',
        'tags': ['senior', 'marketing', 'full time'],
        'description': '<p>We are hiring a <strong>Head</strong> &amp; team.</p>',
        'location': 'Worldwide',
        'salary_min': 140000,
        'salary_max': 250000,
        'apply_url': 'https://remoteok.com/remote-jobs/remote-head-of-marketing-garden3d-1139114',
        'url': 'https://remoteok.com/remote-jobs/remote-head-of-marketing-garden3d-1139114',
        'original': True,
    }
    job.update(over)
    return job


def test_fetch_skips_legal_notice_and_normalizes_fields():
    session = _FakeSession([_FakeResp(payload=[
        {'last_updated': 1797608407, 'legal': 'API Terms of Service'},
        _raw(),
    ])])
    jobs = RemoteOkApiSource(session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'garden3d'
    assert job['job_title'] == 'Head of Marketing & Communications'
    assert job['job_id'] == 'ROK_1139114'
    assert job['category'] == 'senior, marketing, full time'
    assert job['location'] == 'Worldwide'
    assert job['job_type'] == 'full time'
    assert job['job_description'] == 'We are hiring a Head & team.'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == 'https://remoteok.com/remote-jobs/remote-head-of-marketing-garden3d-1139114'
    assert job['source_url'] == 'https://remoteok.com/remote-jobs/remote-head-of-marketing-garden3d-1139114'
    assert job['publication_date'] == '2026-12-17T16:52:19Z'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['tags'] == ['senior', 'marketing', 'full time']
    assert job['job_types'] == ['full time']
    assert job['seniority'] == 'senior'
    assert job['salary'] == 'USD 140000-250000 year'
    assert job['salary_min'] == 140000 and job['salary_max'] == 250000
    assert job['salary_currency'] == 'USD' and job['salary_period'] == 'year'
    assert job_key(job) == 'garden3d|ROK_1139114'
    assert session.headers['User-Agent'] == REMOTEOK_UA
    assert session.calls[0][0] == REMOTEOK_API_URL


def test_fetch_dedupes_ids_and_respects_limit():
    session = _FakeSession([_FakeResp(payload=[
        'not-a-dict',
        {'legal': 'notice'},
        _raw(id='1', position='One'),
        _raw(id='1', position='One duplicate'),
        _raw(id='2', position='Two'),
        _raw(id='3', position='Three'),
    ])])
    jobs = RemoteOkApiSource(limit=2, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['ROK_1', 'ROK_2']
    assert len(session.calls) == 1


def test_retries_server_transport_and_malformed_json_then_succeeds():
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(json_error=True),
        _FakeResp(payload=[_raw(id='9')]),
    ])
    jobs = RemoteOkApiSource(limit=1, max_retries=4, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['ROK_9']
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(payload={'jobs': []}),
        _FakeResp(payload=None),
    ):
        session = _FakeSession([response])
        assert RemoteOkApiSource(limit=10, session=session, request_interval=0).fetch() == []
        assert len(session.calls) == 1


def test_missing_fields_and_zero_salary_are_safe():
    raw = _raw(
        company='', position='Engineer', location='', description='<p>Plain</p>',
        tags=None, date='bad date', salary_min=0, salary_max=0,
        apply_url='', url='https://remoteok.com/remote-jobs/1',
    )
    session = _FakeSession([_FakeResp(payload=[raw])])
    jobs = RemoteOkApiSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert job['company_name'] == '' and job['job_title'] == 'Engineer'
    assert job['location'] == '' and job['job_description'] == 'Plain'
    assert job['tags'] == [] and job['job_type'] == '' and job['seniority'] == ''
    assert job['publication_date'] == 'bad date'
    assert job['salary'] == '' and job['salary_min'] == '' and job['salary_max'] == ''
    assert job['salary_currency'] == '' and job['salary_period'] == ''
    assert job['apply_url'] == 'https://remoteok.com/remote-jobs/1'
    assert job['source_url'] == 'https://remoteok.com/remote-jobs/1'


def test_limit_zero_skips_requests():
    session = _FakeSession([])
    assert RemoteOkApiSource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'ROK_1'}]

    monkeypatch.setattr(remoteok_source, 'RemoteOkApiSource', _Stub)
    wrapped = RemoteOkJobSource({'max_jobs': 5})
    assert wrapped.name == 'remoteok'
    assert wrapped.fetch()[0]['job_id'] == 'ROK_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'remoteok.json'
    monkeypatch.setattr(remoteok_source, 'ROOT_DIR', tmp_path)
    remoteok_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'ROK_1'


def test_iso_time_and_salary_text_helpers():
    assert _iso_time('2026-12-17T16:52:19+00:00') == '2026-12-17T16:52:19Z'
    assert _iso_time('2026-12-17T16:52:19Z') == '2026-12-17T16:52:19Z'
    assert _iso_time('bad') == 'bad' and _iso_time(None) == ''
    assert _salary_text(140000, 250000) == 'USD 140000-250000 year'
    assert _salary_text(100, '') == 'USD 100+ year'
    assert _salary_text('', 200) == 'USD up to 200 year'
    assert _salary_text('', '') == ''
