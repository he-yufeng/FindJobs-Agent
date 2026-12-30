"""pipeline 的 Breezy HR 可选接线与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.breezy_source as breezy_source
import findjobs.pipeline as pipeline
import findjobs.storage as storage
from findjobs import job_source
from findjobs.job_source import BreezyJobSource


class _FakeBreezy:
    seen = None

    def __init__(self, companies=None, limit=300, **_kwargs):
        _FakeBreezy.seen = {
            'companies': companies,
            'limit': limit,
        }

    def fetch(self):
        return [
            {'company_name': 'Lufco', 'job_id': 'BREEZY_1', 'job_title': 'Engineer'},
            {'company_name': 'Lufco', 'job_id': 'BREEZY_1', 'job_title': 'Engineer'},
            {'company_name': 'Lufco', 'job_id': 'BREEZY_2', 'job_title': 'Researcher'},
        ]


class _FailingBreezy:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('breezy down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_breezy_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeBreezy.seen = None
    monkeypatch.setattr(breezy_source, 'BreezyApiSource', _FakeBreezy)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeBreezy.seen is None


def test_breezy_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeBreezy.seen = None
    monkeypatch.setattr(breezy_source, 'BreezyApiSource', _FakeBreezy)

    result = pipeline.step1_crawl_jobs(
        breezy={'companies': 'lufco,acme', 'max_jobs': 25}
    )

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeBreezy.seen == {
        'companies': ['lufco', 'acme'],
        'limit': 25,
    }
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Lufco', 'BREEZY_1'), ('Lufco', 'BREEZY_2'),
    }


def test_breezy_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(breezy_source, 'BreezyApiSource', _FailingBreezy)

    result = pipeline.step1_crawl_jobs(breezy={'companies': 'lufco'})

    assert result['success'] is True
    assert result['count'] == 1


def test_breezy_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    _FakeBreezy.seen = None
    monkeypatch.setattr(breezy_source, 'BreezyApiSource', _FakeBreezy)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'breezy', {'Lufco|BREEZY_1'})

    source = BreezyJobSource({'companies': 'lufco', 'max_jobs': 10})
    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['BREEZY_2']
    assert storage.load_seen_keys(db, 'breezy') == {
        'Lufco|BREEZY_1', 'Lufco|BREEZY_2',
    }


def test_all_sources_appends_breezy_after_personio(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        personio={'companies': 'personio'},
        breezy={'companies': 'lufco'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == ['company-crawlers', 'personio', 'breezy']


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


def test_pipeline_cli_breezy_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['breezy'] is None


def test_pipeline_cli_passes_breezy_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--breezy',
        '--breezy-companies', 'lufco,acme', '--breezy-max', '25',
    ])
    assert captured['kwargs']['breezy'] == {
        'companies': 'lufco,acme',
        'max_jobs': 25,
    }


def test_pipeline_cli_passes_breezy_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--breezy', '--breezy-companies', 'lufco'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['breezy'] == {
        'companies': 'lufco',
        'max_jobs': 300,
    }
