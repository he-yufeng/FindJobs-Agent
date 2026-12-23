"""pipeline 的 Jobspresso 可选接线、增量账本与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.storage as storage
import findjobs.jobspresso_source as jobspresso_source
from findjobs import job_source
from findjobs.job_source import JobspressoJobSource


class _FakeJobspresso:
    seen = None

    def __init__(self, limit=300, **_kwargs):
        _FakeJobspresso.seen = {'limit': limit}

    def fetch(self):
        return [
            {'company_name': 'Rightway', 'job_id': 'JOBSPRESSO_1', 'job_title': 'Designer'},
            {'company_name': 'Rightway', 'job_id': 'JOBSPRESSO_1', 'job_title': 'Designer'},
            {'company_name': 'Render', 'job_id': 'JOBSPRESSO_2', 'job_title': 'Data Scientist'},
        ]


class _FailingJobspresso:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('jobspresso down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_jobspresso_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeJobspresso.seen = None
    monkeypatch.setattr(jobspresso_source, 'JobspressoSource', _FakeJobspresso)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeJobspresso.seen is None


def test_jobspresso_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeJobspresso.seen = None
    monkeypatch.setattr(jobspresso_source, 'JobspressoSource', _FakeJobspresso)

    result = pipeline.step1_crawl_jobs(jobspresso={'max_jobs': 50})

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeJobspresso.seen == {'limit': 50}
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Rightway', 'JOBSPRESSO_1'), ('Render', 'JOBSPRESSO_2'),
    }


def test_jobspresso_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(jobspresso_source, 'JobspressoSource', _FailingJobspresso)

    result = pipeline.step1_crawl_jobs(jobspresso={'max_jobs': 10})

    assert result['success'] is True
    assert result['count'] == 1


def test_jobspresso_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(jobspresso_source, 'JobspressoSource', _FakeJobspresso)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'jobspresso', {'Rightway|JOBSPRESSO_1'})
    source = JobspressoJobSource({'max_jobs': 10})

    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['JOBSPRESSO_2']
    assert storage.load_seen_keys(db, 'jobspresso') == {'Rightway|JOBSPRESSO_1', 'Render|JOBSPRESSO_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0


def test_all_sources_appends_jobspresso_after_recruitee(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        landingjobs={'max_jobs': 10},
        recruitee={'companies': 'bunq'},
        jobspresso={'max_jobs': 10},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'landingjobs', 'recruitee', 'jobspresso',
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


def test_pipeline_cli_jobspresso_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['jobspresso'] is None


def test_pipeline_cli_passes_jobspresso_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--jobspresso', '--jobspresso-max', '25',
    ])
    assert captured['kwargs']['jobspresso'] == {'max_jobs': 25}


def test_pipeline_cli_passes_jobspresso_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--jobspresso', '--jobspresso-max', '12'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['jobspresso'] == {'max_jobs': 12}
