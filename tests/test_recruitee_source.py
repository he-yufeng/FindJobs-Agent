"""Recruitee 招聘板源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.recruitee_source as recruitee_source
from findjobs.job_source import RecruiteeJobSource, canonicalize, job_key
from findjobs.recruitee_source import DEFAULT_COMPANIES, RecruiteeApiSource, _iso_time

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(recruitee_source.time, 'sleep', lambda *_: None)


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
    return f'https://{company}.recruitee.com/api/offers/'


def _payload(job_id=2867588, title='Branch Manager, France', **over):
    payload = {
        'id': job_id,
        'title': title,
        'status': 'published',
        'company_name': 'bunq',
        'department': 'Support & Operations',
        'location': 'Paris, Île-de-France, France',
        'city': 'Paris',
        'state_name': 'Île-de-France',
        'country': 'France',
        'employment_type_code': 'fulltime_permanent',
        'description': '<p>At <b>bunq</b> we build banking.</p>',
        'requirements': '<ul><li>Regulator contact</li></ul>',
        'careers_url': f'https://careers.bunq.com/o/{job_id}',
        'careers_apply_url': f'https://careers.bunq.com/o/{job_id}/c/new',
        'published_at': '2026-12-15 10:26:39 UTC',
        'updated_at': '2026-12-18 16:00:57 UTC',
        'close_at': None,
        'remote': False,
        'hybrid': True,
        'on_site': False,
        'tags': ['banking'],
        'experience_code': 'experienced',
        'salary': {'min': 50000, 'max': 70000, 'currency': 'EUR', 'period': 'year'},
        'slug': 'branch-manager-france',
    }
    payload.update(over)
    return payload


def _source(company, responses) -> RecruiteeApiSource:
    session = _FakeSession({_url(company): responses})
    return RecruiteeApiSource(companies=[company], session=session, request_interval=0)


def test_fetch_normalizes_recruitee_fields_to_canonical_schema():
    session = _FakeSession({_url('bunq'): _FakeResp(200, {'offers': [_payload()]})})
    source = RecruiteeApiSource(companies=['bunq'], session=session, request_interval=0)
    jobs = source.fetch()
    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'bunq'
    assert job['job_title'] == 'Branch Manager, France'
    assert job['job_id'] == 'RECRUITEE_2867588'
    assert job['category'] == 'Support & Operations'
    assert job['location'] == 'Paris, Île-de-France, France'
    assert job['job_type'] == 'fulltime_permanent'
    assert job['job_description'] == 'At bunq we build banking.'
    assert job['job_requirements'] == 'Regulator contact'
    assert job['apply_url'] == 'https://careers.bunq.com/o/2867588/c/new'
    assert job['source_url'] == 'https://careers.bunq.com/o/2867588'
    assert job['publication_date'] == '2026-12-15T10:26:39Z'
    assert job['updated_at'] == '2026-12-18T16:00:57Z'
    assert job['workplace_type'] == 'hybrid'
    assert job['seniority'] == 'experienced'
    assert job['tags'] == ['banking']
    assert job['salary'] == 'EUR 50000-70000 year'
    assert (job['salary_min'], job['salary_max']) == (50000, 70000)
    assert (job['salary_currency'], job['salary_period']) == ('EUR', 'year')
    assert job['company_slug'] == 'bunq'
    assert job['job_slug'] == 'branch-manager-france'
    assert session.calls == [{'url': _url('bunq'), 'params': None, 'timeout': 60}]
    assert session.headers['User-Agent'] == recruitee_source.RECRUITEE_UA
    assert job_key(job) == 'bunq|RECRUITEE_2867588'


def test_non_published_and_untitled_offers_are_skipped():
    payload = {'offers': [
        _payload(job_id=1, title='Draft role', status='draft'),
        _payload(job_id=2, title='', status='published'),
        _payload(job_id=3, title='Live role'),
    ]}
    source = _source('bunq', _FakeResp(200, payload))
    jobs = source.fetch()
    assert [job['job_title'] for job in jobs] == ['Live role']


def test_location_falls_back_to_city_state_country():
    raw = _payload(location='', city='Paris', state_name='IDF', country='France')
    job = _source('bunq', _FakeResp(200, {'offers': [raw]})).fetch()[0]
    assert job['location'] == 'Paris, IDF, France'


def test_remote_and_on_site_workplace_types_and_partial_salary():
    remote = _payload(job_id=1, remote=True, hybrid=False, on_site=False,
                      salary={'min': 40000, 'max': None, 'currency': 'EUR', 'period': 'year'})
    onsite = _payload(job_id=2, remote=False, hybrid=False, on_site=True,
                      salary={'min': None, 'max': 90000, 'currency': 'USD', 'period': 'month'})
    jobs = _source('bunq', _FakeResp(200, {'offers': [remote, onsite]})).fetch()
    assert jobs[0]['workplace_type'] == 'remote'
    assert jobs[0]['salary'] == 'EUR 40000+ year'
    assert jobs[1]['workplace_type'] == 'on_site'
    assert jobs[1]['salary'] == 'USD up to 90000 month'


def test_iso_time_accepts_recruitee_format_and_preserves_other_values():
    assert _iso_time('2026-12-15 10:26:39 UTC') == '2026-12-15T10:26:39Z'
    assert _iso_time('2026-12-01') == '2026-12-01'
    assert _iso_time(None) == ''


def test_retries_server_error_then_succeeds():
    source = _source('bunq', [_FakeResp(500), _FakeResp(200, {'offers': [_payload()]})])
    jobs = source.fetch()
    assert len(jobs) == 1
    assert len(source.session.calls) == 2


def test_404_skips_company_and_preserves_other_boards():
    source = RecruiteeApiSource(
        companies=['missing', 'bunq'],
        session=_FakeSession({
            _url('missing'): _FakeResp(404),
            _url('bunq'): _FakeResp(200, {'offers': [_payload()]}),
        }),
        request_interval=0,
    )
    jobs = source.fetch()
    assert len(jobs) == 1 and jobs[0]['company_name'] == 'bunq'


def test_non_object_payload_returns_empty():
    source = _source('bunq', _FakeResp(200, [_payload()]))
    assert source.fetch() == []


def test_limit_zero_skips_requests():
    source = _source('bunq', _FakeResp(200, {'offers': [_payload()]}))
    source.limit = 0
    assert source.fetch() == []
    assert source.session.calls == []


def test_wrapper_parses_companies_and_main_writes_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, companies=None, limit=300):
            seen['companies'] = companies
            seen['limit'] = limit

        def fetch(self):
            return [canonicalize(_payload()) | {'job_id': 'RECRUITEE_2867588'}]

    monkeypatch.setattr('findjobs.recruitee_source.RecruiteeApiSource', _Stub)
    wrapped = RecruiteeJobSource({'companies': 'bunq, personio', 'max_jobs': 5})
    assert wrapped.fetch()[0]['job_id'] == 'RECRUITEE_2867588'
    assert seen == {'companies': ['bunq', 'personio'], 'limit': 5}

    out = tmp_path / 'recruitee.json'
    monkeypatch.setattr(recruitee_source, 'ROOT_DIR', tmp_path)
    recruitee_source.main(['-c', 'bunq', '-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'RECRUITEE_2867588'


def test_default_companies_are_read_only_verified_slugs():
    assert DEFAULT_COMPANIES == ('bunq', 'personio', 'peak')
