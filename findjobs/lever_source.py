#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lever 招聘板岗位源适配器

Lever 的公开 Postings API 免 key，按公司 slug 一次调用返回当前发布岗位：
GET https://api.lever.co/v0/postings/{company}?mode=json

响应是岗位数组，字段包括 id、text、categories、descriptionPlain、
hostedUrl 和 applyUrl。这里归一到 pipeline 的岗位 schema；增量过滤交给
已见账本，limit 只在本进程截断，不伪造服务端分页。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

LEVER_API_TEMPLATE = 'https://api.lever.co/v0/postings/{company}'
LEVER_UA = 'FindJobs-Agent/lever-source (+https://github.com/he-yufeng/FindJobs-Agent)'

# 只读实测：palantir 有在招岗位；spotify、shieldai 是有效空板。
DEFAULT_COMPANIES = ('palantir', 'spotify', 'shieldai')

_WS_RE = re.compile(r'\s+')


def _plain_text(value: Any) -> str:
    """Lever 的 descriptionPlain 已是纯文本，只归一连续空白。"""
    return _WS_RE.sub(' ', value or '').strip()


def _created_at(value: Any) -> str:
    """Lever createdAt 是毫秒 epoch；保留无法识别时的原始字符串。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat().replace('+00:00', 'Z')
    if isinstance(value, str):
        try:
            return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).isoformat().replace('+00:00', 'Z')
        except ValueError:
            return value
    return ''


class LeverApiSource:
    """Lever 招聘板源（免 key 公开 Postings API，一公司一调用）。"""

    name = "lever"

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
        self.session.headers.update({'User-Agent': LEVER_UA})

    def _fetch_company(self, company: str) -> List[Dict[str, Any]]:
        url = LEVER_API_TEMPLATE.format(company=company)
        payload: Optional[List[Any]] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params={'mode': 'json'}, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f"lever {company} 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试")
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f"lever: {company} 不是有效 Lever 招聘板（404），跳过")
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f"lever {company} {resp.status_code}，第 {attempt}/{self.max_retries} 次重试")
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f"lever {company} 返回 {resp.status_code}，不重试，跳过")
                return []
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(f"lever {company} 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试")
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            break
        if payload is None:
            logger.error(f"lever {company} 重试耗尽，跳过")
            return []
        if not isinstance(payload, list):
            logger.warning(f"lever {company} 响应顶层不是岗位数组，跳过")
            return []

        jobs: List[Dict[str, Any]] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            raw_id = raw.get('id')
            categories = raw.get('categories') or {}
            if not isinstance(categories, dict):
                categories = {}
            locations = categories.get('allLocations') or []
            if not isinstance(locations, list):
                locations = []
            location = categories.get('location') or ', '.join(str(x) for x in locations if x)
            description = raw.get('descriptionPlain')
            if description:
                description = _plain_text(description)
            else:
                description = clean_html(
                    raw.get('description') or raw.get('descriptionBody') or raw.get('opening') or ''
                )
            jobs.append(canonicalize({
                'company_name': company,
                'job_title': raw.get('text') or '',
                'job_id': f"LV_{raw_id}" if raw_id not in (None, '') else '',
                'category': categories.get('team') or categories.get('department') or '',
                'location': location,
                'job_type': categories.get('commitment') or '',
                'job_description': description,
                'job_requirements': '',
                'apply_url': raw.get('applyUrl') or raw.get('hostedUrl') or '',
                'source_url': url,
                'publication_date': _created_at(raw.get('createdAt')),
                'updated_at': '',
                'workplace_type': raw.get('workplaceType') or '',
            }))
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f"lever 源: limit={self.limit}，跳过")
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
        logger.info(f"lever 源: {len(jobs)} 个岗位（{fetched_companies}/{len(self.companies)} 家公司）")
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Lever 招聘板岗位源（免 API key）')
    parser.add_argument(
        '-c', '--companies', default='',
        help='Lever 公司 slug，逗号分隔（默认 palantir,spotify,shieldai）',
    )
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='lever_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = LeverApiSource(companies=_split(args.companies) or None, limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f"✅ {len(jobs)} 个岗位已保存到: {out}")


if __name__ == '__main__':
    main()
