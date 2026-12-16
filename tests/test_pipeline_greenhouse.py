"""pipeline step1 的 greenhouse 可选接线：默认不拉，开了才拉，失败不拖垮公司爬虫。"""

import json
import subprocess
import sys
from pathlib import Path

import findjobs.greenhouse_source as greenhouse_source
import findjobs.pipeline as pipeline
import findjobs.storage as storage
from findjobs import job_source
from findjobs.job_source import GreenhouseJobSource


def _fake_run_factory(root: Path):
    def fake_run(cmd, **_kwargs):
        (root / 'crawled_jobs_raw.json').write_text(
            json.dumps([{'company_name': '腾讯', 'job_id': 'TC_1'}], ensure_ascii=False),
            encoding='utf-8',
        )
        return subprocess.CompletedProcess(cmd, 0)

    return fake_run


class _FakeGreenhouse:
    """进程内的假 GreenhouseApiSource，记录构造参数。"""

    seen = None

    def __init__(self, companies=None, limit=300, **_kwargs):
        _FakeGreenhouse.seen = {'companies': companies, 'limit': limit}

    def fetch(self):
        return [
            {'company_name': 'Anthropic', 'job_id': 'GH_1', 'job_title': 'Engineer'},
            {'company_name': 'Anthropic', 'job_id': 'GH_1', 'job_title': 'Engineer'},  # 重复
            {'company_name': 'Anthropic', 'job_id': 'GH_2', 'job_title': 'Researcher'},
        ]


class _FailingGreenhouse:
    def __init__(self, **_kwargs):
        pass

    def fetch(self):
        raise RuntimeError('greenhouse down')


def test_greenhouse_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_run_factory(tmp_path))
    _FakeGreenhouse.seen = None
    monkeypatch.setattr(greenhouse_source, 'GreenhouseApiSource', _FakeGreenhouse)

    result = pipeline.step1_crawl_jobs()

    assert result['success'] is True
    assert result['count'] == 1
    assert _FakeGreenhouse.seen is None  # greenhouse 源未被构造


def test_greenhouse_merged_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_run_factory(tmp_path))
    _FakeGreenhouse.seen = None
    monkeypatch.setattr(greenhouse_source, 'GreenhouseApiSource', _FakeGreenhouse)

    result = pipeline.step1_crawl_jobs(
        greenhouse={'companies': 'anthropic, scaleai', 'max_jobs': 50}
    )

    assert result['success'] is True
    assert result['count'] == 3  # 腾讯 TC_1 + Anthropic GH_1/GH_2，同源重复折叠
    jobs = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    ids = {(j['company_name'], j['job_id']) for j in jobs}
    assert ids == {('腾讯', 'TC_1'), ('Anthropic', 'GH_1'), ('Anthropic', 'GH_2')}
    assert _FakeGreenhouse.seen == {'companies': ['anthropic', 'scaleai'], 'limit': 50}


def test_greenhouse_failure_keeps_company_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(pipeline.subprocess, 'run', _fake_run_factory(tmp_path))
    monkeypatch.setattr(greenhouse_source, 'GreenhouseApiSource', _FailingGreenhouse)

    result = pipeline.step1_crawl_jobs(greenhouse={'companies': 'anthropic'})

    assert result['success'] is True
    assert result['count'] == 1  # 公司爬虫结果不受影响


def test_greenhouse_incremental_filters_seen_and_marks_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, 'ROOT_DIR', tmp_path)
    _FakeGreenhouse.seen = None
    monkeypatch.setattr(greenhouse_source, 'GreenhouseApiSource', _FakeGreenhouse)
    db = tmp_path / 'jobs.db'
    storage.mark_seen(db, 'greenhouse', {'Anthropic|GH_1'})

    source = GreenhouseJobSource({'companies': 'anthropic', 'max_jobs': 10})
    first = pipeline.step1_crawl_jobs(sources=[source], incremental=True)

    assert first['success'] is True
    assert first['count'] == 1
    written = json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8'))
    assert [j['job_id'] for j in written] == ['GH_2']
    assert storage.load_seen_keys(db, 'greenhouse') == {'Anthropic|GH_1', 'Anthropic|GH_2'}

    second = pipeline.step1_crawl_jobs(sources=[source], incremental=True)
    assert second['success'] is True
    assert second['count'] == 0
    assert json.loads((tmp_path / 'crawled_jobs_raw.json').read_text(encoding='utf-8')) == []


def test_all_sources_appends_greenhouse_after_ashby(monkeypatch):
    monkeypatch.setattr(job_source, '_registered', [])
    sources = job_source.all_sources(
        freehire={'query': 'x'},
        remotive={'search': 'x'},
        ashby={'companies': 'openai'},
        greenhouse={'companies': 'anthropic'},
        root=Path('/tmp'),
    )
    assert [s.name for s in sources] == [
        'company-crawlers', 'freehire', 'remotive', 'ashby', 'greenhouse',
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


def test_pipeline_cli_greenhouse_off_by_default(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, ['--crawl-only', '--no-backup'])
    assert captured['kwargs']['greenhouse'] is None


def test_pipeline_cli_passes_greenhouse_options(monkeypatch):
    captured = _capture_pipeline_cli(monkeypatch, [
        '--crawl-only', '--no-backup', '--greenhouse',
        '--greenhouse-companies', 'anthropic,scaleai', '--greenhouse-max', '25',
    ])
    assert captured['kwargs']['greenhouse'] == {
        'companies': 'anthropic,scaleai', 'max_jobs': 25,
    }


def test_pipeline_cli_passes_greenhouse_options_in_full_flow(monkeypatch):
    captured = _capture_pipeline_cli(
        monkeypatch,
        ['--no-backup', '--greenhouse', '--greenhouse-companies', 'anthropic'],
        result={'success': False, 'count': 0},
    )
    assert captured['kwargs']['greenhouse'] == {
        'companies': 'anthropic', 'max_jobs': 300,
    }
