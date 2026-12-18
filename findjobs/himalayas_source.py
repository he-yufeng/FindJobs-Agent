#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Himalayas 公开远程岗位源适配器

公开 JSON API 免 key，用 cursor 分页，每页最多 20 条：
GET https://himalayas.app/jobs/api?limit=20
下一页把响应里的 nextCursor 原样作为 cursor 参数传回；offset 分页也
存在，但 cursor 能避免列表变动时的重复与漏项。每条记录自带公司、
标题、HTML 描述、薪资范围、地点/时区限制、分类、资历、发布日期、
申请链接和规范 guid，无需再抓详情页。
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

HIMALAYAS_API_URL = 'https://himalayas.app/jobs/api'
HIMALAYAS_UA = 'FindJobs-Agent/himalayas-source (+https://github.com/he-yufeng/FindJobs-Agent)'
MAX_PAGE_SIZE = 20
MAX_PAGES = 200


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


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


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


def _number(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ''
    return int(value) if float(value).is_integer() else value


def _salary_text(raw: Dict[str, Any]) -> str:
    min_salary = _number(raw.get('minSalary'))
    max_salary = _number(raw.get('maxSalary'))
    if min_salary == '' and max_salary == '':
        return ''
    if min_salary != '' and max_salary != '':
        amount = f'{min_salary}-{max_salary}'
    elif min_salary != '':
        amount = f'{min_salary}+'
    else:
        amount = f'up to {max_salary}'
    return ' '.join(
        part for part in (_string(raw.get('currency')), amount, _string(raw.get('salaryPeriod'))) if part
    )


def _job_identity(raw: Dict[str, Any]) -> str:
    identity = raw.get('guid') or raw.get('applicationLink')
    if identity not in (None, ''):
        return str(identity)
    return json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)


class HimalayasApiSource:
    """Himalayas 公开远程岗位源（cursor 分页 JSON，免 key）。"""

    name = 'himalayas'

    def __init__(
        self,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        page_size: int = MAX_PAGE_SIZE,
        session: Optional[requests.Session] = None,
    ):
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.page_size = max(1, min(page_size, MAX_PAGE_SIZE))
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': HIMALAYAS_UA})

    def _request_page(self, cursor: Optional[str], page_size: int) -> Optional[Dict[str, Any]]:
        params: Dict[str, Any] = {'limit': page_size}
        if cursor is not None:
            params['cursor'] = cursor
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(HIMALAYAS_API_URL, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f'himalayas 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'himalayas 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'himalayas 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'himalayas 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, dict):
                logger.warning('himalayas 响应顶层不是对象，跳过')
                return None
            return payload
        logger.error('himalayas 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        guid = _string(raw.get('guid'))
        application_url = _string(raw.get('applicationLink'))
        source_url = guid or application_url or HIMALAYAS_API_URL
        slug = guid.rstrip('/').rsplit('/', 1)[-1] if guid else ''
        job_id = f'HM_{slug}' if slug else ''
        categories = _string_list(raw.get('categories'))
        parent_categories = _string_list(raw.get('parentCategories'))
        seniority = _string_list(raw.get('seniority'))
        location_restrictions = _string_list(raw.get('locationRestrictions'))
        timezone_restrictions = [
            _number(item)
            for item in raw.get('timezoneRestrictions', [])
            if not isinstance(item, bool) and isinstance(item, (int, float))
        ] if isinstance(raw.get('timezoneRestrictions'), list) else []
        return canonicalize({
            'company_name': _string(raw.get('companyName')),
            'job_title': _string(raw.get('title')),
            'job_id': job_id,
            'category': ', '.join(parent_categories or categories),
            'location': ', '.join(location_restrictions),
            'job_type': _string(raw.get('employmentType')),
            'job_description': clean_html(_string(raw.get('description'))),
            'job_requirements': '',
            'apply_url': application_url,
            'source_url': source_url,
            'publication_date': _iso_time(raw.get('pubDate')),
            'remote': True,
            'workplace_type': 'remote',
            'tags': categories + [item for item in parent_categories if item not in categories],
            'categories': categories,
            'parent_categories': parent_categories,
            'seniority': seniority,
            'location_restrictions': location_restrictions,
            'timezone_restrictions': timezone_restrictions,
            'salary': _salary_text(raw),
            'salary_min': _number(raw.get('minSalary')),
            'salary_max': _number(raw.get('maxSalary')),
            'salary_currency': _string(raw.get('currency')),
            'salary_period': _string(raw.get('salaryPeriod')),
            'expiry_date': _iso_time(raw.get('expiryDate')),
            'company_slug': _string(raw.get('companySlug')),
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'himalayas 源: limit={self.limit}，跳过')
            return []
        page_size = max(1, min(self.page_size, self.limit))
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        seen_cursors: set = set()
        cursor: Optional[str] = None
        for _ in range(MAX_PAGES):
            payload = self._request_page(cursor, page_size)
            if payload is None:
                break
            rows = payload.get('jobs')
            if not isinstance(rows, list):
                logger.warning('himalayas 响应缺少 jobs 数组，停止分页')
                break
            fresh = 0
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                identity = _job_identity(raw)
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
                logger.warning('himalayas 返回重复页，停止分页')
                break
            next_cursor = payload.get('nextCursor')
            if next_cursor in (None, ''):
                break
            if not isinstance(next_cursor, str):
                logger.warning('himalayas nextCursor 不是字符串，停止分页')
                break
            if next_cursor in seen_cursors:
                logger.warning('himalayas 返回重复 nextCursor，停止分页')
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            time.sleep(self.request_interval)
        else:
            logger.warning(f'himalayas 超过 {MAX_PAGES} 页上限，停止分页')
        logger.info(f'himalayas 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Himalayas 公开远程岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='himalayas_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = HimalayasApiSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
