"""Himalayas 公开远程岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.himalayas_source as himalayas_source
from findjobs.himalayas_source import (
    HIMALAYAS_API_URL,
    HIMALAYAS_UA,
    HimalayasApiSource,
    _iso_time,
    _salary_text,
)
from findjobs.job_source import HimalayasJobSource, job_key

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(himalayas_source.time, 'sleep', lambda *_: None)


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


def _raw(slug='arquitecto-de-software', **over):
    job = {
        'title': 'Arquitecto de Software',
        'excerpt': 'Short summary',
        'companyName': 'Imagemaker',
        'companySlug': 'imagemaker',
        'companyLogo': 'https://cdn-images.himalayas.app/logo',
        'employmentType': 'Full Time',
        'minSalary': 48000,
        'maxSalary': 60000,
        'salaryPeriod': 'annual',
        'seniority': ['Mid-level'],
        'currency': 'USD',
        'locationRestrictions': ['United States', 'Canada'],
        'timezoneRestrictions': [-5, -4],
        'categories': ['Software-Architect', 'Cloud-Solutions-Architect'],
        'parentCategories': ['Developer'],
        'description': '&lt;p&gt;Build &lt;strong&gt;APIs&lt;/strong&gt; &amp;amp; services&lt;/p&gt;',
        'pubDate': 1797558769,
        'expiryDate': 1802742769,
        'applicationLink': f'https://himalayas.app/companies/imagemaker/jobs/{slug}?utm_source=api',
        'guid': f'https://himalayas.app/companies/imagemaker/jobs/{slug}',
    }
    job.update(over)
    return job


def _page(jobs, next_cursor=None):
    return {
        'comments': [],
        'updatedAt': '2026-12-18T01:52:07Z',
        'offset': 0,
        'limit': 20,
        'totalCount': 124348,
        'nextCursor': next_cursor,
        'jobs': jobs,
    }


def test_fetch_normalizes_himalayas_fields_and_cleans_html():
    session = _FakeSession([_FakeResp(payload=_page([_raw()]))])
    jobs = HimalayasApiSource(session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Imagemaker'
    assert job['job_title'] == 'Arquitecto de Software'
    assert job['job_id'] == 'HM_arquitecto-de-software'
    assert job['category'] == 'Developer'
    assert job['location'] == 'United States, Canada'
    assert job['job_type'] == 'Full Time'
    assert job['job_description'] == 'Build APIs & services'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == (
        'https://himalayas.app/companies/imagemaker/jobs/arquitecto-de-software?utm_source=api'
    )
    assert job['source_url'] == (
        'https://himalayas.app/companies/imagemaker/jobs/arquitecto-de-software'
    )
    assert job['publication_date'] == '2026-12-18T01:52:49Z'
    assert job['expiry_date'] == '2027-02-16T01:52:49Z'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['tags'] == [
        'Software-Architect', 'Cloud-Solutions-Architect', 'Developer',
    ]
    assert job['seniority'] == ['Mid-level']
    assert job['location_restrictions'] == ['United States', 'Canada']
    assert job['timezone_restrictions'] == [-5, -4]
    assert job['salary'] == 'USD 48000-60000 annual'
    assert job['salary_min'] == 48000 and job['salary_max'] == 60000
    assert job['salary_currency'] == 'USD' and job['salary_period'] == 'annual'
    assert job['company_slug'] == 'imagemaker'
    assert job_key(job) == 'Imagemaker|HM_arquitecto-de-software'
    assert session.headers['User-Agent'] == HIMALAYAS_UA
    assert session.calls[0][0] == HIMALAYAS_API_URL
    assert session.calls[0][1]['params'] == {'limit': 20}


def test_fetch_follows_cursor_paginates_and_dedupes():
    session = _FakeSession([
        _FakeResp(payload=_page([_raw('a'), _raw('b')], next_cursor='cursor-2')),
        _FakeResp(payload=_page([_raw('b'), _raw('c')], next_cursor='cursor-3')),
        _FakeResp(payload=_page([])),
    ])
    jobs = HimalayasApiSource(limit=5, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['HM_a', 'HM_b', 'HM_c']
    assert [call[1]['params'] for call in session.calls] == [
        {'limit': 5},
        {'limit': 5, 'cursor': 'cursor-2'},
        {'limit': 5, 'cursor': 'cursor-3'},
    ]


def test_fetch_stops_at_limit_without_requesting_another_page():
    session = _FakeSession([
        _FakeResp(payload=_page([_raw('a'), _raw('b'), _raw('c')], next_cursor='cursor-2')),
    ])
    jobs = HimalayasApiSource(limit=2, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['HM_a', 'HM_b']
    assert len(session.calls) == 1


def test_fetch_stops_on_repeated_page_or_cursor():
    repeated_page = _FakeSession([
        _FakeResp(payload=_page([_raw('a')], next_cursor='cursor-2')),
        _FakeResp(payload=_page([_raw('a')], next_cursor='cursor-3')),
    ])
    assert [
        job['job_id'] for job in
        HimalayasApiSource(limit=10, session=repeated_page, request_interval=0).fetch()
    ] == ['HM_a']
    assert len(repeated_page.calls) == 2

    repeated_cursor = _FakeSession([
        _FakeResp(payload=_page([_raw('a')], next_cursor='same')),
        _FakeResp(payload=_page([_raw('b')], next_cursor='same')),
    ])
    assert [
        job['job_id'] for job in
        HimalayasApiSource(limit=10, session=repeated_cursor, request_interval=0).fetch()
    ] == ['HM_a', 'HM_b']
    assert len(repeated_cursor.calls) == 2


def test_fetch_stops_on_non_string_cursor_and_page_cap(monkeypatch):
    bad_cursor = _FakeSession([
        _FakeResp(payload=_page([_raw('a')], next_cursor=42)),
    ])
    assert len(
        HimalayasApiSource(limit=10, session=bad_cursor, request_interval=0).fetch()
    ) == 1
    assert len(bad_cursor.calls) == 1

    monkeypatch.setattr(himalayas_source, 'MAX_PAGES', 2)
    endless = _FakeSession([
        _FakeResp(payload=_page([_raw('a')], next_cursor='c1')),
        _FakeResp(payload=_page([_raw('b')], next_cursor='c2')),
    ])
    assert [
        job['job_id'] for job in
        HimalayasApiSource(limit=10, session=endless, request_interval=0).fetch()
    ] == ['HM_a', 'HM_b']
    assert len(endless.calls) == 2


def test_page_size_is_clamped_to_the_api_limit():
    session = _FakeSession([_FakeResp(payload=_page([_raw('a')]))])
    HimalayasApiSource(limit=50, page_size=99, session=session, request_interval=0).fetch()
    assert session.calls[0][1]['params'] == {'limit': 20}


def test_retries_server_transport_and_malformed_json_then_succeeds():
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(json_error=True),
        _FakeResp(payload=_page([_raw('a')])),
    ])
    jobs = HimalayasApiSource(limit=1, max_retries=4, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['HM_a']
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(payload=['not-a-dict']),
        _FakeResp(payload={'jobs': 'not-a-list'}),
        _FakeResp(payload={'jobs': None}),
    ):
        session = _FakeSession([response])
        assert HimalayasApiSource(limit=10, session=session, request_interval=0).fetch() == []
        assert len(session.calls) == 1


def test_missing_fields_bad_rows_and_invalid_time_do_not_crash():
    raw = _raw(
        guid='', applicationLink='', title='', companyName='', companySlug='',
        description='<p>Raw <b>HTML</b></p>', pubDate='bad', expiryDate=None,
        minSalary=None, maxSalary=None, currency=None, salaryPeriod=None,
        seniority='bad', categories=[None, '', 'Developer'], parentCategories='bad',
        locationRestrictions=None, timezoneRestrictions=[None, True, -5, 4.5],
    )
    session = _FakeSession([_FakeResp(payload=_page([raw, 'not-a-dict']))])
    jobs = HimalayasApiSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert job['job_id'] == ''
    assert job['company_name'] == '' and job['job_title'] == ''
    assert job['category'] == 'Developer' and job['location'] == ''
    assert job['job_description'] == 'Raw HTML'
    assert job['apply_url'] == '' and job['source_url'] == HIMALAYAS_API_URL
    assert job['publication_date'] == 'bad' and job['expiry_date'] == ''
    assert job['tags'] == ['Developer'] and job['seniority'] == []
    assert job['location_restrictions'] == []
    assert job['timezone_restrictions'] == [-5, 4.5]
    assert job['salary'] == '' and job['salary_min'] == '' and job['salary_max'] == ''


def test_limit_zero_skips_requests():
    session = _FakeSession([])
    assert HimalayasApiSource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'HM_1'}]

    monkeypatch.setattr(himalayas_source, 'HimalayasApiSource', _Stub)
    wrapped = HimalayasJobSource({'max_jobs': 5})
    assert wrapped.name == 'himalayas'
    assert wrapped.fetch()[0]['job_id'] == 'HM_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'himalayas.json'
    monkeypatch.setattr(himalayas_source, 'ROOT_DIR', tmp_path)
    himalayas_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'HM_1'


def test_iso_time_and_salary_text_helpers():
    assert _iso_time(1797558769) == '2026-12-18T01:52:49Z'
    assert _iso_time('1797558769') == '2026-12-18T01:52:49Z'
    assert _iso_time('bad') == 'bad' and _iso_time(None) == ''
    assert _salary_text({'minSalary': 48000, 'maxSalary': 60000, 'currency': 'USD', 'salaryPeriod': 'annual'}) == 'USD 48000-60000 annual'
    assert _salary_text({'minSalary': 100, 'currency': 'EUR'}) == 'EUR 100+'
    assert _salary_text({'maxSalary': 200, 'salaryPeriod': 'monthly'}) == 'up to 200 monthly'
    assert _salary_text({'minSalary': None, 'maxSalary': None, 'currency': 'USD'}) == ''
