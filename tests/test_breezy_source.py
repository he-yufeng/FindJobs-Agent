"""Breezy HR 公开招聘 JSON 源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.breezy_source as breezy_source
from findjobs.breezy_source import BreezyApiSource, DEFAULT_COMPANIES
from findjobs.job_source import job_key

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}

POSTINGS = [
    {
        'id': 'e60b44edb7ee',
        'friendly_id': 'e60b44edb7ee-cyber-defense-analyst',
        'name': 'Cyber Defense Analyst [Various Levels] Contingent',
        'url': 'https://lufco.breezy.hr/p/e60b44edb7ee-cyber-defense-analyst',
        'published_date': '2026-10-27T13:05:34.686Z',
        'type': {'id': 'fullTime', 'name': 'Full-Time'},
        'department': 'DOD Solutions',
        'salary': '$110,000 - $140,000',
        'location': {
            'name': 'Belleville, IL',
            'city': 'Belleville',
            'state': {'id': 'IL', 'name': 'Illinois'},
            'country': {'name': 'United States', 'id': 'US'},
            'primary': True,
            'is_remote': False,
        },
        'locations': [
            {
                'name': 'Belleville, IL',
                'city': 'Belleville',
                'state': {'id': 'IL', 'name': 'Illinois'},
                'country': {'name': 'United States', 'id': 'US'},
                'primary': True,
                'is_remote': False,
            }
        ],
        'company': {
            'name': 'Lufco',
            'friendly_id': 'lufco',
            'logo_url': 'https://gallery-cdn.breezy.hr/logo.png',
        },
    },
    {
        'id': 'a2b3c4d5e6f7',
        'name': 'Business Developer Manager',
        'url': 'https://simera-sense.breezy.hr/p/a2b3c4d5e6f7-business-developer',
        'published_date': '2026-12-01T08:30:00Z',
        'type': {'name': 'Contract'},
        'department': ['Sales', 'Growth'],
        'location': {'name': 'Remote (EU)', 'is_remote': True, 'primary': True},
        'locations': [{'name': 'Remote (EU)', 'is_remote': True, 'primary': True}],
        'company': {'name': 'Simera Sense', 'friendly_id': 'simera-sense'},
    },
]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(breezy_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text=''):
        self.status_code = status_code
        if payload is None:
            raw = text.encode('utf-8')
        else:
            raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.content = raw
        # requests defaults text/* without a charset to ISO-8859-1; the adapter
        # must parse bytes so live UTF-8 text is not mojibake.
        self.text = raw.decode('latin-1')


class _FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []

    def get(self, url, timeout=None, **_kwargs):
        self.calls.append({'url': url, 'timeout': timeout})
        item = self.routes.get(url, _FakeResp(500, text='missing'))
        if isinstance(item, list):
            assert item, f'no fake responses left for {url}'
            item = item.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _url(company: str) -> str:
    return f'https://{company}.breezy.hr/json'


def test_fetch_normalizes_breezy_json_fields():
    session = _FakeSession({_url('lufco'): _FakeResp(200, POSTINGS[:1])})
    jobs = BreezyApiSource(companies=['lufco'], session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Lufco'
    assert job['job_title'] == 'Cyber Defense Analyst [Various Levels] Contingent'
    assert job['job_id'] == 'BREEZY_e60b44edb7ee'
    assert job['category'] == 'DOD Solutions'
    assert job['location'] == 'Belleville, IL'
    assert job['job_type'] == 'Full-Time'
    assert job['job_description'] == ''
    assert job['job_requirements'] == ''
    assert job['apply_url'] == job['source_url'] == (
        'https://lufco.breezy.hr/p/e60b44edb7ee-cyber-defense-analyst'
    )
    assert job['publication_date'] == '2026-10-27T13:05:34.686000Z'
    assert job['salary'] == '$110,000 - $140,000'
    assert job['remote'] is False
    assert job['workplace_type'] == ''
    assert job['company_slug'] == 'lufco'
    assert job['company_logo'] == 'https://gallery-cdn.breezy.hr/logo.png'
    assert session.headers['User-Agent'] == breezy_source.BREEZY_UA
    assert session.calls == [{'url': _url('lufco'), 'timeout': 60}]
    assert job_key(job) == 'Lufco|BREEZY_e60b44edb7ee'


def test_remote_flag_and_fallback_company_name_location_and_category():
    session = _FakeSession({_url('simera-sense'): _FakeResp(200, POSTINGS[1:])})
    job = BreezyApiSource(
        companies=['simera-sense'], session=session, request_interval=0
    ).fetch()[0]

    assert job['company_name'] == 'Simera Sense'
    assert job['job_id'] == 'BREEZY_a2b3c4d5e6f7'
    assert job['location'] == 'Remote (EU)'
    assert job['remote'] is True
    assert job['workplace_type'] == 'remote'
    assert job['category'] == 'Sales, Growth'
    assert job['job_type'] == 'Contract'
    assert job['publication_date'] == '2026-12-01T08:30:00Z'

    fallback = dict(POSTINGS[1])
    fallback.pop('company')
    fallback.pop('url')
    fallback['location'] = {'city': 'Lisbon', 'state': {'name': 'Lisbon'}, 'country': {'name': 'Portugal'}, 'is_remote': False}
    fallback['locations'] = [fallback['location']]
    session2 = _FakeSession({_url('simera-sense'): _FakeResp(200, [fallback])})
    job2 = BreezyApiSource(
        companies=['simera-sense'], session=session2, request_interval=0
    ).fetch()[0]
    assert job2['company_name'] == 'simera-sense'
    assert job2['location'] == 'Lisbon, Lisbon, Portugal'
    assert job2['remote'] is False
    assert job2['workplace_type'] == ''
    assert job2['source_url'] == _url('simera-sense')


def test_utf8_bytes_are_not_mojibaked():
    payload = [{
        'id': '1',
        'name': 'Senior Engineer – München',
        'url': 'https://lufco.breezy.hr/p/1',
        'company': {'name': 'Lufco'},
    }]
    session = _FakeSession({_url('lufco'): _FakeResp(200, payload)})
    job = BreezyApiSource(companies=['lufco'], session=session, request_interval=0).fetch()[0]
    assert job['job_title'] == 'Senior Engineer – München'


def test_fetch_skips_invalid_slugs_untitled_duplicates_and_respects_limit():
    postings = POSTINGS + [
        {'id': 'e60b44edb7ee', 'name': 'Duplicate'},
        {'id': '999', 'name': ''},
        {'id': '1000', 'name': 'Third role'},
        'not-an-object',
    ]
    session = _FakeSession({_url('lufco'): _FakeResp(200, postings)})
    jobs = BreezyApiSource(
        companies=['bad_slug', '-oops', 'Lufco', 'lufco'],
        limit=4,
        session=session,
        request_interval=0,
    ).fetch()

    assert [job['job_id'] for job in jobs] == [
        'BREEZY_e60b44edb7ee', 'BREEZY_a2b3c4d5e6f7', 'BREEZY_1000',
    ]
    assert session.calls == [{'url': _url('lufco'), 'timeout': 60}]


def test_limit_stops_before_next_company_and_zero_limit_skips():
    session = _FakeSession({
        _url('lufco'): _FakeResp(200, POSTINGS),
        _url('simera-sense'): _FakeResp(200, POSTINGS[1:]),
    })
    jobs = BreezyApiSource(
        companies=['lufco', 'simera-sense'], limit=1, session=session, request_interval=0
    ).fetch()
    assert [job['job_id'] for job in jobs] == ['BREEZY_e60b44edb7ee']
    assert [call['url'] for call in session.calls] == [_url('lufco')]

    empty = BreezyApiSource(companies=['lufco'], limit=0, session=_FakeSession({})).fetch()
    assert empty == []


def test_retries_server_error_bad_json_and_429_then_succeeds():
    session = _FakeSession({_url('lufco'): [
        _FakeResp(500, text='boom'),
        _FakeResp(200, text='{not json'),
        _FakeResp(429, text='slow down'),
        _FakeResp(200, POSTINGS),
    ]})
    jobs = BreezyApiSource(
        companies=['lufco'], session=session, request_interval=0, max_retries=4
    ).fetch()
    assert len(jobs) == 2
    assert len(session.calls) == 4


def test_retries_request_exception_then_succeeds():
    session = _FakeSession({_url('lufco'): [
        requests.ConnectionError('boom'),
        _FakeResp(200, POSTINGS),
    ]})
    jobs = BreezyApiSource(companies=['lufco'], session=session, request_interval=0).fetch()
    assert len(jobs) == 2
    assert len(session.calls) == 2


def test_404_non_200_and_non_list_payloads_skip_without_raising():
    sessions = [
        _FakeSession({_url('missing'): _FakeResp(404, text='not found')}),
        _FakeSession({_url('denied'): _FakeResp(403, text='forbidden')}),
        _FakeSession({_url('weird'): _FakeResp(200, {'jobs': []})}),
    ]
    for company, session in zip(('missing', 'denied', 'weird'), sessions):
        assert BreezyApiSource(companies=[company], session=session, request_interval=0).fetch() == []
        assert len(session.calls) == 1


def test_default_companies_are_documented_live_boards():
    assert DEFAULT_COMPANIES == ('lufco', 'simera-sense')
