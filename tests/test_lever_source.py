"""Lever 招聘板源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.lever_source as lever_source
from findjobs.job_source import LeverJobSource, canonicalize, job_key
from findjobs.lever_source import DEFAULT_COMPANIES, LeverApiSource, _created_at

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(lever_source.time, 'sleep', lambda *_: None)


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
    return f'https://api.lever.co/v0/postings/{company}'


def _payload(job_id='abc-123', title='Research Engineer', **over):
    payload = {
        'id': job_id,
        'text': title,
        'createdAt': 1766035200000,
        'categories': {
            'team': 'Research',
            'location': 'Singapore, Singapore',
            'commitment': 'Full-time',
            'allLocations': ['Singapore, Singapore'],
        },
        'descriptionPlain': 'Build   agents\nand evaluate them.',
        'hostedUrl': f'https://jobs.lever.co/acme/{job_id}',
        'applyUrl': f'https://jobs.lever.co/acme/{job_id}/apply',
        'workplaceType': 'hybrid',
    }
    payload.update(over)
    return payload


def _source(company, responses) -> LeverApiSource:
    session = _FakeSession({_url(company): responses})
    return LeverApiSource(companies=[company], session=session, request_interval=0)


def test_fetch_normalizes_lever_fields_to_canonical_schema():
    session = _FakeSession({_url('acme'): _FakeResp(200, [_payload()])})
    source = LeverApiSource(companies=['acme'], session=session, request_interval=0)
    jobs = source.fetch()
    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'acme'
    assert job['job_title'] == 'Research Engineer'
    assert job['job_id'] == 'LV_abc-123'
    assert job['category'] == 'Research'
    assert job['location'] == 'Singapore, Singapore'
    assert job['job_type'] == 'Full-time'
    assert job['job_description'] == 'Build agents and evaluate them.'
    assert job['apply_url'] == 'https://jobs.lever.co/acme/abc-123/apply'
    assert job['source_url'] == _url('acme')
    assert job['publication_date'] == '2025-12-18T05:20:00Z'
    assert job['workplace_type'] == 'hybrid'
    assert session.calls == [{'url': _url('acme'), 'params': {'mode': 'json'}, 'timeout': 60}]
    assert session.headers['User-Agent'] == lever_source.LEVER_UA
    assert job_key(job) == 'acme|LV_abc-123'


def test_created_at_accepts_numeric_string_and_preserves_other_values():
    assert _created_at('1766035200000') == '2025-12-18T05:20:00Z'
    assert _created_at('2026-12-01') == '2026-12-01'
    assert _created_at(None) == ''


def test_description_falls_back_to_html_and_location_list():
    raw = _payload(
        descriptionPlain='',
        description='<p>Build <strong>agents</strong>.</p>',
        categories={'team': '', 'allLocations': ['Austin, TX', 'London, UK'], 'commitment': ''},
    )
    source = _source('acme', _FakeResp(200, [raw]))
    job = source.fetch()[0]
    assert job['job_description'] == 'Build agents.'
    assert job['location'] == 'Austin, TX, London, UK'


def test_retries_server_error_then_succeeds():
    source = _source('acme', [_FakeResp(500), _FakeResp(200, [_payload()])])
    jobs = source.fetch()
    assert len(jobs) == 1
    assert len(source.session.calls) == 2


def test_404_skips_company_and_preserves_other_boards():
    source = LeverApiSource(
        companies=['missing', 'acme'],
        session=_FakeSession({
            _url('missing'): _FakeResp(404),
            _url('acme'): _FakeResp(200, [_payload()]),
        }),
        request_interval=0,
    )
    jobs = source.fetch()
    assert len(jobs) == 1 and jobs[0]['company_name'] == 'acme'


def test_non_list_payload_returns_empty():
    source = _source('acme', _FakeResp(200, {'jobs': []}))
    assert source.fetch() == []


def test_limit_zero_skips_requests():
    source = _source('acme', _FakeResp(200, [_payload()]))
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
            return [canonicalize(_payload()) | {'job_id': 'LV_abc-123'}]

    monkeypatch.setattr('findjobs.lever_source.LeverApiSource', _Stub)
    wrapped = LeverJobSource({'companies': 'acme, other', 'max_jobs': 5})
    assert wrapped.fetch()[0]['job_id'] == 'LV_abc-123'
    assert seen == {'companies': ['acme', 'other'], 'limit': 5}

    out = tmp_path / 'lever.json'
    monkeypatch.setattr(lever_source, 'ROOT_DIR', tmp_path)
    lever_source.main(['-c', 'acme', '-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'LV_abc-123'


def test_default_companies_are_read_only_verified_slugs():
    assert DEFAULT_COMPANIES == ('palantir', 'spotify', 'shieldai')
