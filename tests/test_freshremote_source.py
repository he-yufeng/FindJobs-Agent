"""FreshRemoteRoles 源适配器测试。HTTP 全部 mock，不碰真实 API。"""

import json

import pytest
import requests

import findjobs.freshremote_source as freshremote_source
from findjobs.freshremote_source import (
    FreshRemoteRolesSource,
    FRESHREMOTE_BASE_URL,
    FRESHREMOTE_UA,
)
from findjobs.job_source import default_sources

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(freshremote_source.time, 'sleep', lambda *_: None)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text='', content=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        if content is not None:
            self.content = content
        elif payload is not None:
            self.content = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        else:
            self.content = text.encode('utf-8')
        self.text = self.content.decode('utf-8', 'replace')

    def json(self):
        if self._payload is None:
            raise ValueError('no json')
        return self._payload


class StubSession:
    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []

    def get(self, url, timeout=None, **_kwargs):
        self.calls.append({'url': url, 'timeout': timeout})
        item = self.routes.get(url, FakeResponse(404, text='not found'))
        if isinstance(item, list):
            assert item, f'no fake responses left for {url}'
            item = item.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def fs_job(**overrides):
    job = {
        'id': '004719f86e6f7c4bd76dada3b7bfacfe',
        'title': 'Backend Engineer',
        'company': 'Nabi',
        'url': 'https://freshremoteroles.com/jobs/nabi-backend-engineer',
        'direction': 'engineering',
        'worldwide': True,
        'countries': ['US'],
        'regions': ['north-america'],
        'location': None,
        'published_at': '2026-12-31T12:02:45.859Z',
        'salary': {
            'label': None,
            'ranges': [
                {'min': 120000, 'max': 150000, 'currency': 'USD', 'interval': 'year'},
                {'min': None, 'max': 90, 'currency': 'USD', 'interval': 'hour'},
            ],
        },
        'employment_type': {'code': 'FULL_TIME', 'label': 'Full-time'},
        'levels': [{'code': 'senior', 'label': 'Senior'}],
        'technologies': [{'code': 'python', 'label': 'Python'}],
        'description': 'First part',
        'next_description': None,
    }
    job.update(overrides)
    return job


def first_url() -> str:
    return f'{FRESHREMOTE_BASE_URL}/api/v1/jobs?include=description'


def page(jobs, next_link=None, snapshot='a' * 32):
    return {
        'snapshot': snapshot,
        'as_of': '2026-12-31T12:02:45.859Z',
        'page': 1,
        'page_size': 100,
        'total': len(jobs),
        'jobs': jobs,
        'next': next_link,
    }


def test_maps_fields_and_uses_returned_url_as_source_url():
    session = StubSession({first_url(): FakeResponse(200, page([fs_job()]))})
    jobs = FreshRemoteRolesSource(session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Nabi'
    assert job['job_title'] == 'Backend Engineer'
    assert job['job_id'] == 'FRR_004719f86e6f7c4bd76dada3b7bfacfe'
    assert job['category'] == 'engineering'
    assert job['location'] == 'US, north-america'
    assert job['job_type'] == 'Full-time'
    assert job['job_description'] == 'First part'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == job['source_url'] == (
        'https://freshremoteroles.com/jobs/nabi-backend-engineer'
    )
    assert job['publication_date'] == '2026-12-31T12:02:45.859000Z'
    assert job['salary'] == 'USD 120000-150000/year; USD up to 90/hour'
    assert job['remote'] is True
    assert job['workplace_type'] == 'remote'
    assert job['levels'] == ['Senior']
    assert job['technologies'] == ['Python']
    assert job['countries'] == ['US']
    assert job['worldwide'] is True
    assert session.headers['User-Agent'] == FRESHREMOTE_UA
    assert session.calls == [{'url': first_url(), 'timeout': 20}]


def test_description_parts_are_followed_and_joined_without_separator():
    job = fs_job(
        description='hello ',
        next_description='/api/v1/jobs/frr-1/description?part=2&snapshot=' + 'a' * 32,
    )
    part2_url = f'{FRESHREMOTE_BASE_URL}/api/v1/jobs/frr-1/description?part=2&snapshot=' + 'a' * 32
    part3_url = f'{FRESHREMOTE_BASE_URL}/api/v1/jobs/frr-1/description?part=3&snapshot=' + 'a' * 32
    session = StubSession({
        first_url(): FakeResponse(200, page([job])),
        part2_url: FakeResponse(200, {
            'snapshot': 'a' * 32,
            'description': 'world',
            'next_description': '/api/v1/jobs/frr-1/description?part=3&snapshot=' + 'a' * 32,
        }),
        part3_url: FakeResponse(200, {
            'snapshot': 'a' * 32,
            'description': '!',
            'next_description': None,
        }),
    })
    jobs = FreshRemoteRolesSource(session=session, request_interval=0).fetch()
    assert jobs[0]['job_description'] == 'hello world!'
    assert [call['url'] for call in session.calls] == [first_url(), part2_url, part3_url]


def test_follows_short_page_next_and_dedupes_ids():
    second_url = f'{FRESHREMOTE_BASE_URL}/api/v1/jobs?include=description&page=2&snapshot=' + 'a' * 32
    session = StubSession({
        first_url(): FakeResponse(200, page(
            [fs_job()],
            next_link='/api/v1/jobs?include=description&page=2&snapshot=' + 'a' * 32,
        )),
        second_url: FakeResponse(200, page([
            fs_job(),
            fs_job(id='second', title='Data Engineer'),
        ])),
    })
    jobs = FreshRemoteRolesSource(session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == [
        'FRR_004719f86e6f7c4bd76dada3b7bfacfe',
        'FRR_second',
    ]


def test_max_jobs_stops_without_requesting_next_page():
    next_link = '/api/v1/jobs?include=description&page=2&snapshot=' + 'a' * 32
    session = StubSession({
        first_url(): FakeResponse(200, page([fs_job(), fs_job(id='second')], next_link=next_link)),
    })
    jobs = FreshRemoteRolesSource(session=session, max_jobs=1, request_interval=0).fetch()
    assert len(jobs) == 1
    assert len(session.calls) == 1


def test_max_jobs_zero_skips_requests():
    session = StubSession({})
    assert FreshRemoteRolesSource(session=session, max_jobs=0, request_interval=0).fetch() == []
    assert session.calls == []


def test_filter_builds_single_first_page_parameter_and_rejects_two():
    session = StubSession({
        f'{FRESHREMOTE_BASE_URL}/api/v1/jobs?include=description&country=DE':
            FakeResponse(200, page([fs_job()])),
    })
    jobs = FreshRemoteRolesSource(session=session, country='de', request_interval=0).fetch()
    assert len(jobs) == 1
    assert session.calls[0]['url'].endswith('?include=description&country=DE')
    for kwargs in (
        {'country': 'DE', 'region': 'europe'},
        {'worldwide': True, 'direction': 'engineering'},
    ):
        with pytest.raises(ValueError):
            FreshRemoteRolesSource(**kwargs)


def test_snapshot_mismatch_restarts_from_first_page():
    session = StubSession({
        first_url(): [
            FakeResponse(200, page([fs_job()], snapshot='a' * 32)),
            FakeResponse(200, page([fs_job()], snapshot='a' * 32)),
        ],
    })
    # Override the session to return a mismatching second page on the first pass.
    second_url = f'{FRESHREMOTE_BASE_URL}/api/v1/jobs?include=description&page=2&snapshot=' + 'a' * 32
    session.routes = {
        first_url(): [
            FakeResponse(200, page([fs_job()], next_link='/api/v1/jobs?include=description&page=2&snapshot=' + 'a' * 32, snapshot='a' * 32)),
            FakeResponse(200, page([fs_job()], next_link='/api/v1/jobs?include=description&page=2&snapshot=' + 'a' * 32, snapshot='a' * 32)),
        ],
        second_url: [
            FakeResponse(200, page([fs_job()], snapshot='b' * 32)),
            FakeResponse(200, page([fs_job()], snapshot='a' * 32)),
        ],
    }
    jobs = FreshRemoteRolesSource(session=session, request_interval=0).fetch()
    assert len(jobs) == 1
    assert len(session.calls) == 4


def test_http_409_restarts_and_retry_after_is_honored():
    waits = []
    original_sleep = freshremote_source.time.sleep
    freshremote_source.time.sleep = waits.append
    try:
        session = StubSession({
            first_url(): [
                FakeResponse(200, page([fs_job()])),
                FakeResponse(200, page([fs_job()])),
            ],
        })
        session.routes[first_url()].insert(
            0,
            FakeResponse(409, {'error': {'code': 'catalog_changed'}}),
        )
        # second call returns the queued 503 then the page, so put a 503 in front.
        session.routes[first_url()].insert(1, FakeResponse(503, headers={'Retry-After': '7'}))
        jobs = FreshRemoteRolesSource(session=session, request_interval=0).fetch()
        assert len(jobs) == 1
        assert 7.0 in waits
    finally:
        freshremote_source.time.sleep = original_sleep


def test_rejects_off_site_next_and_returns_empty():
    session = StubSession({
        first_url(): FakeResponse(200, page([fs_job()], next_link='https://evil.example/next')),
    })
    assert FreshRemoteRolesSource(session=session, request_interval=0).fetch() == []
    assert len(session.calls) == 1


def test_skips_untitled_and_survives_network_error():
    session = StubSession({
        first_url(): FakeResponse(200, page([
            {'id': 'no-title', 'company': 'Acme'},
            fs_job(id='', title='No Id'),
        ])),
    })
    jobs = FreshRemoteRolesSource(session=session, request_interval=0).fetch()
    assert len(jobs) == 1
    assert jobs[0]['job_id'] == ''
    assert jobs[0]['job_title'] == 'No Id'

    failing = StubSession({first_url(): requests.RequestException('offline')})
    assert FreshRemoteRolesSource(session=failing, request_interval=0, max_retries=2).fetch() == []


def test_default_sources_can_include_freshremote():
    sources = default_sources(freshremote={'max_jobs': 1})
    assert [source.name for source in sources] == ['company-crawlers', 'freshremote']
