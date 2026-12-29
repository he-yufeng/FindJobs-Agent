"""Personio 公开招聘 XML 源适配器测试（fake session，不打外网）。"""

import json

import pytest
import requests

import findjobs.personio_source as personio_source
from findjobs.job_source import PersonioJobSource, job_key
from findjobs.personio_source import DEFAULT_COMPANIES, PersonioApiSource, _iso_time

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}

FEED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs>
  <position>
    <id>2919702</id>
    <subcompany>Personio SE &amp; Co. KG</subcompany>
    <office>Munich</office>
    <additionalOffices><office>Berlin</office></additionalOffices>
    <department>Go to Market</department>
    <name>(Junior) Account Manager - Small Business DACH (d/f/m)</name>
    <jobDescriptions>
      <jobDescription>
        <name>The Role</name>
        <value><![CDATA[<p>Own the book of business.</p>]]></value>
      </jobDescription>
    </jobDescriptions>
    <jobDescriptionCombined><![CDATA[<h1>The Role: How you&#039;ll make an impact</h1><p>Own the book of business.</p>]]></jobDescriptionCombined>
    <employmentType>permanent</employmentType>
    <seniority>entry-level</seniority>
    <schedule>full-time</schedule>
    <occupation>general_and_other_sales_and_business_development</occupation>
    <occupationCategory>sales_and_business_development</occupationCategory>
    <createdAt>2026-12-03T10:48:46+00:00</createdAt>
    <applyUrl>https://personio.jobs.personio.de/job/2919702</applyUrl>
    <yearsOfExperience>1-2</yearsOfExperience>
    <keywords>support,B2B,SaaS,Troubleshooting</keywords>
  </position>
  <position>
    <id>2919688</id>
    <subcompany>Personio SE &amp; Co. KG</subcompany>
    <office>Madrid</office>
    <department>Engineering</department>
    <name>Backend Engineer</name>
    <jobDescriptionCombined><![CDATA[<p>Build reliable services.</p>]]></jobDescriptionCombined>
    <employmentType>permanent</employmentType>
    <seniority>experienced</seniority>
    <schedule>full-or-part-time</schedule>
    <createdAt>2026-12-03T10:48:29+00:00</createdAt>
    <applyUrl>https://personio.jobs.personio.de/job/2919688</applyUrl>
  </position>
</workzag-jobs>
"""


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(personio_source.time, 'sleep', lambda *_: None)


class _FakeResp:
    def __init__(self, status_code=200, text='', json_error=False):
        self.status_code = status_code
        self.content = text.encode('utf-8')
        # requests defaults text/xml without a charset to ISO-8859-1; the
        # adapter must parse bytes so live UTF-8 feedback is not mojibake.
        self.text = self.content.decode('latin-1')
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError('not json')
        return json.loads(self.content.decode('utf-8'))


class _FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []

    def get(self, url, params=None, timeout=None, **_kwargs):
        self.calls.append({'url': url, 'params': params, 'timeout': timeout})
        item = self.routes.get(url, _FakeResp(500))
        if isinstance(item, list):
            assert item, f'no fake responses left for {url}'
            item = item.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _url(company: str) -> str:
    return f'https://{company}.jobs.personio.de/xml'


def test_fetch_normalizes_personio_xml_fields():
    session = _FakeSession({_url('personio'): _FakeResp(200, FEED_XML)})
    jobs = PersonioApiSource(companies=['personio'], language='en', session=session,
                             request_interval=0).fetch()

    assert len(jobs) == 2
    job = jobs[0]
    assert RAW_KEYS <= set(job)
    assert job['company_name'] == 'Personio SE & Co. KG'
    assert job['job_title'] == '(Junior) Account Manager - Small Business DACH (d/f/m)'
    assert job['job_id'] == 'PERSONIO_2919702'
    assert job['category'] == 'Go to Market'
    assert job['location'] == 'Munich, Berlin'
    assert job['job_type'] == 'full-time'
    assert job['employment_type'] == 'permanent'
    assert 'How you\'ll make an impact' in job['job_description']
    assert '<h1>' not in job['job_description']
    assert job['job_requirements'] == ''
    assert job['apply_url'] == job['source_url'] == 'https://personio.jobs.personio.de/job/2919702'
    assert job['publication_date'] == '2026-12-03T10:48:46Z'
    assert job['seniority'] == 'entry-level'
    assert job['tags'] == ['support', 'B2B', 'SaaS', 'Troubleshooting']
    assert job['years_of_experience'] == '1-2'
    assert job['company_slug'] == 'personio'
    assert job['workplace_type'] == ''
    assert session.headers['User-Agent'] == personio_source.PERSONIO_UA
    assert session.calls == [{
        'url': _url('personio'),
        'params': {'language': 'en'},
        'timeout': 60,
    }]
    assert job_key(job) == 'Personio SE & Co. KG|PERSONIO_2919702'


def test_utf8_bytes_are_not_mojibaked_by_requests_latin1_text():
    feed = """<?xml version="1.0" encoding="UTF-8"?>
    <workzag-jobs><position>
      <id>42</id><subcompany>Example GmbH</subcompany>
      <name>Senior Engineer – Backend (m/w/d)</name>
      <jobDescriptionCombined><![CDATA[<p>You’ll build APIs in München.</p>]]></jobDescriptionCombined>
    </position></workzag-jobs>"""
    session = _FakeSession({_url('personio'): _FakeResp(200, feed)})
    job = PersonioApiSource(companies=['personio'], session=session, request_interval=0).fetch()[0]
    assert job['job_title'] == 'Senior Engineer – Backend (m/w/d)'
    assert job['job_description'] == 'You’ll build APIs in München.'


def test_missing_subcompany_uses_board_majority_name():
    feed = """<?xml version="1.0"?>
    <workzag-jobs>
      <position><id>1</id><subcompany>Example SE</subcompany><name>One</name></position>
      <position><id>2</id><subcompany>Example SE</subcompany><name>Two</name></position>
      <position><id>3</id><name>Three</name></position>
    </workzag-jobs>"""
    session = _FakeSession({_url('personio'): _FakeResp(200, feed)})
    jobs = PersonioApiSource(companies=['personio'], session=session, request_interval=0).fetch()
    assert [job['company_name'] for job in jobs] == ['Example SE', 'Example SE', 'Example SE']


def test_legacy_description_fallback_and_missing_optional_fields():
    legacy = """<?xml version="1.0"?>
    <workzag-jobs><position>
      <id>7</id><office>Cologne</office><department></department>
      <name>Data Analyst</name>
      <jobDescriptions><jobDescription>
        <name>Role</name><value><![CDATA[<ul><li>Build dashboards.</li></ul>]]></value>
      </jobDescription></jobDescriptions>
    </position></workzag-jobs>"""
    session = _FakeSession({_url('acme'): _FakeResp(200, legacy)})
    job = PersonioApiSource(companies=['acme'], session=session, request_interval=0).fetch()[0]

    assert job['company_name'] == 'acme'
    assert job['job_description'] == 'Role Build dashboards.'
    assert job['location'] == 'Cologne'
    assert job['job_id'] == 'PERSONIO_7'
    assert job['apply_url'] == ''


def test_fetch_skips_untitled_rows_and_duplicate_ids_and_respects_limit():
    repeated = FEED_XML.replace('</workzag-jobs>', """
      <position><id>2919702</id><name>Duplicate</name></position>
      <position><id>999</id><name></name></position>
      <position><id>1000</id><name>Third role</name></position>
    </workzag-jobs>""")
    session = _FakeSession({_url('personio'): _FakeResp(200, repeated)})
    jobs = PersonioApiSource(companies=['personio'], limit=4, session=session,
                             request_interval=0).fetch()

    assert [job['job_id'] for job in jobs] == [
        'PERSONIO_2919702', 'PERSONIO_2919688', 'PERSONIO_1000',
    ]


def test_retries_server_error_and_bad_xml_then_succeeds():
    session = _FakeSession({_url('personio'): [
        _FakeResp(500),
        _FakeResp(200, '<not-xml'),
        _FakeResp(200, FEED_XML),
    ]})
    jobs = PersonioApiSource(companies=['personio'], session=session,
                             request_interval=0).fetch()
    assert len(jobs) == 2
    assert len(session.calls) == 3


def test_retries_request_exception_and_429_then_succeeds():
    session = _FakeSession({_url('personio'): [
        requests.ConnectionError('boom'),
        _FakeResp(429),
        _FakeResp(200, FEED_XML),
    ]})
    jobs = PersonioApiSource(companies=['personio'], session=session,
                             request_interval=0).fetch()
    assert len(jobs) == 2
    assert len(session.calls) == 3


def test_rejects_dtd_or_entity_declarations_without_parsing():
    hostile = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><workzag-jobs/>'
    session = _FakeSession({_url('personio'): _FakeResp(200, hostile)})
    assert PersonioApiSource(companies=['personio'], session=session,
                             request_interval=0).fetch() == []
    assert len(session.calls) == 1


def test_404_skips_board_and_preserves_other_companies():
    session = _FakeSession({
        _url('missing'): _FakeResp(404),
        _url('personio'): _FakeResp(200, FEED_XML),
    })
    jobs = PersonioApiSource(companies=['missing', 'personio'], session=session,
                             request_interval=0).fetch()
    assert len(jobs) == 2 and jobs[0]['company_slug'] == 'personio'


def test_limit_zero_skips_requests():
    session = _FakeSession({_url('personio'): _FakeResp(200, FEED_XML)})
    source = PersonioApiSource(companies=['personio'], limit=0, session=session)
    assert source.fetch() == []
    assert session.calls == []


def test_iso_time_normalizes_offsets_and_preserves_unknown_text():
    assert _iso_time('2026-12-03T10:48:46+00:00') == '2026-12-03T10:48:46Z'
    assert _iso_time('2026-12-03') == '2026-12-03'
    assert _iso_time('') == ''
    assert _iso_time(None) == ''


def test_wrapper_parses_companies_language_and_main_writes_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, companies=None, limit=300, language='en'):
            seen['companies'] = companies
            seen['limit'] = limit
            seen['language'] = language

        def fetch(self):
            return [{'company_name': 'Personio', 'job_id': 'PERSONIO_1', 'job_title': 'Role'}]

    monkeypatch.setattr('findjobs.personio_source.PersonioApiSource', _Stub)
    wrapped = PersonioJobSource({'companies': 'personio,acme', 'language': 'de', 'max_jobs': 5})
    assert wrapped.fetch()[0]['job_id'] == 'PERSONIO_1'
    assert seen == {'companies': ['personio', 'acme'], 'limit': 5, 'language': 'de'}
    PersonioJobSource({'max_jobs': 0}).fetch()
    assert seen['limit'] == 0

    out = tmp_path / 'personio.json'
    monkeypatch.setattr(personio_source, 'ROOT_DIR', tmp_path)
    personio_source.main(['-c', 'personio', '-l', 'en', '-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'PERSONIO_1'


def test_default_companies_are_read_only_verified_slugs():
    assert DEFAULT_COMPANIES == ('personio',)
