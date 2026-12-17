"""SmartRecruiters 招聘板源适配器测试（fake session，不打外网）。"""

import json

import pytest

import findjobs.smartrecruiters_source as smartrecruiters_source
from findjobs.job_source import SmartRecruitersJobSource, job_key
from findjobs.smartrecruiters_source import DEFAULT_COMPANIES, SmartRecruitersApiSource

RAW_KEYS = {
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url', 'source_url',
}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(smartrecruiters_source.time, 'sleep', lambda *_: None)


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
        params = params or {}
        self.calls.append({'url': url, 'params': params, 'timeout': timeout})
        key = (url, params.get('offset')) if params else url
        item = self.routes.get(key, self.routes.get(url, _FakeResp(500)))
        if isinstance(item, list):
            assert item, f'no fake responses left for {key}'
            item = item.pop(0)
        return item


def _list_url(company='acme'):
    return f'https://api.smartrecruiters.com/v1/companies/{company}/postings'


def _summary(job_id='1', title='Research Engineer'):
    return {
        'id': job_id,
        'uuid': f'uuid-{job_id}',
        'name': title,
        'ref': f'{_list_url()}/{job_id}',
        'releasedDate': '2026-12-01T12:00:00.000Z',
        'postingUrl': f'https://jobs.example/{job_id}',
        'company': {'name': 'Acme', 'identifier': 'acme'},
        'function': {'label': 'Research'},
        'location': {'fullLocation': 'Singapore, Remote, Singapore', 'remote': True},
        'typeOfEmployment': {'label': 'Full-time'},
    }


def _detail(job_id='1', title='Research Engineer'):
    return _summary(job_id, title) | {
        'applyUrl': f'https://jobs.example/{job_id}/apply',
        'postingUrl': f'https://jobs.example/{job_id}',
        'jobAd': {
            'sections': {
                'jobDescription': {'title': 'Job Description', 'text': '<p>Build <strong>agents</strong>.</p>'},
                'qualifications': {'title': 'Qualifications', 'text': '<ul><li>Python &amp; SQL</li></ul>'},
            },
        },
    }


def test_paginates_and_hydrates_details_into_canonical_schema():
    url = _list_url()
    session = _FakeSession({
        (url, 0): _FakeResp(200, {'offset': 0, 'limit': 1, 'totalFound': 2, 'content': [_summary('1')]}),
        (url, 1): _FakeResp(200, {'offset': 1, 'limit': 1, 'totalFound': 2, 'content': [_summary('2', 'Data Engineer')]}),
        f'{url}/1': _FakeResp(200, _detail('1')),
        f'{url}/2': _FakeResp(200, _detail('2', 'Data Engineer')),
    })
    source = SmartRecruitersApiSource(
        companies=['acme'], limit=2, page_size=1, session=session, request_interval=0,
    )
    jobs = source.fetch()

    assert len(jobs) == 2
    first = jobs[0]
    assert RAW_KEYS <= set(first)
    assert first['company_name'] == 'Acme'
    assert first['job_title'] == 'Research Engineer'
    assert first['job_id'] == 'SR_1'
    assert first['category'] == 'Research'
    assert first['location'] == 'Singapore, Remote, Singapore'
    assert first['job_type'] == 'Full-time'
    assert first['job_description'] == 'Build agents.'
    assert first['job_requirements'] == 'Python & SQL'
    assert first['apply_url'] == 'https://jobs.example/1/apply'
    assert first['source_url'] == f'{url}/1'
    assert first['publication_date'] == '2026-12-01T12:00:00.000Z'
    assert first['workplace_type'] == 'remote'
    assert job_key(first) == 'Acme|SR_1'
    list_calls = [call for call in session.calls if call['params']]
    assert [call['params']['offset'] for call in list_calls] == [0, 1]
    assert session.headers['User-Agent'] == smartrecruiters_source.SMARTRECRUITERS_UA


def test_short_page_stops_without_an_extra_list_request():
    url = _list_url()
    session = _FakeSession({
        (url, 0): _FakeResp(200, {'offset': 0, 'limit': 2, 'totalFound': 1, 'content': [_summary()]}),
        f'{url}/1': _FakeResp(200, _detail()),
    })
    source = SmartRecruitersApiSource(
        companies=['acme'], limit=10, page_size=2, session=session, request_interval=0,
    )
    assert len(source.fetch()) == 1
    assert len(session.calls) == 2


def test_repeated_page_ids_stop_instead_of_looping_forever():
    url = _list_url()
    session = _FakeSession({
        (url, 0): _FakeResp(200, {'offset': 0, 'limit': 1, 'totalFound': 5, 'content': [_summary()]}),
        (url, 1): _FakeResp(200, {'offset': 1, 'limit': 1, 'totalFound': 5, 'content': [_summary()]}),
        f'{url}/1': _FakeResp(200, _detail()),
    })
    source = SmartRecruitersApiSource(
        companies=['acme'], limit=4, page_size=1, session=session, request_interval=0,
    )
    assert len(source.fetch()) == 1
    assert len(session.calls) == 3


def test_detail_failure_keeps_summary_job_without_inventing_description():
    url = _list_url()
    session = _FakeSession({
        (url, 0): _FakeResp(200, {'offset': 0, 'limit': 1, 'totalFound': 1, 'content': [_summary()]}),
        f'{url}/1': _FakeResp(503),
    })
    source = SmartRecruitersApiSource(
        companies=['acme'], limit=1, max_retries=2, session=session, request_interval=0,
    )
    job = source.fetch()[0]
    assert job['job_id'] == 'SR_1'
    assert job['job_description'] == ''
    assert job['job_requirements'] == ''
    assert job['apply_url'] == 'https://jobs.example/1'
    assert len(session.calls) == 3


def test_404_skips_company_and_preserves_next_board():
    good = _list_url()
    session = _FakeSession({
        (_list_url('missing'), 0): _FakeResp(404),
        (good, 0): _FakeResp(200, {'offset': 0, 'limit': 1, 'totalFound': 1, 'content': [_summary()]}),
        f'{good}/1': _FakeResp(200, _detail()),
    })
    source = SmartRecruitersApiSource(
        companies=['missing', 'acme'], limit=1, session=session, request_interval=0,
    )
    assert [job['company_name'] for job in source.fetch()] == ['Acme']


def test_limit_zero_and_malformed_payload_do_not_hydrate():
    url = _list_url()
    session = _FakeSession({(url, 0): _FakeResp(200, ['not-a-dict'])})
    source = SmartRecruitersApiSource(companies=['acme'], session=session, request_interval=0)
    assert source.fetch() == []
    source.limit = 0
    assert source.fetch() == []
    assert len(session.calls) == 1


def test_wrapper_and_main_write_json(tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, companies=None, limit=300, **_kwargs):
            seen['companies'] = companies
            seen['limit'] = limit

        def fetch(self):
            return [{'company_name': 'Acme', 'job_id': 'SR_1'}]

    monkeypatch.setattr(smartrecruiters_source, 'SmartRecruitersApiSource', _Stub)
    wrapped = SmartRecruitersJobSource({'companies': 'acme, other', 'max_jobs': 5})
    assert wrapped.fetch()[0]['job_id'] == 'SR_1'
    assert seen == {'companies': ['acme', 'other'], 'limit': 5}

    out = tmp_path / 'smartrecruiters.json'
    monkeypatch.setattr(smartrecruiters_source, 'ROOT_DIR', tmp_path)
    smartrecruiters_source.main(['-c', 'acme', '-m', '1', '-f', out.name])
    assert json.loads(out.read_text(encoding='utf-8'))[0]['job_id'] == 'SR_1'


def test_default_companies_are_read_only_verified_slugs():
    assert DEFAULT_COMPANIES == ('smartrecruiters',)
