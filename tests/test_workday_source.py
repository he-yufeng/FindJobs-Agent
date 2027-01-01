"""Workday 公开招聘源测试。HTTP 全部 mock，不碰真实 API。"""

import json

import pytest
import requests

from findjobs.job_source import default_sources
from findjobs.workday_source import (
    WorkdayApiSource,
    WORKDAY_UA,
    _api_base,
    _parse_spec,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr('findjobs.workday_source.time.sleep', lambda *_: None)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text=''):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.content = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else text.encode('utf-8')
        self.text = self.content.decode('utf-8', 'replace')

    def json(self):
        if self._payload is None:
            raise ValueError('no json')
        return self._payload


class StubSession:
    def __init__(self, post_routes, get_routes=None):
        self.post_routes = post_routes
        self.get_routes = get_routes or {}
        self.headers = {}
        self.calls = []

    @staticmethod
    def _take(routes, url):
        item = routes.get(url, FakeResponse(404, text='not found'))
        if isinstance(item, list):
            assert item, f'no fake responses left for {url}'
            item = item.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url, json=None, timeout=None, **_kwargs):
        self.calls.append({'method': 'POST', 'url': url, 'json': json, 'timeout': timeout})
        return self._take(self.post_routes, url)

    def get(self, url, timeout=None, **_kwargs):
        self.calls.append({'method': 'GET', 'url': url, 'timeout': timeout})
        return self._take(self.get_routes, url)


def wd_posting(req_id='JR1', title='Backend Engineer', path=None):
    return {
        'title': title,
        'externalPath': path or f'/job/Remote/{title.replace(" ", "-")}_{req_id}',
        'locationsText': 'Remote - US',
        'postedOn': 'Posted Today',
        'bulletFields': [req_id],
    }


def wd_detail(req_id='JR1', title='Backend Engineer', remote='Remote - US', description='<p>Build <b>APIs</b></p>'):
    return {
        'jobPostingInfo': {
            'title': title,
            'jobReqId': req_id,
            'jobDescription': description,
            'location': 'Remote - US',
            'startDate': '2026-12-31',
            'timeType': 'Full time',
            'jobFamily': 'Engineering',
            'remoteType': remote,
            'externalUrl': f'https://acme.wd5.myworkdayjobs.com/Careers/job/Remote/{req_id}',
        }
    }


def list_url(tenant='acme', wd='wd5', site='Careers'):
    return _api_base(tenant, wd, site) + '/jobs'


def detail_url(path, tenant='acme', wd='wd5', site='Careers'):
    return _api_base(tenant, wd, site) + path


def test_parse_spec_supports_compact_and_full_url():
    assert _parse_spec('acme/wd5/Careers') == ('acme', 'wd5', 'Careers')
    assert _parse_spec('https://acme.wd5.myworkdayjobs.com/Careers') == ('acme', 'wd5', 'Careers')
    assert _parse_spec('https://acme.wd5.myworkdayjobs.com/en-US/Careers?source=linkedin') == ('acme', 'wd5', 'Careers')
    assert _parse_spec('bad spec') is None
    assert _parse_spec('https://example.com/Careers') is None


def test_maps_list_and_detail_fields_across_pages():
    first = wd_posting('JR1', 'Backend Engineer')
    second = wd_posting('JR2', 'Data Engineer')
    third = wd_posting('JR3', 'Platform Engineer')
    session = StubSession(
        {list_url(): [
            FakeResponse(200, {'total': 3, 'jobPostings': [first, second]}),
            FakeResponse(200, {'total': 3, 'jobPostings': [third]}),
        ]},
        {
            detail_url(first['externalPath']): FakeResponse(200, wd_detail('JR1', 'Backend Engineer')),
            detail_url(second['externalPath']): FakeResponse(200, wd_detail('JR2', 'Data Engineer', 'Hybrid')),
            detail_url(third['externalPath']): FakeResponse(200, wd_detail('JR3', 'Platform Engineer', 'Office - Flexible')),
        },
    )
    jobs = WorkdayApiSource(
        companies=['acme/wd5/Careers'], limit=3, search='engineer', request_interval=0, session=session
    ).fetch()

    assert len(jobs) == 3
    first_job = jobs[0]
    assert RAW_KEYS <= set(first_job)
    assert first_job['company_name'] == 'acme'
    assert first_job['job_title'] == 'Backend Engineer'
    assert first_job['job_id'] == 'WORKDAY_acme_JR1'
    assert first_job['job_description'] == 'Build APIs'
    assert first_job['job_type'] == 'Full time'
    assert first_job['location'] == 'Remote - US'
    assert first_job['apply_url'] == first_job['source_url'] == 'https://acme.wd5.myworkdayjobs.com/Careers/job/Remote/JR1'
    assert first_job['publication_date'] == '2026-12-31'
    assert first_job['category'] == 'Engineering'
    assert first_job['workplace_type'] == 'remote'
    assert first_job['remote'] is True
    assert jobs[1]['workplace_type'] == 'hybrid'
    assert jobs[1]['remote'] is False
    assert jobs[2]['workplace_type'] == ''
    assert [call['method'] for call in session.calls] == ['POST', 'GET', 'GET', 'POST', 'GET']
    assert session.calls[0]['json'] == {'appliedFacets': {}, 'limit': 20, 'offset': 0, 'searchText': 'engineer'}
    assert session.calls[3]['json']['offset'] == 2
    assert session.headers['User-Agent'] == WORKDAY_UA


def test_detail_failure_keeps_list_fields_and_public_fallback_url():
    posting = wd_posting('JR2', 'Data Engineer')
    session = StubSession(
        {list_url(): FakeResponse(200, {'total': 1, 'jobPostings': [posting]})},
        {detail_url(posting['externalPath']): FakeResponse(404, text='gone')},
    )
    jobs = WorkdayApiSource(
        companies=['acme/wd5/Careers'], limit=1, request_interval=0, session=session
    ).fetch()
    assert len(jobs) == 1
    job = jobs[0]
    assert job['job_title'] == 'Data Engineer'
    assert job['job_description'] == ''
    assert job['location'] == 'Remote - US'
    assert job['apply_url'] == 'https://acme.wd5.myworkdayjobs.com/Careers/job/Remote/Data-Engineer_JR2'
    assert job['job_id'] == 'WORKDAY_acme_JR2'


def test_no_details_skips_detail_requests():
    posting = wd_posting('JR1', 'Backend Engineer')
    session = StubSession({list_url(): FakeResponse(200, {'total': 1, 'jobPostings': [posting]})})
    jobs = WorkdayApiSource(
        companies=['acme/wd5/Careers'], limit=1, include_details=False,
        request_interval=0, session=session
    ).fetch()
    assert len(jobs) == 1 and jobs[0]['job_description'] == ''
    assert [call['method'] for call in session.calls] == ['POST']


def test_429_retries_and_invalid_company_is_skipped():
    posting = wd_posting('JR1', 'Backend Engineer')
    session = StubSession(
        {list_url(): [
            FakeResponse(429, headers={'Retry-After': '0'}),
            FakeResponse(200, {'total': 1, 'jobPostings': [posting]}),
        ]},
        {detail_url(posting['externalPath']): FakeResponse(200, wd_detail('JR1', 'Backend Engineer'))},
    )
    jobs = WorkdayApiSource(
        companies=['bad spec', 'acme/wd5/Careers'], limit=1, request_interval=0, session=session
    ).fetch()
    assert [job['job_title'] for job in jobs] == ['Backend Engineer']
    assert [call['method'] for call in session.calls] == ['POST', 'POST', 'GET']


def test_default_sources_appends_workday_when_enabled():
    sources = default_sources(workday={'companies': 'acme/wd5/Careers'}, root='/tmp')
    assert [source.name for source in sources] == ['company-crawlers', 'workday']


def test_network_exception_retries_then_returns_empty(monkeypatch):
    session = StubSession({list_url(): requests.ConnectionError('offline')})
    jobs = WorkdayApiSource(
        companies=['acme/wd5/Careers'], limit=1, max_retries=1, request_interval=0, session=session
    ).fetch()
    assert jobs == []
    assert len(session.calls) == 2
