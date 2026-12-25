"""pipeline 的 Hacker News 可选接线与 CLI 参数。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.pipeline as pipeline
import findjobs.hackernews_source as hackernews_source
from findjobs import job_source
from findjobs.job_source import HackerNewsJobSource


class _FakeHackerNews:
    seen = None

    def __init__(self, limit=100, thread_id=None, **_kwargs):
        _FakeHackerNews.seen = {'limit': limit, 'thread_id': thread_id}

    def fetch(self):
        return [
            {'company_name': 'Acme', 'job_id': 'HN_1', 'job_title': 'Engineer'},
            {'company_name': 'Acme', 'job_id': 'HN_1', 'job_title': 'Engineer'},
            {'company_name': 'Beta', 'job_id': 'HN_2', 'job_title': 'Designer'},
        ]


class _FailingHackerNews:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('hackernews down')


def _fake_company_run(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


def test_hackernews_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeHackerNews.seen = None
    monkeypatch.setattr(hackernews_source, 'HackerNewsSource', _FakeHackerNews)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeHackerNews.seen is None


def test_hackernews_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    _FakeHackerNews.seen = None
    monkeypatch.setattr(hackernews_source, 'HackerNewsSource', _FakeHackerNews)

    result = pipeline.step1_crawl_jobs(hackernews={'thread': '50716606', 'max_jobs': 25})

    assert result['success'] is True
    assert result['count'] == 3
    assert _FakeHackerNews.seen == {'limit': 25, 'thread_id': '50716606'}
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert {(j['company_name'], j['job_id']) for j in jobs} == {
        ('腾讯', 'TC_1'), ('Acme', 'HN_1'), ('Beta', 'HN_2'),
    }


def test_hackernews_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_company_run(tmp_path))
    monkeypatch.setattr(hackernews_source, 'HackerNewsSource', _FailingHackerNews)

    result = pipeline.step1_crawl_jobs(hackernews={'max_jobs': 10})

    assert result['success'] is True
    assert result['count'] == 1


def test_all_sources_appends_hackernews_after_workable(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        jobspresso={'max_jobs': 10},
        workable={'query': 'engineer'},
        hackernews={'thread': '50716606'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'jobspresso', 'workable', 'hackernews',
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


def test_pipeline_cli_hackernews_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['hackernews'] is None


def test_pipeline_cli_passes_hackernews_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--hackernews',
        '--hackernews-thread', '50716606', '--hackernews-max', '25',
    ])
    assert captured['kwargs']['hackernews'] == {'thread': '50716606', 'max_jobs': 25}


def test_pipeline_cli_passes_hackernews_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--hackernews', '--hackernews-max', '10'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['hackernews'] == {'thread': '', 'max_jobs': 10}
