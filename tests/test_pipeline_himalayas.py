"""pipeline 的 Himalayas 可选接线、增量账本与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.himalayas_source as himalayas_source
import findjobs.pipeline as pipeline
import findjobs.storage as storage
from findjobs import job_source
from findjobs.job_source import HimalayasJobSource


class _FakeHimalayas:
    seen = None

    def __init__(self, limit=300, **_kwargs):
        _FakeHimalayas.seen = {'limit': limit}

    def fetch(self):
        return [
            {'company_name': 'Acme', 'job_id': 'HM_1', 'job_title': 'Engineer'},
            {'company_name': 'Acme', 'job_id': 'HM_1', 'job_title': 'Engineer'},
            {'company_name': 'Bee', 'job_id': 'HM_2', 'job_title': 'Researcher'},
        ]


class _FailingHimalayas:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('himalayas down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_himalayas_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeHimalayas.seen = None
    monkeypatch.setattr(himalayas_source, 'HimalayasApiSource', _FakeHimalayas)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeHimalayas.seen is None


def test_himalayas_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeHimalayas.seen = None
    monkeypatch.setattr(himalayas_source, 'HimalayasApiSource', _FakeHimalayas)

    result = pipeline.step1_crawl_jobs(himalayas={'max_jobs': 50})

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeHimalayas.seen == {'limit': 50}
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Acme', 'HM_1'), ('Bee', 'HM_2'),
    }


def test_himalayas_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(himalayas_source, 'HimalayasApiSource', _FailingHimalayas)

    result = pipeline.step1_crawl_jobs(himalayas={'max_jobs': 10})

    assert result['success'] is True
    assert result['count'] == 1


def test_himalayas_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(himalayas_source, 'HimalayasApiSource', _FakeHimalayas)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'himalayas', {'Acme|HM_1'})
    source = HimalayasJobSource({'max_jobs': 10})

    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['HM_2']
    assert storage.load_seen_keys(db, 'himalayas') == {'Acme|HM_1', 'Bee|HM_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0


def test_all_sources_appends_himalayas_after_arbeitnow(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        freehire={'query': 'x'}, remotive={'search': 'x'}, ashby={'companies': 'openai'},
        greenhouse={'companies': 'anthropic'}, lever={'companies': 'palantir'},
        smartrecruiters={'companies': 'acme'}, meituan={'max_jobs': 10},
        arbeitnow={'max_jobs': 10}, himalayas={'max_jobs': 10}, root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'freehire', 'remotive', 'ashby', 'greenhouse', 'lever',
        'smartrecruiters', 'meituan', 'arbeitnow', 'himalayas',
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


def test_pipeline_cli_himalayas_off_by_default(monkeypatch):
    captured = _capture_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['himalayas'] is None


def test_pipeline_cli_passes_himalayas_options(monkeypatch):
    captured = _capture_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--himalayas', '--himalayas-max', '25',
    ])
    assert captured['kwargs']['himalayas'] == {'max_jobs': 25}


def test_full_pipeline_passes_himalayas_options(monkeypatch):
    captured = _capture_cli(monkeypatch, [
        '--no-backup', '--himalayas', '--himalayas-max', '12',
    ])
    assert captured['kwargs']['himalayas'] == {'max_jobs': 12}
