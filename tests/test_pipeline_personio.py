"""pipeline 的 Personio 可选接线与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.personio_source as personio_source
import findjobs.pipeline as pipeline
import findjobs.storage as storage
from findjobs import job_source
from findjobs.job_source import PersonioJobSource


class _FakePersonio:
    seen = None

    def __init__(self, companies=None, limit=300, language='en', **_kwargs):
        _FakePersonio.seen = {
            'companies': companies,
            'limit': limit,
            'language': language,
        }

    def fetch(self):
        return [
            {'company_name': 'Personio', 'job_id': 'PERSONIO_1', 'job_title': 'Engineer'},
            {'company_name': 'Personio', 'job_id': 'PERSONIO_1', 'job_title': 'Engineer'},
            {'company_name': 'Personio', 'job_id': 'PERSONIO_2', 'job_title': 'Researcher'},
        ]


class _FailingPersonio:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('personio down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_personio_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakePersonio.seen = None
    monkeypatch.setattr(personio_source, 'PersonioApiSource', _FakePersonio)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakePersonio.seen is None


def test_personio_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakePersonio.seen = None
    monkeypatch.setattr(personio_source, 'PersonioApiSource', _FakePersonio)

    result = pipeline.step1_crawl_jobs(
        personio={'companies': 'personio,acme', 'language': 'de', 'max_jobs': 25}
    )

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakePersonio.seen == {
        'companies': ['personio', 'acme'],
        'limit': 25,
        'language': 'de',
    }
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Personio', 'PERSONIO_1'), ('Personio', 'PERSONIO_2'),
    }


def test_personio_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(personio_source, 'PersonioApiSource', _FailingPersonio)

    result = pipeline.step1_crawl_jobs(personio={'companies': 'personio'})

    assert result['success'] is True
    assert result['count'] == 1


def test_personio_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    _FakePersonio.seen = None
    monkeypatch.setattr(personio_source, 'PersonioApiSource', _FakePersonio)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'personio', {'Personio|PERSONIO_1'})

    source = PersonioJobSource({'companies': 'personio', 'max_jobs': 10})
    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['PERSONIO_2']
    assert storage.load_seen_keys(db, 'personio') == {
        'Personio|PERSONIO_1', 'Personio|PERSONIO_2',
    }


def test_all_sources_appends_personio_after_hackernews(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        hackernews={'thread': '50716606'},
        personio={'companies': 'personio'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == ['company-crawlers', 'hackernews', 'personio']


def _capture_pipeline_cli(monkeypatch, argv, result=None):
    captured = {}

    def fake_step1(*args, **kwargs):
        captured['args'] = args
        captured['kwargs'] = kwargs
        return result if result is not None else {'success': True, 'count': 0, 'file': ''}

    monkeypatch.setattr(pipeline, 'step1_crawl_jobs', fake_step1)
    monkeypatch.setattr(pipeline, 'show_next_steps', lambda: None)
    monkeypatch.setattr(sys, 'argv', ['findjobs', *argv])
    pipeline.main()
    return captured


def test_pipeline_cli_personio_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['personio'] is None


def test_pipeline_cli_passes_personio_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--personio',
        '--personio-companies', 'personio,acme', '--personio-language', 'de',
        '--personio-max', '25',
    ])
    assert captured['kwargs']['personio'] == {
        'companies': 'personio,acme',
        'language': 'de',
        'max_jobs': 25,
    }


def test_pipeline_cli_passes_personio_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--personio', '--personio-companies', 'personio'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['personio'] == {
        'companies': 'personio',
        'language': 'en',
        'max_jobs': 300,
    }
