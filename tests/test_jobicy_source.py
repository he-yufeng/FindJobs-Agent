"""Jobicy 公开远程岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.jobicy_source as jobicy_source
from findjobs.job_source import JobicyJobSource, job_key
from findjobs.jobicy_source import (
    JOBICY_API_URL,
    JOBICY_UA,
    JobicyApiSource,
    _iso_time,
    _salary_text,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(jobicy_source.time, 'sleep', lambda *_: None)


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
        'id': 169924,
        'url': 'https://jobicy.com/jobs/169924-account-executive-enterprise-9',
        'jobSlug': '169924-account-executive-enterprise-9',
        'jobTitle': 'Account Executive - Enterprise',
        'companySlug': 'zscaler',
        'companyName': 'Zscaler',
        'companyLogo': 'https://jobicy.com/data/server-nyc0409/galaxy/mercury/2025/08/b3234031-221.png',
        'jobIndustry': ['Sales'],
        'jobType': ['Full-Time'],
        'jobTypeSlugs': ['full-time'],
        'jobLevelSlugs': ['director'],
        'jobGeo': 'Germany',
        'jobLevel': 'Director',
        'jobExcerpt': 'Short summary.',
        'jobDescription': '<p>Close deals &amp; <strong>grow</strong> accounts.</p>',
        'pubDate': '2026-12-18T17:43:24+00:00',
        'expiryDate': '2027-01-17T23:59:59+00:00',
        'salaryCurrency': 'PLN',
        'salaryMin': 264800,
        'salaryMax': 397200,
        'salaryPeriod': 'yearly',
    }
    job.update(over)
    return job


def test_fetch_paginates_cursors_and_normalizes_fields():
    session = _FakeSession([
        _FakeResp(payload={
            'jobs': [_raw(), _raw(id=169925, jobTitle='Second')],
            'nextCursor': 'cursor-1', 'hasMore': True, 'success': True,
        }),
        _FakeResp(payload={
            'jobs': [_raw(), _raw(id=169926, jobTitle='Third')],
            'nextCursor': 'cursor-2', 'hasMore': True, 'success': True,
        }),
        _FakeResp(payload={
            'jobs': [_raw(id=169927, jobTitle='Fourth')],
            'nextCursor': None, 'hasMore': False, 'success': True,
        }),
    ])
    jobs = JobicyApiSource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == [
        'JOBICY_169924', 'JOBICY_169925', 'JOBICY_169926', 'JOBICY_169927',
    ]
    assert [call[1]['params'] for call in session.calls] == [
        {'count': 10},
        {'count': 10, 'cursor': 'cursor-1'},
        {'count': 10, 'cursor': 'cursor-2'},
    ]
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Zscaler'
    assert job['job_title'] == 'Account Executive - Enterprise'
    assert job['category'] == 'Sales'
    assert job['location'] == 'Germany'
    assert job['job_type'] == 'Full-Time'
    assert job['job_description'] == 'Close deals & grow accounts.'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == job['source_url'] == (
        'https://jobicy.com/jobs/169924-account-executive-enterprise-9'
    )
    assert job['publication_date'] == '2026-12-18T17:43:24Z'
    assert job['expiry_date'] == '2027-01-17T23:59:59Z'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['tags'] == ['Sales', 'Full-Time']
    assert job['job_types'] == ['Full-Time']
    assert job['job_type_slugs'] == ['full-time']
    assert job['job_level_slugs'] == ['director']
    assert job['seniority'] == 'Director'
    assert job['salary'] == 'PLN 264800-397200 yearly'
    assert job['salary_min'] == 264800 and job['salary_max'] == 397200
    assert job['salary_currency'] == 'PLN' and job['salary_period'] == 'yearly'
    assert job['company_slug'] == 'zscaler'
    assert job['job_slug'] == '169924-account-executive-enterprise-9'
    assert job_key(job) == 'Zscaler|JOBICY_169924'
    assert session.headers['User-Agent'] == JOBICY_UA
    assert session.calls[0][0] == JOBICY_API_URL


def test_fetch_clamps_page_size_and_respects_limit():
    session = _FakeSession([_FakeResp(payload={
        'jobs': [_raw(id=1, jobTitle='One'), _raw(id=2, jobTitle='Two'), _raw(id=3, jobTitle='Three')],
        'hasMore': True, 'nextCursor': 'more',
    })])
    jobs = JobicyApiSource(limit=2, page_size=999, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['JOBICY_1', 'JOBICY_2']
    assert session.calls[0][1]['params'] == {'count': 2}
    assert len(session.calls) == 1

    session = _FakeSession([_FakeResp(payload={'jobs': [_raw(id=1, jobTitle='One')]})])
    JobicyApiSource(limit=300, page_size=999, session=session, request_interval=0).fetch()
    assert session.calls[0][1]['params'] == {'count': 50}


def test_fetch_skips_malformed_rows_and_duplicate_pages():
    session = _FakeSession([
        _FakeResp(payload={
            'jobs': [
                'not-a-dict',
                {'id': 1, 'jobTitle': ''},
                {'jobTitle': 'Missing id'},
                _raw(id=1, jobTitle='One'),
                _raw(id=1, jobTitle='Duplicate'),
            ],
            'nextCursor': 'cursor-1', 'hasMore': True,
        }),
        _FakeResp(payload={
            'jobs': [_raw(id=1, jobTitle='One again')],
            'nextCursor': 'cursor-2', 'hasMore': True,
        }),
    ])
    jobs = JobicyApiSource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['JOBICY_1']
    assert len(session.calls) == 2


def test_fetch_stops_on_repeated_cursor_has_more_false_and_missing_jobs():
    session = _FakeSession([
        _FakeResp(payload={'jobs': [_raw(id=1)], 'nextCursor': 'same', 'hasMore': True}),
        _FakeResp(payload={'jobs': [_raw(id=2)], 'nextCursor': 'same', 'hasMore': True}),
    ])
    jobs = JobicyApiSource(limit=10, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == ['JOBICY_1', 'JOBICY_2']
    assert len(session.calls) == 2

    for payload in (
        {'jobs': [_raw(id=3)], 'nextCursor': 'next', 'hasMore': False},
        {'jobs': [_raw(id=5)], 'nextCursor': 123, 'hasMore': True},
        {'jobs': [_raw(id=6)], 'nextCursor': '', 'hasMore': True},
        {'success': True},
        {'jobs': [], 'nextCursor': 'x'},
    ):
        session = _FakeSession([_FakeResp(payload=payload)])
        jobs = JobicyApiSource(limit=10, session=session, request_interval=0).fetch()
        if payload.get('jobs'):
            assert len(jobs) == 1
        else:
            assert jobs == []
        assert len(session.calls) == 1


def test_retries_server_transport_and_malformed_json_then_succeeds():
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(json_error=True),
        _FakeResp(payload={'jobs': [_raw(id=9)], 'hasMore': False}),
    ])
    jobs = JobicyApiSource(limit=1, max_retries=4, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['JOBICY_9']
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(payload=[]),
        _FakeResp(payload=None),
        _FakeResp(payload={'success': False, 'jobs': [_raw()]}),
    ):
        session = _FakeSession([response])
        assert JobicyApiSource(limit=10, session=session, request_interval=0).fetch() == []
        assert len(session.calls) == 1


def test_missing_fields_and_zero_salary_are_safe():
    raw = _raw(
        companyName='', jobTitle='Engineer', jobGeo='', jobDescription='<p>Plain</p>',
        jobIndustry=None, jobType=None, jobLevel='', url='',
        salaryCurrency=None, salaryMin=0, salaryMax=0, salaryPeriod=None,
        pubDate='bad date',
    )
    session = _FakeSession([_FakeResp(payload={'jobs': [raw], 'hasMore': False})])
    jobs = JobicyApiSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert job['company_name'] == '' and job['job_title'] == 'Engineer'
    assert job['location'] == '' and job['job_description'] == 'Plain'
    assert job['tags'] == [] and job['job_type'] == '' and job['seniority'] == ''
    assert job['publication_date'] == 'bad date'
    assert job['salary'] == '' and job['salary_min'] == '' and job['salary_max'] == ''
    assert job['salary_currency'] == '' and job['salary_period'] == ''
    assert job['apply_url'] == '' and job['source_url'] == JOBICY_API_URL


def test_limit_zero_skips_requests():
    session = _FakeSession([])
    assert JobicyApiSource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'JOBICY_1'}]

    monkeypatch.setattr(jobicy_source, 'JobicyApiSource', _Stub)
    wrapped = JobicyJobSource({'max_jobs': 5})
    assert wrapped.name == 'jobicy'
    assert wrapped.fetch()[0]['job_id'] == 'JOBICY_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'jobicy.json'
    monkeypatch.setattr(jobicy_source, 'ROOT_DIR', tmp_path)
    jobicy_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'JOBICY_1'


def test_iso_time_and_salary_text_helpers():
    assert _iso_time('2026-12-18T17:43:24+00:00') == '2026-12-18T17:43:24Z'
    assert _iso_time('2026-12-18T17:43:24Z') == '2026-12-18T17:43:24Z'
    assert _iso_time('bad') == 'bad' and _iso_time(None) == ''
    assert _salary_text({
        'salaryCurrency': 'PLN', 'salaryPeriod': 'yearly', 'salaryMin': 264800, 'salaryMax': 397200,
    }) == 'PLN 264800-397200 yearly'
    assert _salary_text({'salaryCurrency': 'USD', 'salaryPeriod': 'monthly', 'salaryMin': 6000, 'salaryMax': 6500}) == 'USD 6000-6500 monthly'
    assert _salary_text({'salaryCurrency': 'USD', 'salaryMin': 100, 'salaryMax': None}) == 'USD 100+'
    assert _salary_text({'salaryCurrency': 'USD', 'salaryMax': 200}) == 'USD up to 200'
    assert _salary_text({}) == ''
    assert _salary_text({'salaryMin': True, 'salaryMax': float('nan')}) == ''
