"""Landing.jobs 公开岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.landingjobs_source as lj_source
from findjobs.job_source import LandingJobsJobSource, job_key
from findjobs.landingjobs_source import (
    LANDINGJOBS_API_URL,
    LANDINGJOBS_UA,
    LandingJobsApiSource,
    _iso_time,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(lj_source.time, 'sleep', lambda *_: None)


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
        'id': 19066,
        'currency_code': 'EUR',
        'expires_at': '2027-03-02',
        'main_requirements': '<ul><li>Java &amp; Spring.</li></ul>',
        'nice_to_have': '<ul><li>Kafka.</li></ul>',
        'perks': '<ul><li>Health insurance.</li></ul>',
        'relocation_paid': False,
        'role_description': (
            '<div>Build <strong>APIs</strong> &amp; <span>ship</span>.'
            '<br><br>Own outcomes.</div>'
        ),
        'title': 'Senior Java Developer',
        'created_at': '2025-02-26T08:53:02.254Z',
        'updated_at': '2026-12-01T01:00:06.969Z',
        'published_at': '2026-12-01T01:00:06.969Z',
        'type': 'Full-time',
        'remote': True,
        'gross_salary_low': 50000,
        'gross_salary_high': 67000,
        'tags': ['Java', 'Spring Boot', 'Java'],
        'url': 'https://landing.jobs/at/inscale/senior-java-developer-in-lisbon-2025',
        'locations': [
            {'city': 'Lisbon', 'country_code': 'PT'},
            {'city': 'Porto', 'country_code': 'PT'},
            {'city': 'Lisbon', 'country_code': 'PT'},
        ],
    }
    raw.update(overrides)
    return raw


def test_fetch_parses_and_normalizes_fields():
    session = _FakeSession([_FakeResp(payload=[_raw()])])
    jobs = LandingJobsApiSource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['LJ_19066']
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == job['company_slug'] == 'inscale'
    assert job['job_title'] == 'Senior Java Developer'
    assert job['category'] == 'Java, Spring Boot'
    assert job['tags'] == ['Java', 'Spring Boot']
    assert job['location'] == 'Lisbon, PT; Porto, PT'
    assert job['job_type'] == 'Full-time'
    assert job['job_description'] == 'Build APIs & ship. Own outcomes.'
    assert job['job_requirements'] == 'Java & Spring.'
    assert job['nice_to_have'] == 'Kafka.'
    assert job['perks'] == 'Health insurance.'
    assert job['apply_url'] == job['source_url'] == (
        'https://landing.jobs/at/inscale/senior-java-developer-in-lisbon-2025'
    )
    assert job['salary'] == 'EUR 50000-67000 year'
    assert job['salary_min'] == 50000 and job['salary_max'] == 67000
    assert job['salary_currency'] == 'EUR' and job['salary_period'] == 'year'
    assert job['publication_date'] == '2026-12-01T01:00:06.969000Z'
    assert job['expiry_date'] == '2027-03-02'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['relocation_paid'] is False
    assert job_key(job) == 'inscale|LJ_19066'
    assert session.headers['User-Agent'] == LANDINGJOBS_UA
    assert session.calls[0][0] == LANDINGJOBS_API_URL
    assert session.calls[0][1]['params'] == {'limit': 10, 'offset': 0}


def test_fetch_pages_with_offset_and_stops_at_limit():
    page_one = [_raw(id=1), _raw(id=2)]
    page_two = [_raw(id=3), _raw(id=4)]
    session = _FakeSession([_FakeResp(payload=page_one), _FakeResp(payload=page_two)])
    jobs = LandingJobsApiSource(
        limit=3, page_size=2, session=session, request_interval=0
    ).fetch()

    assert [job['job_id'] for job in jobs] == ['LJ_1', 'LJ_2', 'LJ_3']
    assert [call[1]['params'] for call in session.calls] == [
        {'limit': 2, 'offset': 0},
        {'limit': 2, 'offset': 2},
    ]


def test_fetch_skips_bad_rows_dedupes_and_stops_on_repeated_page():
    payload = [
        _raw(id=1),
        _raw(id=1),
        _raw(id=2, title=''),
        _raw(id=3, title='Data Engineer'),
        _raw(id=None, title='No id'),
    ]
    session = _FakeSession([_FakeResp(payload=payload)])
    jobs = LandingJobsApiSource(limit=10, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == ['LJ_1', 'LJ_3']

    session = _FakeSession([
        _FakeResp(payload=[_raw(id=5)]),
        _FakeResp(payload=[_raw(id=5)]),
    ])
    repeated = LandingJobsApiSource(
        limit=10, page_size=1, session=session, request_interval=0
    ).fetch()
    assert [job['job_id'] for job in repeated] == ['LJ_5']
    assert len(session.calls) == 2

    session = _FakeSession([])
    assert LandingJobsApiSource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_fetch_handles_missing_fields_and_partial_salary():
    payload = [
        {
            'id': 9,
            'title': 'Only a title',
            'role_description': '',
            'url': '',
            'remote': False,
        },
        _raw(id=10, gross_salary_low=None, gross_salary_high=72000, locations=None),
        _raw(id=11, gross_salary_low=40000, gross_salary_high=None, locations=[{}]),
    ]
    session = _FakeSession([_FakeResp(payload=payload)])
    jobs = LandingJobsApiSource(limit=10, session=session, request_interval=0).fetch()

    first = jobs[0]
    assert first['company_name'] == '' and first['company_slug'] == ''
    assert first['location'] == '' and first['job_description'] == ''
    assert first['salary'] == '' and first['salary_currency'] == ''
    assert first['source_url'] == LANDINGJOBS_API_URL
    assert first['remote'] is False and first['workplace_type'] == ''
    assert jobs[1]['salary'] == 'EUR up to 72000 year'
    assert jobs[1]['salary_min'] == '' and jobs[1]['salary_max'] == 72000
    assert jobs[1]['location'] == ''
    assert jobs[2]['salary'] == 'EUR 40000+ year'
    assert jobs[2]['salary_min'] == 40000 and jobs[2]['salary_max'] == ''


def test_retries_server_transport_and_malformed_json_then_succeeds():
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(payload=ValueError('bad json')),
        _FakeResp(payload=[_raw()]),
    ])
    jobs = LandingJobsApiSource(
        limit=1, max_retries=4, session=session, request_interval=0
    ).fetch()
    assert [job['job_id'] for job in jobs] == ['LJ_19066']
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(payload={'jobs': []}),
        _FakeResp(payload=None),
    ):
        session = _FakeSession([response])
        assert LandingJobsApiSource(
            limit=10, max_retries=1, session=session, request_interval=0
        ).fetch() == []
        assert len(session.calls) == 1


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'inscale', 'job_id': 'LJ_1'}]

    monkeypatch.setattr(lj_source, 'LandingJobsApiSource', _Stub)
    wrapped = LandingJobsJobSource({'max_jobs': 5})
    assert wrapped.name == 'landingjobs'
    assert wrapped.fetch()[0]['job_id'] == 'LJ_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'landingjobs.json'
    monkeypatch.setattr(lj_source, 'ROOT_DIR', tmp_path)
    lj_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'LJ_1'


def test_iso_time_helper():
    assert _iso_time('2026-12-17T04:16:56-05:00') == '2026-12-17T09:16:56Z'
    assert _iso_time('2026-12-17T09:16:56Z') == '2026-12-17T09:16:56Z'
    assert _iso_time('2027-03-02') == '2027-03-02'
    assert _iso_time('bad') == 'bad'
    assert _iso_time('') == '' and _iso_time(None) == ''
