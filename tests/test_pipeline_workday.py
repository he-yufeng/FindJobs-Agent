"""pipeline 的 Workday 可选接线与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.storage as storage
import findjobs.workday_source as workday_source
from findjobs import job_source
from findjobs.job_source import WorkdayJobSource


class _FakeWorkday:
    seen = None

    def __init__(self, companies=None, limit=100, search='', include_details=True, **_kwargs):
        _FakeWorkday.seen = {
            'companies': companies,
            'limit': limit,
            'search': search,
            'include_details': include_details,
        }

    def fetch(self):
        return [
            {'company_name': 'acme', 'job_id': 'WORKDAY_acme_1', 'job_title': 'Engineer'},
            {'company_name': 'acme', 'job_id': 'WORKDAY_acme_1', 'job_title': 'Engineer'},
            {'company_name': 'acme', 'job_id': 'WORKDAY_acme_2', 'job_title': 'Researcher'},
        ]


class _FailingWorkday:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('workday down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_workday_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeWorkday.seen = None
    monkeypatch.setattr(workday_source, 'WorkdayApiSource', _FakeWorkday)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeWorkday.seen is None


def test_workday_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeWorkday.seen = None
    monkeypatch.setattr(workday_source, 'WorkdayApiSource', _FakeWorkday)

    result = pipeline.step1_crawl_jobs(
        workday={
            'companies': 'acme/wd5/Careers,beta/wd1/Jobs',
            'search': 'engineer',
            'max_jobs': 25,
            'include_details': False,
        }
    )

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeWorkday.seen == {
        'companies': ['acme/wd5/Careers', 'beta/wd1/Jobs'],
        'limit': 25,
        'search': 'engineer',
        'include_details': False,
    }
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('acme', 'WORKDAY_acme_1'), ('acme', 'WORKDAY_acme_2'),
    }


def test_workday_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(workday_source, 'WorkdayApiSource', _FailingWorkday)

    result = pipeline.step1_crawl_jobs(workday={'companies': 'acme/wd5/Careers'})

    assert result['success'] is True
    assert result['count'] == 1


def test_workday_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    _FakeWorkday.seen = None
    monkeypatch.setattr(workday_source, 'WorkdayApiSource', _FakeWorkday)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'workday', {'acme|WORKDAY_acme_1'})

    source = WorkdayJobSource({'companies': 'acme/wd5/Careers', 'max_jobs': 10})
    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['WORKDAY_acme_2']
    assert storage.load_seen_keys(db, 'workday') == {
        'acme|WORKDAY_acme_1', 'acme|WORKDAY_acme_2',
    }


def test_all_sources_appends_workday_after_freshremote(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        freshremote={'max_jobs': 5},
        workday={'companies': 'acme/wd5/Careers'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == ['company-crawlers', 'freshremote', 'workday']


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


def test_pipeline_cli_workday_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['workday'] is None


def test_pipeline_cli_passes_workday_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--workday',
        '--workday-companies', 'acme/wd5/Careers,beta/wd1/Jobs',
        '--workday-search', 'engineer', '--workday-max', '25',
        '--workday-no-details',
    ])
    assert captured['kwargs']['workday'] == {
        'companies': 'acme/wd5/Careers,beta/wd1/Jobs',
        'search': 'engineer',
        'max_jobs': 25,
        'include_details': False,
    }


def test_pipeline_cli_passes_workday_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--workday', '--workday-companies', 'acme/wd5/Careers'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['workday'] == {
        'companies': 'acme/wd5/Careers',
        'search': '',
        'max_jobs': 100,
        'include_details': True,
    }
