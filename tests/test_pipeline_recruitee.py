"""pipeline step1 的 recruitee 可选接线：默认不拉，开了才拉，失败不拖垮公司爬虫。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.recruitee_source as recruitee_source
import findjobs.storage as storage
from findjobs import job_source
from findjobs.job_source import RecruiteeJobSource


def _fake_run_factory(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


class _FakeRecruitee:
    seen = None

    def __init__(self, companies=None, limit=300, **_kwargs):
        _FakeRecruitee.seen = {'companies': companies, 'limit': limit}

    def fetch(self):
        return [
            {'company_name': 'bunq', 'job_id': 'RECRUITEE_1', 'job_title': 'Engineer'},
            {'company_name': 'bunq', 'job_id': 'RECRUITEE_1', 'job_title': 'Engineer'},
            {'company_name': 'bunq', 'job_id': 'RECRUITEE_2', 'job_title': 'Researcher'},
        ]


class _FailingRecruitee:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('recruitee down')


def test_recruitee_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_run_factory(tmp_path))
    _FakeRecruitee.seen = None
    monkeypatch.setattr(recruitee_source, 'RecruiteeApiSource', _FakeRecruitee)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeRecruitee.seen is None


def test_recruitee_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_run_factory(tmp_path))
    _FakeRecruitee.seen = None
    monkeypatch.setattr(recruitee_source, 'RecruiteeApiSource', _FakeRecruitee)

    result = pipeline.step1_crawl_jobs(recruitee={'companies': 'bunq, personio', 'max_jobs': 50})

    assert result['success'] is True
    assert result['count'] == 3
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    ids = {(j['company_name'], j['job_id']) for j in jobs}
    assert ids == {('腾讯', 'TC_1'), ('bunq', 'RECRUITEE_1'), ('bunq', 'RECRUITEE_2')}
    assert _FakeRecruitee.seen == {'companies': ['bunq', 'personio'], 'limit': 50}


def test_recruitee_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_run_factory(tmp_path))
    monkeypatch.setattr(recruitee_source, 'RecruiteeApiSource', _FailingRecruitee)

    result = pipeline.step1_crawl_jobs(recruitee={'companies': 'bunq'})

    assert result['success'] is True
    assert result['count'] == 1


def test_recruitee_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    _FakeRecruitee.seen = None
    monkeypatch.setattr(recruitee_source, 'RecruiteeApiSource', _FakeRecruitee)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'recruitee', {'bunq|RECRUITEE_1'})

    source = RecruiteeJobSource({'companies': 'bunq', 'max_jobs': 10})
    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['RECRUITEE_2']
    assert storage.load_seen_keys(db, 'recruitee') == {'bunq|RECRUITEE_1', 'bunq|RECRUITEE_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0


def test_all_sources_appends_recruitee_after_landingjobs(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        landingjobs={'max_jobs': 10},
        recruitee={'companies': 'bunq'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == ['company-crawlers', 'landingjobs', 'recruitee']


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


def test_pipeline_cli_recruitee_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['recruitee'] is None


def test_pipeline_cli_passes_recruitee_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--recruitee',
        '--recruitee-companies', 'bunq,personio', '--recruitee-max', '25',
    ])
    assert captured['kwargs']['recruitee'] == {'companies': 'bunq,personio', 'max_jobs': 25}


def test_pipeline_cli_passes_recruitee_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--recruitee', '--recruitee-companies', 'bunq'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['recruitee'] == {'companies': 'bunq', 'max_jobs': 300}
