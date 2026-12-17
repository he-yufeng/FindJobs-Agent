"""pipeline 的 SmartRecruiters 可选接线、增量账本与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.smartrecruiters_source as smartrecruiters_source
import findjobs.storage as storage
from findjobs import job_source
from findjobs.job_source import SmartRecruitersJobSource


class _FakeSmartRecruiters:
    seen = None

    def __init__(self, companies=None, limit=300, **_kwargs):
        _FakeSmartRecruiters.seen = {'companies': companies, 'limit': limit}

    def fetch(self):
        return [
            {'company_name': 'Acme', 'job_id': 'SR_1', 'job_title': 'Engineer'},
            {'company_name': 'Acme', 'job_id': 'SR_1', 'job_title': 'Engineer'},
            {'company_name': 'Acme', 'job_id': 'SR_2', 'job_title': 'Researcher'},
        ]


class _FailingSmartRecruiters:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('smartrecruiters down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_smartrecruiters_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeSmartRecruiters.seen = None
    monkeypatch.setattr(smartrecruiters_source, 'SmartRecruitersApiSource', _FakeSmartRecruiters)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeSmartRecruiters.seen is None


def test_smartrecruiters_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeSmartRecruiters.seen = None
    monkeypatch.setattr(smartrecruiters_source, 'SmartRecruitersApiSource', _FakeSmartRecruiters)

    result = pipeline.step1_crawl_jobs(smartrecruiters={'companies': 'acme, other', 'max_jobs': 50})

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeSmartRecruiters.seen == {'companies': ['acme', 'other'], 'limit': 50}
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Acme', 'SR_1'), ('Acme', 'SR_2'),
    }


def test_smartrecruiters_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(smartrecruiters_source, 'SmartRecruitersApiSource', _FailingSmartRecruiters)

    result = pipeline.step1_crawl_jobs(smartrecruiters={'companies': 'acme'})

    assert result['success'] is True
    assert result['count'] == 1


def test_smartrecruiters_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(smartrecruiters_source, 'SmartRecruitersApiSource', _FakeSmartRecruiters)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'smartrecruiters', {'Acme|SR_1'})
    source = SmartRecruitersJobSource({'companies': 'acme', 'max_jobs': 10})

    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['SR_2']
    assert storage.load_seen_keys(db, 'smartrecruiters') == {'Acme|SR_1', 'Acme|SR_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0


def test_all_sources_appends_smartrecruiters_after_lever(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        freehire={'query': 'x'}, remotive={'search': 'x'}, ashby={'companies': 'openai'},
        greenhouse={'companies': 'anthropic'}, lever={'companies': 'palantir'},
        smartrecruiters={'companies': 'acme'}, root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'freehire', 'remotive', 'ashby', 'greenhouse', 'lever', 'smartrecruiters',
    ]


def _capture_cli(monkeypatch, argv):
    captured = {}

    def fake_step1(*args, **kwargs):
        captured['kwargs'] = kwargs
        return {'success': True, 'count': 0, 'file': ''}

    monkeypatch.setattr(pipeline, 'step1_crawl_jobs', fake_step1)
    monkeypatch.setattr(pipeline, 'show_next_steps', lambda: None)
    monkeypatch.setattr(sys, 'argv', ['findjobs', *argv])
    pipeline.main()
    return captured


def test_pipeline_cli_smartrecruiters_off_by_default(monkeypatch):
    captured = _capture_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['smartrecruiters'] is None


def test_pipeline_cli_passes_smartrecruiters_options(monkeypatch):
    captured = _capture_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--smartrecruiters',
        '--smartrecruiters-companies', 'acme,other', '--smartrecruiters-max', '25',
    ])
    assert captured['kwargs']['smartrecruiters'] == {'companies': 'acme,other', 'max_jobs': 25}
