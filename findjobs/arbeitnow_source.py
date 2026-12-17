#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Arbeitnow 公开岗位源适配器

公开 JSON API 免 key，按 page 参数分页，每页最多 300 条：
GET https://www.arbeitnow.com/api/job-board-api?page=1

响应 data 中自带公司、标题、HTML 描述、地点、标签、岗位类型、
远程标记、申请链接和创建时间；links.next 指向下一页。详情已随列表
返回，不需要再抓网页，归一到 pipeline 的统一岗位 schema。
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

ARBEITNOW_API_URL = 'https://www.arbeitnow.com/api/job-board-api'
ARBEITNOW_UA = 'FindJobs-Agent/arbeitnow-source (+https://github.com/he-yufeng/FindJobs-Agent)'


def _iso_time(value: Any) -> str:
    """Convert a Unix-seconds timestamp to ISO-8601 UTC when possible."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat().replace('+00:00', 'Z')
        except (OverflowError, OSError, ValueError):
            return str(value)
    if isinstance(value, str):
        try:
            return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat().replace('+00:00', 'Z')
        except (OverflowError, OSError, ValueError):
            return value
    return ''


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    items: List[str] = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
            if text and text not in items:
                items.append(text)
    return items


def _remote_flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ('true', '1', 'yes')
    return value is True


class ArbeitnowApiSource:
    """Arbeitnow 公开岗位源（page 分页 JSON，免 key）。"""

    name = 'arbeitnow'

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
        self.session.headers.update({'User-Agent': ARBEITNOW_UA})

    def _request_page(self, page_no: int) -> Optional[Dict[str, Any]]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(
                    ARBEITNOW_API_URL,
                    params={'page': page_no},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                logger.warning(f'arbeitnow 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'arbeitnow 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'arbeitnow 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'arbeitnow 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, dict):
                logger.warning('arbeitnow 响应顶层不是对象，跳过')
                return None
            return payload
        logger.error('arbeitnow 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        slug = raw.get('slug')
        job_id = f'AN_{slug}' if slug not in (None, '') else ''
        tags = _string_list(raw.get('tags'))
        job_types = _string_list(raw.get('job_types'))
        company = raw.get('company_name')
        title = raw.get('title')
        location = raw.get('location')
        url = raw.get('url')
        description = raw.get('description')
        remote = _remote_flag(raw.get('remote'))
        return canonicalize({
            'company_name': company if isinstance(company, str) else '',
            'job_title': title if isinstance(title, str) else '',
            'job_id': job_id,
            'category': ', '.join(tags),
            'location': location if isinstance(location, str) else '',
            'job_type': ', '.join(job_types),
            'job_description': clean_html(description if isinstance(description, str) else ''),
            'job_requirements': '',
            'apply_url': url if isinstance(url, str) else '',
            'source_url': url if isinstance(url, str) and url else ARBEITNOW_API_URL,
            'publication_date': _iso_time(raw.get('created_at')),
            'remote': remote,
            'tags': tags,
            'job_types': job_types,
            'workplace_type': 'remote' if remote else '',
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'arbeitnow 源: limit={self.limit}，跳过')
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        page_no = 1
        while len(jobs) < self.limit:
            payload = self._request_page(page_no)
            if payload is None:
                break
            rows = payload.get('data')
            if not isinstance(rows, list):
                logger.warning('arbeitnow 响应缺少 data 数组，停止分页')
                break
            fresh = 0
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                identity = raw.get('slug') or raw.get('url')
                if identity in (None, ''):
                    identity = json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)
                identity = str(identity)
                if identity in seen_ids:
                    continue
                seen_ids.add(identity)
                jobs.append(self._normalize(raw))
                fresh += 1
                if len(jobs) >= self.limit:
                    break
            if len(jobs) >= self.limit:
                break
            if not rows:
                break
            if fresh == 0:
                logger.warning('arbeitnow 返回重复页，停止分页')
                break
            links = payload.get('links')
            next_link = links.get('next') if isinstance(links, dict) else None
            if not next_link:
                break
            page_no += 1
            time.sleep(self.request_interval)
        logger.info(f'arbeitnow 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Arbeitnow 公开岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='arbeitnow_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = ArbeitnowApiSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
