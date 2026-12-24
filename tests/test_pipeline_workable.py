"""pipeline 的 Workable 可选接线、增量账本与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.storage as storage
import findjobs.workable_source as workable_source
from findjobs import job_source
from findjobs.job_source import WorkableJobSource


class _FakeWorkable:
    seen = None

    def __init__(self, query='', location='', workplace='', limit=100, **_kwargs):
        _FakeWorkable.seen = {
            'query': query, 'location': location, 'workplace': workplace, 'limit': limit,
        }

    def fetch(self):
        return [
            {'company_name': 'Acme', 'job_id': 'WORKABLE_1', 'job_title': 'Engineer'},
            {'company_name': 'Acme', 'job_id': 'WORKABLE_1', 'job_title': 'Engineer'},
            {'company_name': 'Beta', 'job_id': 'WORKABLE_2', 'job_title': 'Designer'},
        ]


class _FailingWorkable:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('workable down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_workable_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeWorkable.seen = None
    monkeypatch.setattr(workable_source, 'WorkableSource', _FakeWorkable)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeWorkable.seen is None


def test_workable_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeWorkable.seen = None
    monkeypatch.setattr(workable_source, 'WorkableSource', _FakeWorkable)

    result = pipeline.step1_crawl_jobs(workable={
        'query': 'engineer', 'location': 'London', 'workplace': 'remote', 'max_jobs': 50,
    })

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeWorkable.seen == {
        'query': 'engineer', 'location': 'London', 'workplace': 'remote', 'limit': 50,
    }
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Acme', 'WORKABLE_1'), ('Beta', 'WORKABLE_2'),
    }


def test_workable_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(workable_source, 'WorkableSource', _FailingWorkable)

    result = pipeline.step1_crawl_jobs(workable={'max_jobs': 10})

    assert result['success'] is True
    assert result['count'] == 1


def test_workable_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(workable_source, 'WorkableSource', _FakeWorkable)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'workable', {'Acme|WORKABLE_1'})
    source = WorkableJobSource({'max_jobs': 10})

    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['WORKABLE_2']
    assert storage.load_seen_keys(db, 'workable') == {'Acme|WORKABLE_1', 'Beta|WORKABLE_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0


def test_all_sources_appends_workable_after_jobspresso(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        recruitee={'companies': 'bunq'},
        jobspresso={'max_jobs': 10},
        workable={'query': 'engineer'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'recruitee', 'jobspresso', 'workable',
    ]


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


def test_pipeline_cli_workable_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['workable'] is None


def test_pipeline_cli_passes_workable_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--workable',
        '--workable-query', 'software engineer', '--workable-location', 'London',
        '--workable-workplace', 'remote', '--workable-max', '25',
    ])
    assert captured['kwargs']['workable'] == {
        'query': 'software engineer', 'location': 'London', 'workplace': 'remote', 'max_jobs': 25,
    }


def test_pipeline_cli_passes_workable_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--workable', '--workable-query', 'engineer', '--workable-max', '12'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['workable'] == {
        'query': 'engineer', 'location': '', 'workplace': '', 'max_jobs': 12,
    }
