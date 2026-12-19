"""pipeline 的 We Work Remotely 可选接线、增量账本与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.storage as storage
import findjobs.weworkremotely_source as wwr_source
from findjobs import job_source
from findjobs.job_source import WeWorkRemotelyJobSource


class _FakeWwr:
    seen = None

    def __init__(self, limit=300, **_kwargs):
        _FakeWwr.seen = {'limit': limit}

    def fetch(self):
        return [
            {'company_name': 'Acme', 'job_id': 'WWR_1', 'job_title': 'Engineer'},
            {'company_name': 'Acme', 'job_id': 'WWR_1', 'job_title': 'Engineer'},
            {'company_name': 'Bee', 'job_id': 'WWR_2', 'job_title': 'Researcher'},
        ]


class _FailingWwr:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('wwr down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_weworkremotely_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeWwr.seen = None
    monkeypatch.setattr(wwr_source, 'WeWorkRemotelySource', _FakeWwr)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeWwr.seen is None


def test_weworkremotely_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeWwr.seen = None
    monkeypatch.setattr(wwr_source, 'WeWorkRemotelySource', _FakeWwr)

    result = pipeline.step1_crawl_jobs(weworkremotely={'max_jobs': 50})

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeWwr.seen == {'limit': 50}
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Acme', 'WWR_1'), ('Bee', 'WWR_2'),
    }


def test_weworkremotely_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(wwr_source, 'WeWorkRemotelySource', _FailingWwr)

    result = pipeline.step1_crawl_jobs(weworkremotely={'max_jobs': 10})

    assert result['success'] is True
    assert result['count'] == 1


def test_weworkremotely_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(wwr_source, 'WeWorkRemotelySource', _FakeWwr)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'weworkremotely', {'Acme|WWR_1'})
    source = WeWorkRemotelyJobSource({'max_jobs': 10})

    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['WWR_2']
    assert storage.load_seen_keys(db, 'weworkremotely') == {'Acme|WWR_1', 'Bee|WWR_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0


def test_all_sources_appends_weworkremotely_after_jobicy(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        freehire={'query': 'x'}, remotive={'search': 'x'}, ashby={'companies': 'openai'},
        greenhouse={'companies': 'anthropic'}, lever={'companies': 'palantir'},
        smartrecruiters={'companies': 'acme'}, meituan={'max_jobs': 10},
        arbeitnow={'max_jobs': 10}, himalayas={'max_jobs': 10},
        remoteok={'max_jobs': 10}, jobicy={'max_jobs': 10},
        weworkremotely={'max_jobs': 10}, root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'freehire', 'remotive', 'ashby', 'greenhouse', 'lever',
        'smartrecruiters', 'meituan', 'arbeitnow', 'himalayas', 'remoteok', 'jobicy',
        'weworkremotely',
    ]


def _capture_cli(monkeypatch, argv):
    captured = {}

    def fake_step1(*args, **kwargs):
        captured['kwargs'] = kwargs
        return {'success': True, 'count': 0, 'file': ''}

    monkeypatch.setattr(pipeline, 'step1_crawl_jobs', fake_step1)
    monkeypatch.setattr(pipeline, 'show_next_steps', lambda: None)
    monkeypatch.setattr(pipeline, 'step2_analyze_with_llm', lambda *a, **k: {'success': False})
    monkeypatch.setattr(pipeline, 'step3_prepare_for_website', lambda *a, **k: {'success': False})
    monkeypatch.setattr(sys, 'argv', ['findjobs', *argv])
    pipeline.main()
    return captured


def test_pipeline_cli_weworkremotely_off_by_default(monkeypatch):
    captured = _capture_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['weworkremotely'] is None


def test_pipeline_cli_passes_weworkremotely_options(monkeypatch):
    captured = _capture_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--weworkremotely', '--weworkremotely-max', '25',
    ])
    assert captured['kwargs']['weworkremotely'] == {'max_jobs': 25}


def test_full_pipeline_passes_weworkremotely_options(monkeypatch):
    captured = _capture_cli(monkeypatch, [
        '--no-backup', '--weworkremotely', '--weworkremotely-max', '12',
    ])
    assert captured['kwargs']['weworkremotely'] == {'max_jobs': 12}
