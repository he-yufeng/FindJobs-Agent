#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Workable 公开招聘岗位源适配器

Workable 的公开职位搜索 API 免 key，按关键词、地点和工作方式筛选：
GET https://jobs.workable.com/api/v1/jobs?query=...&location=...&workplace=...

每页最多 20 条，响应带 nextPageToken 作为下一页的游标；每行已含公司、
标题、HTML 描述/要求/福利、地点、工作方式（remote/hybrid/on_site）、
employmentType、发布时间与规范岗位 URL，无需详情补齐。这里归一到
pipeline 的岗位 schema，缺少的字段留空，不猜。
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

WORKABLE_JOBS_URL = 'https://jobs.workable.com/api/v1/jobs'
WORKABLE_UA = 'FindJobs-Agent/workable-source (+https://github.com/he-yufeng/FindJobs-Agent)'
WORKABLE_PAGE_SIZE = 20
WORKABLE_WORKPLACES = ('remote', 'hybrid', 'on_site')


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def _iso_time(value: Any) -> str:
    text = _string(value)
    if not text:
        return ''
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _company(raw: Dict[str, Any]) -> Dict[str, str]:
    company = raw.get('company')
    if not isinstance(company, dict):
        return {'name': '', 'website': '', 'logo': '', 'id': ''}
    return {
        'name': _string(company.get('title')) or _string(company.get('name')),
        'website': _string(company.get('website')),
        'logo': _string(company.get('image')),
        'id': _string(company.get('id')),
    }


def _location(raw: Dict[str, Any]) -> str:
    locations = raw.get('locations')
    if isinstance(locations, list):
        parts = []
        for item in locations:
            text = _string(item)
            if text and text not in parts:
                parts.append(text)
        if parts:
            return ', '.join(parts)
    location = raw.get('location')
    if isinstance(location, dict):
        parts = []
        for key in ('city', 'subregion', 'countryName'):
            text = _string(location.get(key))
            if text and text not in parts:
                parts.append(text)
        if parts:
            return ', '.join(parts)
    return ''


def _workplace(raw: Dict[str, Any]) -> str:
    value = _string(raw.get('workplace')).lower().replace('-', '_').replace(' ', '_')
    if value in WORKABLE_WORKPLACES:
        return value
    return ''


def _plain(value: Any) -> str:
    return clean_html(value) if isinstance(value, str) and value.strip() else ''


class WorkableSource:
    """Workable 公开招聘岗位源（免 key，翻页 nextPageToken）。"""

    name = 'workable'

    def __init__(
        self,
        query: str = '',
        location: str = '',
        workplace: str = '',
        limit: int = 100,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        self.query = query.strip()
        self.location = location.strip()
        self.workplace = workplace.strip().lower().replace('-', '_').replace(' ', '_')
        if self.workplace and self.workplace not in WORKABLE_WORKPLACES:
            raise ValueError(f'workplace must be one of {", ".join(WORKABLE_WORKPLACES)}')
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': WORKABLE_UA})

    def _params(self, limit: int, cursor: str) -> Dict[str, Any]:
        params: Dict[str, Any] = {'limit': limit}
        if self.query:
            params['query'] = self.query
        if self.location:
            params['location'] = self.location
        if self.workplace:
            params['workplace'] = self.workplace
        if cursor:
            params['nextPageToken'] = cursor
        return params

    def _get_page(self, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(WORKABLE_JOBS_URL, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f'workable 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'workable 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'workable 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'workable 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, dict):
                logger.warning('workable 响应顶层不是对象，跳过该源')
                return None
            return payload
        logger.error('workable 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        company = _company(raw)
        title = _string(raw.get('title'))
        raw_id = raw.get('id')
        identity = _string(raw_id) if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else ''
        url = _string(raw.get('url'))
        workplace = _workplace(raw)
        description = _plain(raw.get('description'))
        requirements = _plain(raw.get('requirementsSection'))
        benefits = _plain(raw.get('benefitsSection'))
        if benefits:
            description = f'{description}\n\n{benefits}'.strip() if description else benefits
        return canonicalize({
            'company_name': company['name'],
            'job_title': title,
            'job_id': f'WORKABLE_{identity}' if identity else '',
            'category': '',
            'location': _location(raw),
            'job_type': _string(raw.get('employmentType')),
            'job_description': description,
            'job_requirements': requirements,
            'apply_url': url,
            'source_url': url or WORKABLE_JOBS_URL,
            'publication_date': _iso_time(raw.get('created')),
            'updated_at': _iso_time(raw.get('updated')),
            'remote': workplace == 'remote',
            'workplace_type': workplace,
            'company_logo': company['logo'],
            'company_url': company['website'],
            'language': _string(raw.get('language')),
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'workable 源: limit={self.limit}，跳过')
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        cursor = ''
        seen_cursors: set = set()
        while len(jobs) < self.limit:
            page_size = min(WORKABLE_PAGE_SIZE, self.limit - len(jobs))
            payload = self._get_page(self._params(page_size, cursor))
            if payload is None:
                break
            rows = payload.get('jobs')
            if not isinstance(rows, list):
                logger.warning('workable 响应缺少 jobs 数组，跳过该源')
                break
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                title = _string(raw.get('title'))
                if not title:
                    continue
                raw_id = raw.get('id')
                identity = _string(raw_id) if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else ''
                key = identity or f'{title}|{_location(raw)}|{_string(raw.get("url"))}'
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                jobs.append(self._normalize(raw))
                if len(jobs) >= self.limit:
                    break
            if len(jobs) >= self.limit:
                break
            next_cursor = payload.get('nextPageToken')
            if not isinstance(next_cursor, str) or not next_cursor:
                break
            if next_cursor in seen_cursors:
                logger.warning('workable nextPageToken 重复，停止翻页')
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        logger.info(f'workable 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Workable 公开招聘岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=100, help='最大岗位数')
    parser.add_argument('-q', '--query', default='', help='关键词筛选')
    parser.add_argument('--location', default='', help='地点筛选')
    parser.add_argument('--workplace', choices=WORKABLE_WORKPLACES, default='', help='工作方式筛选')
    parser.add_argument('-f', '--file', default='workable_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = WorkableSource(
        query=args.query,
        location=args.location,
        workplace=args.workplace,
        limit=args.max,
    )
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
