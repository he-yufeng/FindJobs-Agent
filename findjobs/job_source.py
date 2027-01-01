#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可插拔岗位源（JobSource 接口）

爬虫、第三方招聘 API、本地 jobs.json 走同一入口：每个源实现
``name`` + ``fetch() -> list[dict]``，返回统一 schema 的岗位字典。
pipeline 只遍历注册表，用户换源/加源不改 pipeline 代码。

新增一个源就是新写一个类，例如：

    class MyApiSource:
        name = "my-api"
        def fetch(self) -> list[dict]:
            ...  # 拉数并归一到统一 schema

    from findjobs.job_source import register_source
    register_source(MyApiSource())
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

# 岗位字典的统一 schema（各源归一到这些键；缺省键给空串，不下猜）
CANONICAL_KEYS = (
    'company_name', 'job_title', 'job_id', 'category', 'location', 'job_type',
    'special_program', 'job_description', 'job_requirements', 'apply_url',
    'source_url',
)


class JobSource(Protocol):
    """一个岗位来源：把"去拉岗位"变成统一 schema 的岗位列表。"""

    name: str

    def fetch(self) -> List[Dict[str, Any]]:
        """拉取并返回岗位字典列表；失败记日志并返回已抓到的部分，不抛给 pipeline。"""
        ...


def canonicalize(job: Dict[str, Any]) -> Dict[str, Any]:
    """把一条岗位记录归一到统一 schema：缺的键补空串，多余的键保留。"""
    return {key: job.get(key, '') or '' for key in CANONICAL_KEYS} | {
        k: v for k, v in job.items() if k not in CANONICAL_KEYS
    }


class JsonFileSource:
    """本地 JSON 岗位文件（demo 模式、离线回归、用户自有数据）。"""

    name = "json-file"

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def fetch(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            logger.error(f"json-file 源不存在: {self.path}")
            return []
        with open(self.path, 'r', encoding='utf-8') as f:
            jobs = json.load(f)
        logger.info(f"json-file 源: {self.path.name} 读出 {len(jobs)} 个岗位")
        return [canonicalize(job) for job in jobs]


class CompanyCrawlerSource:
    """公司定向爬虫组（job_crawler_v2 那一批 per-company 爬虫）。

    沿用子进程跑法：爬虫状态和信号处理与 `python -m findjobs.job_crawler_v2`
    完全一致，只是把它收进统一接口。
    """

    name = "company-crawlers"

    def __init__(self, companies: Optional[List[str]] = None, root: Optional[Path] = None):
        self.companies = companies
        self.root = Path(root) if root else ROOT_DIR
        self._seen_keys: set = set()

    def set_seen(self, job_keys: set) -> None:
        """增量模式下把已见账本转给子进程：支持早停的爬虫少翻页。"""
        self._seen_keys = set(job_keys)

    def fetch(self) -> List[Dict[str, Any]]:
        raw_file = self.root / 'crawled_jobs_raw.json'
        cmd = [sys.executable, '-m', 'findjobs.job_crawler_v2', '-f', str(raw_file)]
        if self.companies:
            cmd.extend(['-c'] + self.companies)
        seen_file = None
        if self._seen_keys:
            seen_file = self.root / 'data' / '.crawl_seen_handoff.json'
            seen_file.parent.mkdir(parents=True, exist_ok=True)
            with open(seen_file, 'w', encoding='utf-8') as f:
                json.dump(sorted(self._seen_keys), f, ensure_ascii=False)
            cmd.extend(['--seen-file', str(seen_file)])
        try:
            logger.info(f"company-crawlers 源: {' '.join(cmd)}")
            result = subprocess.run(cmd, cwd=str(self.root))
            if result.returncode != 0:
                logger.warning("company-crawlers 源非零退出，读已有产物继续")
        finally:
            if seen_file is not None:
                seen_file.unlink(missing_ok=True)
        if not raw_file.exists():
            logger.error("company-crawlers 源未生成输出文件")
            return []
        with open(raw_file, 'r', encoding='utf-8') as f:
            return [canonicalize(job) for job in json.load(f)]


class FreehireApiSource:
    """freehire.me 聚合 API（免 key 的 IT 职位聚合）。

    沿用子进程跑法，与 `python -m findjobs.freehire_source` 的参数面一致。
    """

    name = "freehire"

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        freehire_file = self.root / 'freehire_jobs_raw.json'
        options = self.options
        cmd = [
            sys.executable,
            '-m', 'findjobs.freehire_source',
            '-f', str(freehire_file),
            '-m', str(options.get('max_jobs') or 300),
        ]
        if options.get('query'):
            cmd += ['-q', options['query']]
        if options.get('skills'):
            cmd += ['--skills', options['skills']]
        if options.get('countries'):
            cmd += ['--countries', options['countries']]
        logger.info(f"freehire 源: {' '.join(cmd)}")
        result = subprocess.run(cmd, cwd=str(self.root))
        if result.returncode != 0 or not freehire_file.exists():
            logger.warning("⚠️  freehire 源拉取失败，跳过该源继续")
            return []
        with open(freehire_file, 'r', encoding='utf-8') as f:
            return [canonicalize(job) for job in json.load(f)]


class RemotiveApiSource:
    """Remotive 远程岗位公开 API（免 key），进程内调用。

    与 freehire 互补：freehire 偏 IT 聚合，Remotive 偏全品类远程岗。
    """

    name = "remotive"

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.remotive_source import RemotiveSource  # 延迟导入避开环

        options = self.options
        logger.info(
            f"remotive 源: search={options.get('search') or '-'} "
            f"category={options.get('category') or '-'} max={options.get('max_jobs') or 200}"
        )
        return RemotiveSource(
            search=options.get('search') or '',
            category=options.get('category') or '',
            limit=options.get('max_jobs') or 200,
        ).fetch()


class AshbyJobSource:
    """Ashby 招聘板源（OpenAI/Perplexity/Notion 等海外公司，免 key），进程内调用。

    与公司爬虫组互补：那批是国内大厂，这里是海外 AI/科技公司。
    """

    name = "ashby"

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.ashby_source import AshbyApiSource  # 延迟导入避开环

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        logger.info(
            f"ashby 源: companies={','.join(companies) if companies else '默认集'} "
            f"max={options.get('max_jobs') or 300}"
        )
        return AshbyApiSource(
            companies=companies,
            limit=options.get('max_jobs') or 300,
        ).fetch()


class GreenhouseJobSource:
    """Greenhouse 招聘板源（Anthropic/Databricks/Scale AI 等海外公司，免 key），进程内调用。

    与 Ashby 同为一板一调用的公开 posting API，补足海外 AI/科技公司。
    """

    name = "greenhouse"

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.greenhouse_source import GreenhouseApiSource  # 延迟导入避开环

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        logger.info(
            f"greenhouse 源: companies={','.join(companies) if companies else '默认集'} "
            f"max={options.get('max_jobs') or 300}"
        )
        return GreenhouseApiSource(
            companies=companies or None,
            limit=options.get('max_jobs') or 300,
        ).fetch()


class LeverJobSource:
    """Lever 招聘板源（Palantir/Spotify/Shield AI 等，免 key），进程内调用。"""

    name = "lever"

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.lever_source import LeverApiSource

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        logger.info(
            f"lever 源: companies={','.join(companies) if companies else '默认集'} "
            f"max={options.get('max_jobs') or 300}"
        )
        return LeverApiSource(
            companies=companies or None,
            limit=options.get('max_jobs') or 300,
        ).fetch()


class RecruiteeJobSource:
    """Recruitee 招聘板源（bunq/Personio 等，免 key），进程内调用。"""

    name = "recruitee"

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.recruitee_source import RecruiteeApiSource

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        logger.info(
            f"recruitee 源: companies={','.join(companies) if companies else '默认集'} "
            f"max={options.get('max_jobs') or 300}"
        )
        return RecruiteeApiSource(
            companies=companies or None,
            limit=options.get('max_jobs') or 300,
        ).fetch()


class SmartRecruitersJobSource:
    """SmartRecruiters 招聘板源（分页公开 Postings API，免 key）。"""

    name = 'smartrecruiters'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.smartrecruiters_source import SmartRecruitersApiSource

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        logger.info(
            f"smartrecruiters 源: companies={','.join(companies) if companies else '默认集'} "
            f"max={options.get('max_jobs') or 300}"
        )
        return SmartRecruitersApiSource(
            companies=companies or None,
            limit=options.get('max_jobs') or 300,
        ).fetch()


class MeituanJobSource:
    """美团招聘公开 JSON 源（POST 分页，免 key、免浏览器）。"""

    name = 'meituan'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.meituan_source import MeituanApiSource

        options = self.options
        logger.info(f"meituan 源: max={options.get('max_jobs') or 300}")
        return MeituanApiSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class ArbeitnowJobSource:
    """Arbeitnow 公开岗位源（page 分页 JSON，免 key）。"""

    name = 'arbeitnow'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.arbeitnow_source import ArbeitnowApiSource

        options = self.options
        logger.info(f"arbeitnow 源: max={options.get('max_jobs') or 300}")
        return ArbeitnowApiSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class HimalayasJobSource:
    """Himalayas 公开远程岗位源（cursor 分页 JSON，免 key）。"""

    name = 'himalayas'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.himalayas_source import HimalayasApiSource

        options = self.options
        logger.info(f"himalayas 源: max={options.get('max_jobs') or 300}")
        return HimalayasApiSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class RemoteOkJobSource:
    """Remote OK 公开远程岗位源（免 key 列表 API，进程内调用）。"""

    name = 'remoteok'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.remoteok_source import RemoteOkApiSource

        options = self.options
        logger.info(f"remoteok 源: max={options.get('max_jobs') or 300}")
        return RemoteOkApiSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class JobicyJobSource:
    """Jobicy 公开远程岗位源（免 key cursor 分页 API，进程内调用）。"""

    name = 'jobicy'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.jobicy_source import JobicyApiSource

        options = self.options
        logger.info(f"jobicy 源: max={options.get('max_jobs') or 300}")
        return JobicyApiSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class WeWorkRemotelyJobSource:
    """We Work Remotely 公开远程岗位源（免 key RSS 列表，进程内调用）。"""

    name = 'weworkremotely'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.weworkremotely_source import WeWorkRemotelySource

        options = self.options
        logger.info(f"weworkremotely 源: max={options.get('max_jobs') or 300}")
        return WeWorkRemotelySource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class WorkingNomadsJobSource:
    """Working Nomads 公开远程岗位源（免 key JSON 列表，进程内调用）。"""

    name = 'workingnomads'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.workingnomads_source import WorkingNomadsSource

        options = self.options
        logger.info(f"workingnomads 源: max={options.get('max_jobs') or 300}")
        return WorkingNomadsSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class LandingJobsJobSource:
    """Landing.jobs 公开岗位源（offset 分页 JSON，免 key，进程内调用）。"""

    name = 'landingjobs'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.landingjobs_source import LandingJobsApiSource

        options = self.options
        logger.info(f"landingjobs 源: max={options.get('max_jobs') or 300}")
        return LandingJobsApiSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class JobspressoJobSource:
    """Jobspresso 公开远程岗位源（免 key RSS 列表，进程内调用）。"""

    name = 'jobspresso'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.jobspresso_source import JobspressoSource

        options = self.options
        logger.info(f"jobspresso 源: max={options.get('max_jobs') or 300}")
        return JobspressoSource(
            limit=options.get('max_jobs') or 300,
        ).fetch()


class WorkableJobSource:
    """Workable 公开招聘岗位源（免 key 搜索 API，进程内调用）。"""

    name = 'workable'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.workable_source import WorkableSource

        options = self.options
        logger.info(
            f"workable 源: query={options.get('query') or '-'} "
            f"location={options.get('location') or '-'} "
            f"workplace={options.get('workplace') or '-'} "
            f"max={options.get('max_jobs') or 100}"
        )
        return WorkableSource(
            query=options.get('query') or '',
            location=options.get('location') or '',
            workplace=options.get('workplace') or '',
            limit=options.get('max_jobs') or 100,
        ).fetch()


class HackerNewsJobSource:
    """Hacker News 每月 “Ask HN: Who is hiring?” 公开岗位源（免 key Algolia API，进程内调用）。"""

    name = 'hackernews'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.hackernews_source import HackerNewsSource

        options = self.options
        logger.info(
            f"hackernews 源: thread={options.get('thread') or '最新'} "
            f"max={options.get('max_jobs') or 100}"
        )
        return HackerNewsSource(
            limit=options.get('max_jobs') or 100,
            thread_id=options.get('thread') or None,
        ).fetch()


class PersonioJobSource:
    """Personio 公开招聘 XML 源（免 key，一公司一调用，进程内调用）。"""

    name = 'personio'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.personio_source import PersonioApiSource

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        logger.info(
            f"personio 源: companies={','.join(companies) if companies else '默认集'} "
            f"language={options.get('language') or 'en'} "
            f"max={options.get('max_jobs') or 300}"
        )
        limit = options.get('max_jobs')
        if limit is None:
            limit = 300
        return PersonioApiSource(
            companies=companies or None,
            limit=limit,
            language=options.get('language') or 'en',
        ).fetch()


class BreezyJobSource:
    """Breezy HR 公开招聘 JSON 源（免 key，一公司一调用，进程内调用）。"""

    name = 'breezy'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.breezy_source import BreezyApiSource

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        limit = options.get('max_jobs')
        if limit is None:
            limit = 300
        logger.info(
            f"breezy 源: companies={','.join(companies) if companies else '默认集'} "
            f"max={limit}"
        )
        return BreezyApiSource(
            companies=companies or None,
            limit=limit,
        ).fetch()


class FreshRemoteRolesJobSource:
    """FreshRemoteRoles 全远程岗位公开 API（免 key，进程内调用）。"""

    name = 'freshremote'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.freshremote_source import FreshRemoteRolesSource

        options = self.options
        limit = options.get('max_jobs')
        if limit is None:
            limit = 300
        logger.info(
            f"freshremote 源: country={options.get('country') or '-'} "
            f"region={options.get('region') or '-'} direction={options.get('direction') or '-'} "
            f"technology={options.get('technology') or '-'} "
            f"worldwide={bool(options.get('worldwide'))} max={limit}"
        )
        return FreshRemoteRolesSource(
            max_jobs=limit,
            country=options.get('country') or '',
            region=options.get('region') or '',
            direction=options.get('direction') or '',
            technology=options.get('technology') or '',
            worldwide=bool(options.get('worldwide')),
        ).fetch()


class WorkdayJobSource:
    """Workday 公开招聘 API 源（免 key，一公司一站点，逐岗补详情）。"""

    name = 'workday'

    def __init__(self, options: Optional[Dict[str, Any]] = None, root: Optional[Path] = None):
        self.options = dict(options or {})
        self.root = Path(root) if root else ROOT_DIR

    def fetch(self) -> List[Dict[str, Any]]:
        from findjobs.workday_source import WorkdayApiSource

        options = self.options
        companies = options.get('companies')
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(',') if c.strip()]
        limit = options.get('max_jobs')
        if limit is None:
            limit = 100
        include_details = options.get('include_details')
        if include_details is None:
            include_details = True
        logger.info(
            f"workday 源: companies={len(companies) if companies else '默认集'} "
            f"search={options.get('search') or '-'} details={bool(include_details)} max={limit}"
        )
        return WorkdayApiSource(
            companies=companies or None,
            limit=limit,
            search=options.get('search') or '',
            include_details=bool(include_details),
        ).fetch()


def job_key(job: Dict[str, Any]) -> str:
    """稳定身份键：`公司|job_id`（无 job_id 时 `公司|标题|地点`）。

    单次运行的去重和跨运行的已见账本（storage.crawl_seen）共用这把钥匙，
    两边的"同一个岗位"才是同一个意思。
    """
    identity = job.get('job_id') or f"{job.get('job_title', '')}|{job.get('location', '')}"
    return f"{job.get('company_name', '')}|{identity}"


def dedupe_jobs(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 job_key 去重，先到的赢。"""
    seen: set = set()
    unique: List[Dict[str, Any]] = []
    for job in jobs:
        key = job_key(job)
        if key in seen:
            continue
        seen.add(key)
        unique.append(job)
    return unique


def default_sources(
    companies: Optional[List[str]] = None,
    freehire: Optional[Dict[str, Any]] = None,
    remotive: Optional[Dict[str, Any]] = None,
    ashby: Optional[Dict[str, Any]] = None,
    root: Optional[Path] = None,
    greenhouse: Optional[Dict[str, Any]] = None,
    lever: Optional[Dict[str, Any]] = None,
    smartrecruiters: Optional[Dict[str, Any]] = None,
    meituan: Optional[Dict[str, Any]] = None,
    arbeitnow: Optional[Dict[str, Any]] = None,
    himalayas: Optional[Dict[str, Any]] = None,
    remoteok: Optional[Dict[str, Any]] = None,
    jobicy: Optional[Dict[str, Any]] = None,
    weworkremotely: Optional[Dict[str, Any]] = None,
    workingnomads: Optional[Dict[str, Any]] = None,
    landingjobs: Optional[Dict[str, Any]] = None,
    recruitee: Optional[Dict[str, Any]] = None,
    jobspresso: Optional[Dict[str, Any]] = None,
    workable: Optional[Dict[str, Any]] = None,
    hackernews: Optional[Dict[str, Any]] = None,
    personio: Optional[Dict[str, Any]] = None,
    breezy: Optional[Dict[str, Any]] = None,
    freshremote: Optional[Dict[str, Any]] = None,
    workday: Optional[Dict[str, Any]] = None,
) -> List[JobSource]:
    """默认注册表：公司爬虫组，配置了 freehire/remotive/ashby/greenhouse/lever/smartrecruiters/meituan/arbeitnow/himalayas/remoteok/jobicy/weworkremotely/workingnomads/landingjobs/recruitee/jobspresso/workable/hackernews/personio/breezy/freshremote/workday 时追加聚合源。"""
    sources: List[JobSource] = [CompanyCrawlerSource(companies, root=root)]
    if freehire:
        sources.append(FreehireApiSource(freehire, root=root))
    if remotive:
        sources.append(RemotiveApiSource(remotive, root=root))
    if ashby:
        sources.append(AshbyJobSource(ashby, root=root))
    if greenhouse:
        sources.append(GreenhouseJobSource(greenhouse, root=root))
    if lever:
        sources.append(LeverJobSource(lever, root=root))
    if smartrecruiters:
        sources.append(SmartRecruitersJobSource(smartrecruiters, root=root))
    if meituan:
        sources.append(MeituanJobSource(meituan, root=root))
    if arbeitnow:
        sources.append(ArbeitnowJobSource(arbeitnow, root=root))
    if himalayas:
        sources.append(HimalayasJobSource(himalayas, root=root))
    if remoteok:
        sources.append(RemoteOkJobSource(remoteok, root=root))
    if jobicy:
        sources.append(JobicyJobSource(jobicy, root=root))
    if weworkremotely:
        sources.append(WeWorkRemotelyJobSource(weworkremotely, root=root))
    if workingnomads:
        sources.append(WorkingNomadsJobSource(workingnomads, root=root))
    if landingjobs:
        sources.append(LandingJobsJobSource(landingjobs, root=root))
    if recruitee:
        sources.append(RecruiteeJobSource(recruitee, root=root))
    if jobspresso:
        sources.append(JobspressoJobSource(jobspresso, root=root))
    if workable:
        sources.append(WorkableJobSource(workable, root=root))
    if hackernews:
        sources.append(HackerNewsJobSource(hackernews, root=root))
    if personio:
        sources.append(PersonioJobSource(personio, root=root))
    if breezy:
        sources.append(BreezyJobSource(breezy, root=root))
    if freshremote:
        sources.append(FreshRemoteRolesJobSource(freshremote, root=root))
    if workday:
        sources.append(WorkdayJobSource(workday, root=root))
    return sources


_registered: List[JobSource] = []


def register_source(source: JobSource) -> None:
    """往默认注册表尾部追加一个源（用户扩展位）。"""
    _registered.append(source)


def all_sources(
    companies: Optional[List[str]] = None,
    freehire: Optional[Dict[str, Any]] = None,
    remotive: Optional[Dict[str, Any]] = None,
    ashby: Optional[Dict[str, Any]] = None,
    root: Optional[Path] = None,
    greenhouse: Optional[Dict[str, Any]] = None,
    lever: Optional[Dict[str, Any]] = None,
    smartrecruiters: Optional[Dict[str, Any]] = None,
    meituan: Optional[Dict[str, Any]] = None,
    arbeitnow: Optional[Dict[str, Any]] = None,
    himalayas: Optional[Dict[str, Any]] = None,
    remoteok: Optional[Dict[str, Any]] = None,
    jobicy: Optional[Dict[str, Any]] = None,
    weworkremotely: Optional[Dict[str, Any]] = None,
    workingnomads: Optional[Dict[str, Any]] = None,
    landingjobs: Optional[Dict[str, Any]] = None,
    recruitee: Optional[Dict[str, Any]] = None,
    jobspresso: Optional[Dict[str, Any]] = None,
    workable: Optional[Dict[str, Any]] = None,
    hackernews: Optional[Dict[str, Any]] = None,
    personio: Optional[Dict[str, Any]] = None,
    breezy: Optional[Dict[str, Any]] = None,
    freshremote: Optional[Dict[str, Any]] = None,
    workday: Optional[Dict[str, Any]] = None,
) -> List[JobSource]:
    """默认注册表 + 用户注册的所有源。"""
    return default_sources(
        companies=companies, freehire=freehire, remotive=remotive,
        ashby=ashby, greenhouse=greenhouse, lever=lever,
        smartrecruiters=smartrecruiters, meituan=meituan,
        arbeitnow=arbeitnow, himalayas=himalayas, remoteok=remoteok,
        jobicy=jobicy, weworkremotely=weworkremotely,
        workingnomads=workingnomads, landingjobs=landingjobs, recruitee=recruitee,
        jobspresso=jobspresso, workable=workable, hackernews=hackernews,
        personio=personio, breezy=breezy, freshremote=freshremote,
        workday=workday, root=root
    ) + list(_registered)
