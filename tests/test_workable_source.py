"""Workable 公开岗位源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.workable_source as workable_source
from findjobs.job_source import WorkableJobSource, job_key
from findjobs.workable_source import (
    WORKABLE_JOBS_URL,
    WORKABLE_UA,
    WorkableSource,
    _iso_time,
    _location,
    _workplace,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(workable_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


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


def _job(
    *,
    job_id='d31371a4-88d3-4b9a-b4d8-6424e2afdde8',
    title='Software Engineer',
    company='SZNS Solutions LLC',
    locations=None,
    workplace='hybrid',
    description='<h2>About the role</h2><p>Build the API.</p>',
    requirements='<ul><li>Python and SQL</li></ul>',
    benefits='<ul><li>Health care</li></ul>',
    url='https://jobs.workable.com/view/s4Kb/software-engineer-at-szns',
    created='2026-12-24T17:21:02.286Z',
    employment_type='Full-time',
):
    return {
        'id': job_id,
        'title': title,
        'state': 'published',
        'description': description,
        'requirementsSection': requirements,
        'benefitsSection': benefits,
        'employmentType': employment_type,
        'url': url,
        'locations': ['Austin, Texas, United States'] if locations is None else locations,
        'location': {'city': 'Austin', 'subregion': 'Texas', 'countryName': 'United States'},
        'created': created,
        'updated': created,
        'company': {
            'id': 'c-1',
            'title': company,
            'website': 'https://szns.example',
            'image': 'https://workablehr.s3.amazonaws.com/logo.png',
        },
        'workplace': workplace,
        'language': 'en',
    }


def _payload(*jobs, next_token=None):
    payload = {
        'title': 'Workable',
        'totalSize': len(jobs),
        'jobs': list(jobs),
        'autoAppliedFilters': {},
    }
    if next_token:
        payload['nextPageToken'] = next_token
    return payload


def test_fetch_parses_job_and_normalizes_fields():
    session = _FakeSession([_FakeResp(payload=_payload(_job()))])
    jobs = WorkableSource(query='software', location='Austin', workplace='hybrid',
                          limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['WORKABLE_d31371a4-88d3-4b9a-b4d8-6424e2afdde8']
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'SZNS Solutions LLC'
    assert job['job_title'] == 'Software Engineer'
    assert job['location'] == 'Austin, Texas, United States'
    assert job['job_type'] == 'Full-time'
    assert job['job_description'] == 'About the role Build the API.\n\nHealth care'
    assert job['job_requirements'] == 'Python and SQL'
    assert job['apply_url'] == job['source_url'] == (
        'https://jobs.workable.com/view/s4Kb/software-engineer-at-szns'
    )
    assert job['publication_date'] == '2026-12-24T17:21:02Z'
    assert job['workplace_type'] == 'hybrid' and job['remote'] is False
    assert job['company_logo'] == 'https://workablehr.s3.amazonaws.com/logo.png'
    assert job['company_url'] == 'https://szns.example'
    assert job_key(job) == (
        'SZNS Solutions LLC|WORKABLE_d31371a4-88d3-4b9a-b4d8-6424e2afdde8'
    )
    assert session.headers['User-Agent'] == WORKABLE_UA
    url, kwargs = session.calls[0]
    assert url == WORKABLE_JOBS_URL
    assert kwargs['params'] == {
        'limit': 10, 'query': 'software', 'location': 'Austin', 'workplace': 'hybrid',
    }


def test_fetch_follows_next_page_token_and_dedupes():
    session = _FakeSession([
        _FakeResp(payload=_payload(_job(job_id='a'), _job(job_id='b'), next_token='tok-1')),
        _FakeResp(payload=_payload(_job(job_id='b'), _job(job_id='c', title='Data Engineer'),
                                   next_token='tok-2')),
        _FakeResp(payload=_payload(_job(job_id='d', title='Platform Engineer'))),
    ])
    jobs = WorkableSource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['WORKABLE_a', 'WORKABLE_b', 'WORKABLE_c', 'WORKABLE_d']
    assert [call[1]['params'] for call in session.calls] == [
        {'limit': 10},
        {'limit': 8, 'nextPageToken': 'tok-1'},
        {'limit': 7, 'nextPageToken': 'tok-2'},
    ]


def test_fetch_respects_limit_without_extra_page():
    session = _FakeSession([_FakeResp(payload=_payload(
        _job(job_id='a'), _job(job_id='b'), _job(job_id='c'), next_token='tok-1',
    ))])
    jobs = WorkableSource(limit=2, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['WORKABLE_a', 'WORKABLE_b']
    assert len(session.calls) == 1
    assert session.calls[0][1]['params'] == {'limit': 2}


def test_fetch_stops_on_repeated_cursor_and_missing_jobs():
    session = _FakeSession([
        _FakeResp(payload=_payload(_job(job_id='a'), next_token='same')),
        _FakeResp(payload=_payload(_job(job_id='b'), next_token='same')),
    ])
    jobs = WorkableSource(limit=10, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == ['WORKABLE_a', 'WORKABLE_b']
    assert len(session.calls) == 2

    session = _FakeSession([_FakeResp(payload={'title': 'Workable'})])
    assert WorkableSource(limit=10, session=session, request_interval=0).fetch() == []


def test_workplace_mapping_and_invalid_rejected():
    assert _workplace({'workplace': 'remote'}) == 'remote'
    assert _workplace({'workplace': 'on_site'}) == 'on_site'
    assert _workplace({'workplace': 'on-site'}) == 'on_site'
    assert _workplace({'workplace': 'unknown'}) == ''
    assert _location({'locations': ['TELECOMMUTE', 'Austin, Texas, United States']}) == (
        'TELECOMMUTE, Austin, Texas, United States'
    )
    assert _location({'location': {'city': 'Austin', 'subregion': 'Texas', 'countryName': 'United States'}}) == (
        'Austin, Texas, United States'
    )
    assert _iso_time('2026-12-24T17:21:02.286Z') == '2026-12-24T17:21:02Z'
    assert _iso_time('not a date') == 'not a date'
    with pytest.raises(ValueError):
        WorkableSource(workplace='anywhere')


def test_remote_on_site_and_missing_optional_sections():
    remote = _job(job_id='r', workplace='remote', benefits='', requirements='',
                  locations=['TELECOMMUTE'], description='<p>Remote role.</p>')
    on_site = _job(job_id='s', workplace='on_site', locations=[], company='')
    remote = dict(remote, company={'title': 'Acme'})
    on_site = dict(on_site, company=None, location={'city': 'Tokyo', 'countryName': 'Japan'})
    session = _FakeSession([_FakeResp(payload=_payload(remote, on_site))])
    jobs = WorkableSource(limit=10, session=session, request_interval=0).fetch()

    assert jobs[0]['remote'] is True and jobs[0]['workplace_type'] == 'remote'
    assert jobs[0]['job_description'] == 'Remote role.' and jobs[0]['job_requirements'] == ''
    assert jobs[0]['location'] == 'TELECOMMUTE'
    assert jobs[1]['company_name'] == '' and jobs[1]['workplace_type'] == 'on_site'
    assert jobs[1]['location'] == 'Tokyo, Japan'


def test_retries_server_error_then_succeeds_and_404_skips():
    session = _FakeSession([
        _FakeResp(500),
        _FakeResp(payload=_payload(_job())),
    ])
    jobs = WorkableSource(limit=10, session=session, request_interval=0).fetch()
    assert len(jobs) == 1 and len(session.calls) == 2

    session = _FakeSession([_FakeResp(404)])
    assert WorkableSource(limit=10, session=session, request_interval=0).fetch() == []
    assert len(session.calls) == 1

    session = _FakeSession([requests.ConnectionError('down')] * 3)
    assert WorkableSource(limit=10, max_retries=3, session=session, request_interval=0).fetch() == []
    assert len(session.calls) == 3


def test_limit_zero_skips_requests():
    session = _FakeSession([_FakeResp(payload=_payload(_job()))])
    assert WorkableSource(limit=0, session=session, request_interval=0).fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, query='', location='', workplace='', limit=100):
            seen.update(query=query, location=location, workplace=workplace, limit=limit)

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'WORKABLE_1', 'job_title': 'Engineer'}]

    monkeypatch.setattr('findjobs.workable_source.WorkableSource', _Stub)
    wrapped = WorkableJobSource({
        'query': 'engineer', 'location': 'London', 'workplace': 'remote', 'max_jobs': 5,
    })
    assert wrapped.fetch()[0]['job_id'] == 'WORKABLE_1'
    assert seen == {'query': 'engineer', 'location': 'London', 'workplace': 'remote', 'limit': 5}

    out = tmp_path / 'workable.json'
    monkeypatch.setattr(workable_source, 'ROOT_DIR', tmp_path)
    workable_source.main([
        '-m', '1', '-q', 'engineer', '--location', 'London', '--workplace', 'remote', '-f', out.name,
    ])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'WORKABLE_1'
