"""We Work Remotely 公开远程岗位源适配器测试（fake session，不打外网）。"""

import json
from xml.sax.saxutils import escape

import pytest
import requests

import findjobs.weworkremotely_source as wwr_source
from findjobs.job_source import WeWorkRemotelyJobSource, job_key
from findjobs.weworkremotely_source import (
    WWR_RSS_URL,
    WWR_UA,
    WeWorkRemotelySource,
    _rfc2822_time,
)

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(wwr_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, content=b'', payload=None):
        self.status_code = status_code
        self.content = content
        self._payload = payload

    def json(self):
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


def _item(
    *,
    title='Acme Corp: Senior Python Engineer',
    guid='https://weworkremotely.com/remote-jobs/acme-corp-senior-python-engineer',
    link=None,
    description='<p>Build <strong>APIs</strong> &amp; ship them.</p>',
    region='Anywhere in the World',
    state='',
    country='',
    skills='Python, FastAPI, and PostgreSQL',
    category='Back-End Programming',
    kind='Full-Time',
    pub='Sat, 19 Dec 2026 01:17:40 +0000',
    expires='Mon, 18 Jan 2027 01:17:40 +0000',
    logo='https://example.com/logo.gif',
):
    if link is None:
        link = guid + '?utm_source=rss&utm_medium=feed'
    return (
        '<item>'
        f'<media:content url="{escape(logo)}" type="image/png"/>'
        f'<title>{escape(title)}</title>'
        f'<region>{escape(region)}</region>'
        f'<country>{escape(country)}</country>'
        f'<state>{escape(state)}</state>'
        f'<skills>{escape(skills)}</skills>'
        f'<category>{escape(category)}</category>'
        f'<type>{escape(kind)}</type>'
        f'<description>{escape(description)}</description>'
        f'<pubDate>{escape(pub)}</pubDate>'
        f'<expires_at>{escape(expires)}</expires_at>'
        f'<guid>{escape(guid)}</guid>'
        f'<link>{escape(link)}</link>'
        '</item>'
    )


def _rss(*items):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">'
        '<channel><title>We Work Remotely</title>'
        + ''.join(items)
        + '</channel></rss>'
    ).encode('utf-8')


def test_fetch_parses_rss_and_normalizes_fields():
    session = _FakeSession([_FakeResp(content=_rss(_item()))])
    jobs = WeWorkRemotelySource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == [
        'WWR_acme-corp-senior-python-engineer',
    ]
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Acme Corp'
    assert job['job_title'] == 'Senior Python Engineer'
    assert job['category'] == 'Back-End Programming'
    assert job['location'] == 'Anywhere in the World'
    assert job['job_type'] == 'Full-Time'
    assert job['job_description'] == 'Build APIs & ship them.'
    assert job['job_requirements'] == ''
    assert job['apply_url'] == job['source_url'] == (
        'https://weworkremotely.com/remote-jobs/acme-corp-senior-python-engineer'
    )
    assert job['publication_date'] == '2026-12-19T01:17:40Z'
    assert job['expiry_date'] == '2027-01-18T01:17:40Z'
    assert job['remote'] is True and job['workplace_type'] == 'remote'
    assert job['skills'] == ['Python', 'FastAPI', 'PostgreSQL']
    assert job['tags'] == [
        'Python', 'FastAPI', 'PostgreSQL', 'Back-End Programming',
    ]
    assert job['company_logo'] == 'https://example.com/logo.gif'
    assert job_key(job) == 'Acme Corp|WWR_acme-corp-senior-python-engineer'
    assert session.headers['User-Agent'] == WWR_UA
    assert session.calls[0][0] == WWR_RSS_URL


def test_fetch_dedupes_guids_and_respects_limit():
    duplicate = _item()
    items = [
        duplicate,
        _item(title='Beta LLC: Platform Engineer', guid='https://weworkremotely.com/remote-jobs/beta-platform'),
        _item(),
        _item(title='Gamma: Data Engineer', guid='https://weworkremotely.com/remote-jobs/gamma-data', skills=''),
    ]
    session = _FakeSession([_FakeResp(content=_rss(*items))])
    jobs = WeWorkRemotelySource(limit=10, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in jobs] == [
        'WWR_acme-corp-senior-python-engineer',
        'WWR_beta-platform',
        'WWR_gamma-data',
    ]
    assert jobs[2]['skills'] == [] and jobs[2]['tags'] == ['Back-End Programming']

    session = _FakeSession([_FakeResp(content=_rss(*items))])
    limited = WeWorkRemotelySource(limit=2, session=session, request_interval=0).fetch()
    assert [job['job_id'] for job in limited] == [
        'WWR_acme-corp-senior-python-engineer',
        'WWR_beta-platform',
    ]

    session = _FakeSession([])
    assert WeWorkRemotelySource(limit=0, session=session).fetch() == []
    assert session.calls == []


def test_fetch_handles_missing_colon_and_missing_optional_fields():
    raw = (
        '<item>'
        '<title>Just a title</title>'
        '<description>&lt;p&gt;Plain&lt;/p&gt;</description>'
        '<pubDate>bad date</pubDate>'
        '</item>'
    )
    session = _FakeSession([_FakeResp(content=_rss(raw, _item(title=': Empty company')))])
    jobs = WeWorkRemotelySource(limit=10, session=session, request_interval=0).fetch()

    assert [job['job_title'] for job in jobs] == ['Just a title', 'Empty company']
    assert jobs[0]['company_name'] == ''
    assert jobs[0]['job_id'] == ''
    assert jobs[0]['job_description'] == 'Plain'
    assert jobs[0]['location'] == '' and jobs[0]['job_type'] == ''
    assert jobs[0]['tags'] == [] and jobs[0]['skills'] == []
    assert jobs[0]['publication_date'] == 'bad date' and jobs[0]['expiry_date'] == ''
    assert jobs[0]['apply_url'] == '' and jobs[0]['source_url'] == WWR_RSS_URL
    assert jobs[0]['company_logo'] == ''


def test_retries_server_transport_and_malformed_xml_then_succeeds():
    session = _FakeSession([
        _FakeResp(status_code=503),
        requests.ConnectionError('down'),
        _FakeResp(content=b'not xml'),
        _FakeResp(content=_rss(_item())),
    ])
    jobs = WeWorkRemotelySource(
        limit=1, max_retries=4, session=session, request_interval=0
    ).fetch()

    assert [job['job_id'] for job in jobs] == [
        'WWR_acme-corp-senior-python-engineer',
    ]
    assert len(session.calls) == 4


def test_non_retryable_status_and_bad_payloads_return_empty():
    for response in (
        _FakeResp(status_code=404),
        _FakeResp(status_code=403),
        _FakeResp(content=b'not xml'),
        _FakeResp(content=b'<rss><channel></channel></rss>'),
        _FakeResp(content=b'<!DOCTYPE rss [<!ENTITY x "y">]><rss/>'),
        _FakeResp(content=b''),
    ):
        session = _FakeSession([response])
        assert WeWorkRemotelySource(
            limit=10, max_retries=1, session=session, request_interval=0
        ).fetch() == []
        assert len(session.calls) == 1


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, limit=300, **_kwargs):
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'WWR_1'}]

    monkeypatch.setattr(wwr_source, 'WeWorkRemotelySource', _Stub)
    wrapped = WeWorkRemotelyJobSource({'max_jobs': 5})
    assert wrapped.name == 'weworkremotely'
    assert wrapped.fetch()[0]['job_id'] == 'WWR_1'
    assert seen == {'limit': 5}

    out = tmp_path / 'weworkremotely.json'
    monkeypatch.setattr(wwr_source, 'ROOT_DIR', tmp_path)
    wwr_source.main(['-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'WWR_1'


def test_rfc2822_time_helper():
    assert _rfc2822_time('Sat, 19 Dec 2026 01:17:40 +0000') == '2026-12-19T01:17:40Z'
    assert _rfc2822_time('Sat, 19 Dec 2026 09:17:40 +0800') == '2026-12-19T01:17:40Z'
    assert _rfc2822_time('bad') == 'bad'
    assert _rfc2822_time('') == '' and _rfc2822_time(None) == ''
