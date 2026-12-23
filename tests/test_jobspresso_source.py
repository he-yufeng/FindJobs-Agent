"""Jobspresso 公开远程岗位源适配器测试（fake session，不打外网）。"""

import json
from xml.sax.saxutils import escape

import pytest
import requests

import findjobs.jobspresso_source as jobspresso_source
from findjobs.job_source import JobspressoJobSource, job_key
from findjobs.jobspresso_source import (
    JOBSPRESSO_RSS_URL,
    JOBSPRESSO_UA,
    JobspressoSource,
    _rfc2822_time,
    _split_creator,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(jobspresso_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, content=b''):
        self.status_code = status_code
        self.content = content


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


def _item(
    *,
    title='Director of Product Design',
    creator='Rightway<br>⚲&nbsp;United States',
    guid='https://jobspresso.co/job/director-of-product-design-rightway-2/',
    link=None,
    description='<p>Short summary</p>',
    encoded='<p style="font-size: 1.125em"><strong>About The Role</strong></p><p>Lead the design.</p>',
    pub='Wed, 23 Dec 2026 05:24:04 +0000',
    post_id='170984',
    logo='https://jobspresso.co/wp-content/uploads/rightway-400-150x150.jpg',
):
    if link is None:
        link = guid
    parts = [
        '<item>',
        f'<title>{escape(title)}</title>',
        f'<link>{escape(link)}</link>',
        f'<dc:creator>{escape(creator)}</dc:creator>',
        f'<pubDate>{escape(pub)}</pubDate>',
        f'<guid isPermaLink="false">{escape(guid)}</guid>',
        f'<description>{escape(description)}</description>',
        f'<content:encoded>{escape(encoded)}</content:encoded>',
        f'<media:content url="{escape(logo)}" medium="image" type="image/jpeg"/>',
    ]
    if post_id is not None:
        parts.append(f'<com-wordpress:post-id>{escape(post_id)}</com-wordpress:post-id>')
    parts.append('</item>')
    return ''.join(parts)


def _rss(*items):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' xmlns:content="http://purl.org/rss/1.0/modules/content/"'
        ' xmlns:media="http://search.yahoo.com/mrss/"'
        ' xmlns:com-wordpress="com-wordpress:feed-additions:1">'
        '<channel><title>Jobs</title>'
        + ''.join(items)
        + '</channel></rss>'
    ).encode('utf-8')


def test_fetch_parses_rss_and_normalizes_fields():
    session = _FakeSession([_FakeResp(content=_rss(_item()))])
    jobs = JobspressoSource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == ['JOBSPRESSO_170984']
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Rightway'
    assert job['job_title'] == 'Director of Product Design'
    assert job['location'] == 'United States'
    assert job['job_description'] == 'About The Role Lead the design.'
    assert job['apply_url'] == job['source_url'] == (
        'https://jobspresso.co/job/director-of-product-design-rightway-2/'
    )
    assert job['publication_date'] == '2026-12-23T05:24:04Z'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['company_logo'] == (
        'https://jobspresso.co/wp-content/uploads/rightway-400-150x150.jpg'
    )
    assert job_key(job) == 'Rightway|JOBSPRESSO_170984'
    assert session.headers['User-Agent'] == JOBSPRESSO_UA
    assert session.calls[0][0] == JOBSPRESSO_RSS_URL


def test_fetch_uses_encoded_description_and_falls_back_to_summary():
    session = _FakeSession([_FakeResp(content=_rss(
        _item(
            title='Staff Data Scientist',
            creator='Render<br>⚲&nbsp;United States, Canada',
            encoded='',
            description='<p>Staff summary only.</p>',
            post_id=None,
            guid='https://jobspresso.co/job/staff-data-scientist-render/',
        ),
    ))])
    job = JobspressoSource(limit=10, session=session, request_interval=0).fetch()[0]
    assert job['location'] == 'United States, Canada'
    assert job['job_description'] == 'Staff summary only.'
    assert job['job_id'] == 'JOBSPRESSO_staff-data-scientist-render'


def test_fetch_dedupes_guids_and_respects_limit():
    duplicate = _item()
    items = [
        duplicate,
        _item(title='Staff Engineer', guid='https://jobspresso.co/job/staff-engineer-acme/', post_id='170985'),
        _item(),
        _item(title='Data Engineer', guid='https://jobspresso.co/job/data-engineer-beta/', post_id='170986'),
    ]
    session = _FakeSession([_FakeResp(content=_rss(*items))])
    jobs = JobspressoSource(limit=10, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == [
        'JOBSPRESSO_170984', 'JOBSPRESSO_170985', 'JOBSPRESSO_170986',
    ]

    session = _FakeSession([_FakeResp(content=_rss(*items))])
    limited = JobspressoSource(limit=2, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in limited] == ['JOBSPRESSO_170984', 'JOBSPRESSO_170985']


def test_creator_without_location_marker_keeps_company_only():
    assert _split_creator('Acme Corp') == ('Acme Corp', '')
    assert _split_creator('Acme &amp; Co<br>⚲&nbsp;Europe') == ('Acme & Co', 'Europe')
    assert _split_creator('') == ('', '')


def test_rfc2822_time_handles_jobspresso_dates_and_bad_values():
    assert _rfc2822_time('Wed, 23 Dec 2026 05:24:04 +0000') == '2026-12-23T05:24:04Z'
    assert _rfc2822_time('2026-12-23') == '2026-12-23'
    assert _rfc2822_time(None) == ''


def test_retries_server_error_then_succeeds():
    session = _FakeSession([
        _FakeResp(500),
        _FakeResp(200, _rss(_item())),
    ])
    jobs = JobspressoSource(limit=10, session=session, request_interval=0).fetch()
    assert len(jobs) == 1
    assert len(session.calls) == 2


def test_404_returns_empty_without_retry():
    session = _FakeSession([_FakeResp(404)])
    jobs = JobspressoSource(limit=10, session=session, request_interval=0).fetch()
    assert jobs == []
    assert len(session.calls) == 1


def test_dtd_payload_is_rejected_and_not_parsed():
    payload = (
        '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY xxe "boom">]>'
        '<rss><channel><item><title>&xxe;</title></item></channel></rss>'
    ).encode('utf-8')
    session = _FakeSession([_FakeResp(content=payload)] * 3)
    jobs = JobspressoSource(limit=10, max_retries=3, session=session, request_interval=0).fetch()
    assert jobs == []
    assert len(session.calls) == 3


def test_limit_zero_skips_requests():
    session = _FakeSession([_FakeResp(content=_rss(_item()))])
    source = JobspressoSource(limit=0, session=session, request_interval=0)
    assert source.fetch() == []
    assert session.calls == []


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Rightway', 'job_id': 'JOBSPRESSO_170984', 'job_title': 'Designer'}]

    monkeypatch.setattr('findjobs.jobspresso_source.JobspressoSource', _Stub)
    wrapped = JobspressoJobSource({'max_jobs': 5})
    assert wrapped.fetch()[0]['job_id'] == 'JOBSPRESSO_170984'
    assert seen == {'limit': 5}

    out = tmp_path / 'jobspresso.json'
    monkeypatch.setattr(jobspresso_source, 'ROOT_DIR', tmp_path)
    jobspresso_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'JOBSPRESSO_170984'
