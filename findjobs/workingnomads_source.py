#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Working Nomads 公开远程岗位源适配器

公开 JSON（免 key，单次返回当前远程岗位列表）：
GET https://www.workingnomads.com/api/exposed_jobs/
每条岗位自带公司、标题、HTML 描述、分类、地点、标签与发布时间，
申请链接指向 Working Nomads 的岗位跳转页，无需详情补齐。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

WORKINGNOMADS_API_URL = 'https://www.workingnomads.com/api/exposed_jobs/'
WORKINGNOMADS_UA = (
    'FindJobs-Agent/workingnomads-source (+https://github.com/he-yufeng/FindJobs-Agent)'
)


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def _split_tags(value: Any) -> List[str]:
    if not isinstance(value, str):
        return []
    tags: List[str] = []
    for part in value.split(','):
        text = part.strip()
        if text and text not in tags:
            tags.append(text)
    return tags


def _iso_time(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ''
    text = value.strip()
    try:
        return (
            datetime.fromisoformat(text.replace('Z', '+00:00'))
            .astimezone(timezone.utc)
            .isoformat()
            .replace('+00:00', 'Z')
        )
    except ValueError:
        return text


def _job_slug(url: str) -> str:
    base = url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
    return base.rsplit('/', 1)[-1].strip() if base else ''


class WorkingNomadsSource:
    """Working Nomads 公开远程岗位源（免 key JSON 列表）。"""

    name = 'workingnomads'

    def __init__(
        self,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': WORKINGNOMADS_UA})

    def _request_jobs(self) -> Optional[List[Any]]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(WORKINGNOMADS_API_URL, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(
                    f'workingnomads 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'workingnomads 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'workingnomads 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'workingnomads 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, list):
                logger.warning('workingnomads 响应顶层不是数组，跳过该源')
                return None
            return payload
        logger.error('workingnomads 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        url = _string(raw.get('url'))
        slug = _job_slug(url)
        tags = _split_tags(raw.get('tags'))
        category = _string(raw.get('category_name'))
        all_tags = tags + [category] if category and category not in tags else list(tags)
        return canonicalize({
            'company_name': _string(raw.get('company_name')),
            'job_title': _string(raw.get('title')),
            'job_id': f'WN_{slug}' if slug else '',
            'category': category,
            'location': _string(raw.get('location')),
            'job_type': '',
            'job_description': clean_html(_string(raw.get('description'))),
            'job_requirements': '',
            'apply_url': url,
            'source_url': url or WORKINGNOMADS_API_URL,
            'publication_date': _iso_time(raw.get('pub_date')),
            'expiry_date': '',
            'remote': True,
            'workplace_type': 'remote',
            'tags': all_tags,
            'skills': tags,
            'job_slug': slug,
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'workingnomads 源: limit={self.limit}，跳过')
            return []
        payload = self._request_jobs()
        if payload is None:
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        for raw in payload:
            if not isinstance(raw, dict) or not _string(raw.get('title')):
                continue
            url = _string(raw.get('url'))
            identity = url or f"{_string(raw.get('company_name'))}|{_string(raw.get('title'))}"
            if identity in seen_ids:
                continue
            seen_ids.add(identity)
            jobs.append(self._normalize(raw))
            if len(jobs) >= self.limit:
                break
        logger.info(f'workingnomads 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description='Working Nomads 公开远程岗位源（免 API key）'
    )
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='workingnomads_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = WorkingNomadsSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
