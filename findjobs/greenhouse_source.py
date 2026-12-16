#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Greenhouse 招聘板岗位源适配器

Greenhouse 是海外科技公司常用的招聘系统（Anthropic、Databricks、
Scale AI、Figma、Coinbase 等都在用）。公开 job board API 免 key，一次
调用返回该公司全部在招岗位；加 content=true 直接带完整 JD：
GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true

响应是 {"jobs": [...], "meta": {"total": N}}，列表接口不分页，每次全量
拉取（增量过滤交给 pipeline 的已见账本）；meta.total 只是总数提示，
limit 是本地截断。content 字段是被 HTML 转义过的 HTML，这里解一层、
去标签、再解实体转成纯文本，下游分析/匹配零改动。
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

GREENHOUSE_API_TEMPLATE = 'https://boards-api.greenhouse.io/v1/boards/{company}/jobs'

# Greenhouse 侧没有强制 UA 要求，自报家门方便对方联系，与 remotive / ashby 同一姿态
GREENHOUSE_UA = 'FindJobs-Agent/greenhouse-source (+https://github.com/he-yufeng/FindJobs-Agent)'

# 默认公司集：已核在 Greenhouse 上的海外 AI/科技公司（cohere、openai、notion 等 404 已证不在）
DEFAULT_COMPANIES = ('anthropic', 'databricks', 'scaleai', 'figma', 'coinbase')

_BLOCK_TAG_RE = re.compile(
    r'</?(?:p|div|br|li|ul|ol|h[1-6]|tr|td|th|section|article|header|footer)[^>]*>',
    re.IGNORECASE,
)
_TAG_RE = re.compile(r'<[^>]+>')
_WS_RE = re.compile(r'\s+')


def clean_html(text: str) -> str:
    """把 Greenhouse 的 content 转成纯文本。

    content 是转义过的 HTML（&lt;p&gt;...&lt;/p&gt;）：先解一层得到真 HTML，
    块级标签换成空格、行内标签直接去掉，再解一层实体还原正文里的 &、<，
    最后把换行和连续空白压成单空格。
    """
    unescaped = html.unescape(text or '')
    spaced = _BLOCK_TAG_RE.sub(' ', unescaped)
    stripped = _TAG_RE.sub('', spaced)
    return _WS_RE.sub(' ', html.unescape(stripped)).strip()


class GreenhouseApiSource:
    """Greenhouse 招聘板源（免 key 公开 API，一公司一调用全量返回）。"""

    name = "greenhouse"

    def __init__(
        self,
        companies: Optional[List[str]] = None,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        self.companies = list(companies) if companies else list(DEFAULT_COMPANIES)
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max_retries
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': GREENHOUSE_UA})

    def _fetch_company(self, company: str) -> List[Dict[str, Any]]:
        url = GREENHOUSE_API_TEMPLATE.format(company=company)
        payload: Optional[Dict[str, Any]] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(
                    url, params={'content': 'true'}, timeout=self.timeout
                )
            except requests.RequestException as exc:
                logger.warning(
                    f"greenhouse {company} 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试"
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f"greenhouse: {company} 不在 Greenhouse 上（404），跳过")
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f"greenhouse {company} {resp.status_code}，第 {attempt}/{self.max_retries} 次重试"
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f"greenhouse {company} 返回 {resp.status_code}，不重试，跳过")
                return []
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f"greenhouse {company} 响应不是合法 JSON（{exc}），"
                    f"第 {attempt}/{self.max_retries} 次重试"
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            break
        if payload is None:
            logger.error(f"greenhouse {company} 重试耗尽，跳过")
            return []
        if not isinstance(payload, dict):
            logger.warning(f"greenhouse {company} 响应顶层不是对象，跳过")
            return []

        raw_jobs = payload.get('jobs')
        if not isinstance(raw_jobs, list):
            logger.warning(f"greenhouse {company} 响应缺少 jobs 数组，跳过")
            return []

        jobs: List[Dict[str, Any]] = []
        for raw in raw_jobs:
            if not isinstance(raw, dict):
                continue
            raw_id = raw.get('id')
            departments = raw.get('departments') or []
            category = ', '.join(
                d.get('name', '') for d in departments
                if isinstance(d, dict) and d.get('name')
            )
            location = raw.get('location')
            location_name = (
                (location.get('name') or '') if isinstance(location, dict) else ''
            )
            jobs.append(canonicalize({
                'company_name': raw.get('company_name') or company,
                'job_title': raw.get('title') or '',
                'job_id': f"GH_{raw_id}" if raw_id not in (None, '') else '',
                'category': category,
                'location': location_name,
                'job_type': '',
                'job_description': clean_html(raw.get('content')),
                'job_requirements': '',
                'apply_url': raw.get('absolute_url') or '',
                'source_url': url,
                'publication_date': raw.get('first_published') or '',
                'updated_at': raw.get('updated_at') or '',
            }))
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f"greenhouse 源: limit={self.limit}，跳过")
            return []
        jobs: List[Dict[str, Any]] = []
        fetched_companies = 0
        for company in self.companies:
            jobs.extend(self._fetch_company(company))
            fetched_companies += 1
            if len(jobs) >= self.limit:
                break
            time.sleep(self.request_interval)
        jobs = jobs[: self.limit]
        logger.info(
            f"greenhouse 源: {len(jobs)} 个岗位"
            f"（{fetched_companies}/{len(self.companies)} 家公司）"
        )
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Greenhouse 招聘板岗位源（免 API key）')
    parser.add_argument(
        '-c', '--companies', default='',
        help='Greenhouse 板 token，逗号分隔（默认 anthropic,databricks,scaleai,figma,coinbase）',
    )
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='greenhouse_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = GreenhouseApiSource(companies=_split(args.companies) or None, limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f"✅ {len(jobs)} 个岗位已保存到: {out}")


if __name__ == '__main__':
    main()
