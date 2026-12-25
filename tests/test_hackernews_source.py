"""Hacker News Who is hiring? 公开岗位源适配器测试（fake session，不打外网）。"""

import pytest
import requests

import findjobs.hackernews_source as hackernews_source
from findjobs.hackernews_source import (
    HN_COMMENT_URL_TEMPLATE,
    HN_ITEM_URL_TEMPLATE,
    HN_SEARCH_URL,
    HN_UA,
    HackerNewsSource,
    _plain_text,
)
from findjobs.job_source import HackerNewsJobSource, job_key

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}

THREAD_ID = '50716606'


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(hackernews_source.time, 'sleep', lambda *_: None)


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


def _comment(cid, text, created='2026-12-01T16:02:00.000Z', **extra):
    payload = {'id': cid, 'created_at': created, 'text': text}
    payload.update(extra)
    return payload


def _thread(*children):
    return {'id': int(THREAD_ID), 'title': 'Ask HN: Who is hiring? (December 2026)', 'children': list(children)}


def test_fetch_finds_latest_hiring_thread_and_normalizes_comment():
    session = _FakeSession([
        _FakeResp(payload={'hits': [
            {'objectID': '999', 'title': 'Ask HN: Who wants to be hired? (December 2026)'},
            {'objectID': THREAD_ID, 'title': 'Ask HN: Who is hiring? (December 2026)'},
        ]}),
        _FakeResp(payload=_thread(
            _comment(
                '101',
                'Tasig | Founding engineer | REMOTE (US) | Full-time<p>Build <b>agents</b> for '
                '&lt;small&gt; business. <a href="https:&#x2F;&#x2F;tasig.ai&#x2F;jobs" rel="nofollow">apply</a>',
            ),
        )),
    ])

    jobs = HackerNewsSource(limit=10, session=session, request_interval=0).fetch()

    assert len(jobs) == 1
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Tasig'
    assert job['job_title'] == 'Founding engineer'
    assert job['job_id'] == 'HN_101'
    assert job['location'] == 'REMOTE (US)'
    assert job['job_type'] == 'Full-time'
    assert job['workplace_type'] == 'remote' and job['remote'] is True
    assert job['job_description'] == (
        'Tasig | Founding engineer | REMOTE (US) | Full-time\n'
        'Build agents for <small> business. apply'
    )
    assert job['apply_url'] == 'https://tasig.ai/jobs'
    assert job['source_url'] == HN_COMMENT_URL_TEMPLATE.format(comment_id='101')
    assert job['publication_date'] == '2026-12-01T16:02:00Z'
    assert job['thread_id'] == THREAD_ID and job['comment_id'] == '101'
    assert job_key(job) == 'Tasig|HN_101'
    assert session.headers['User-Agent'] == HN_UA
    search_url, search_kwargs = session.calls[0]
    assert search_url == HN_SEARCH_URL
    assert search_kwargs['params'] == {'tags': 'story,author_whoishiring', 'hitsPerPage': 20}
    assert session.calls[1][0] == HN_ITEM_URL_TEMPLATE.format(thread_id=THREAD_ID)


def test_comment_without_pipes_skips_mailto_and_uses_first_http_link():
    session = _FakeSession([_FakeResp(payload=_thread(_comment(
        '103',
        'We are hiring a platform engineer.<p>Remote-friendly team. '
        '<a href="mailto:jobs@example.com">email</a><p>More at '
        '<a href="https:&#x2F;&#x2F;example.com&#x2F;careers">careers</a>',
        created='2026-12-01T17:00:00+00:00',
    )))])

    jobs = HackerNewsSource(limit=10, thread_id=THREAD_ID, session=session, request_interval=0).fetch()

    assert len(session.calls) == 1
    assert session.calls[0][0] == HN_ITEM_URL_TEMPLATE.format(thread_id=THREAD_ID)
    job = jobs[0]
    assert job['company_name'] == ''
    assert job['job_title'] == 'We are hiring a platform engineer.'
    assert job['location'] == ''
    assert job['job_type'] == ''
    assert job['workplace_type'] == '' and job['remote'] is False
    assert job['apply_url'] == 'https://example.com/careers'
    assert job['source_url'] == HN_COMMENT_URL_TEMPLATE.format(comment_id='103')
    assert job['publication_date'] == '2026-12-01T17:00:00Z'


def test_fetch_uses_object_id_skips_empty_duplicates_and_respects_limit():
    session = _FakeSession([_FakeResp(payload=_thread(
        {'objectID': '201', 'created_at': '2026-12-01T16:00:00Z', 'text': ''},
        _comment('202', 'Acme | Engineer | ONSITE | Paris'),
        _comment('202', 'Acme | Duplicate | REMOTE'),
        {'objectID': '203', 'created_at': '2026-12-01T16:03:00Z', 'text': 'Beta | Designer | HYBRID'},
        _comment('204', 'Gamma | Intern | Contract'),
    ))])

    jobs = HackerNewsSource(limit=2, thread_id=THREAD_ID, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['HN_202', 'HN_203']
    assert jobs[0]['workplace_type'] == 'on_site' and jobs[0]['job_type'] == ''
    assert jobs[1]['company_name'] == 'Beta' and jobs[1]['workplace_type'] == 'hybrid'
    assert jobs[1]['remote'] is False


def test_retries_transient_errors_and_skips_non_200_or_non_dict_payloads():
    session = _FakeSession([
        _FakeResp(500),
        _FakeResp(payload=ValueError('bad json')),
        _FakeResp(payload=_thread(_comment('301', 'Acme | Engineer | REMOTE'))),
    ])
    jobs = HackerNewsSource(limit=10, thread_id=THREAD_ID, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == ['HN_301']
    assert len(session.calls) == 3

    session = _FakeSession([_FakeResp(404)])
    assert HackerNewsSource(limit=10, thread_id=THREAD_ID, session=session, request_interval=0).fetch() == []

    session = _FakeSession([_FakeResp(payload=[])])
    assert HackerNewsSource(limit=10, session=session, request_interval=0).fetch() == []
    assert len(session.calls) == 1

    session = _FakeSession([_FakeResp(payload={'children': 'nope'})])
    assert HackerNewsSource(limit=10, thread_id=THREAD_ID, session=session, request_interval=0).fetch() == []
    assert len(session.calls) == 1


def test_transport_exception_and_limit_guard():
    session = _FakeSession([
        requests.ConnectionError('offline'),
        _FakeResp(payload=_thread(_comment('401', 'Acme | Engineer | REMOTE'))),
    ])
    jobs = HackerNewsSource(limit=10, thread_id=THREAD_ID, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == ['HN_401']

    session = _FakeSession([])
    assert HackerNewsSource(limit=0, thread_id=THREAD_ID, session=session).fetch() == []
    assert session.calls == []


def test_plain_text_keeps_literal_angle_brackets_after_unescape():
    assert _plain_text('Use &lt;tag&gt; &amp; keep <b>bold</b><p>Next') == (
        'Use <tag> & keep bold\nNext'
    )


def test_header_falls_back_when_second_field_is_not_a_role():
    session = _FakeSession([_FakeResp(payload=_thread(
        {'objectID': '501', 'created_at': '2026-12-01T16:00:00Z',
         'text': 'Shepherd (Series B) | ONSITE | San Francisco, CA<p>Build insurance.'},
        {'objectID': '502', 'created_at': '2026-12-01T16:01:00Z',
         'text': 'Qualcomm | Canada | Full Time | Engineer | Remote(Canada) | QEMU<p>Work on chips.'},
    ))])

    jobs = HackerNewsSource(limit=10, thread_id=THREAD_ID, session=session, request_interval=0).fetch()

    assert jobs[0]['company_name'] == 'Shepherd (Series B)'
    assert jobs[0]['job_title'] == 'Shepherd (Series B) | ONSITE | San Francisco, CA'
    assert jobs[0]['location'] == 'San Francisco, CA'
    assert jobs[1]['company_name'] == 'Qualcomm'
    assert jobs[1]['job_title'] == 'Qualcomm | Canada | Full Time | Engineer | Remote(Canada) | QEMU'
    assert jobs[1]['location'] == 'Canada'
    assert jobs[1]['job_type'] == 'Full Time'


def test_wrapper_options_flow_into_source(monkeypatch):
    captured = {}

    class _FakeSource:
        def __init__(self, limit=100, thread_id=None, **_kwargs):
            captured.update({'limit': limit, 'thread_id': thread_id})

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'HN_1'}]

    monkeypatch.setattr(hackernews_source, 'HackerNewsSource', _FakeSource)
    jobs = HackerNewsJobSource({'max_jobs': 25, 'thread': '123'}).fetch()
    assert [job['job_id'] for job in jobs] == ['HN_1']
    assert captured == {'limit': 25, 'thread_id': '123'}
