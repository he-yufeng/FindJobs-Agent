#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jobicy 公开远程岗位源适配器

公开 JSON API 免 key：GET https://jobicy.com/api/jobs，按 count 和 cursor
分页。每条岗位自带公司、标题、HTML 描述、行业、岗位类型、职级、地点、
薪资范围与周期、发布日期和过期日期、Jobicy 岗位链接，无需详情补齐。
按 Jobicy API 的 friendly notice 保留 source_url/apply_url 指向岗位原链接，
并在文案中明确署名 Jobicy。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

JOBICY_API_URL = 'https://jobicy.com/api/jobs'
JOBICY_UA = 'FindJobs-Agent/jobicy-source (+https://github.com/he-yufeng/FindJobs-Agent)'
MAX_PAGE_SIZE = 50
MAX_PAGES = 200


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


def _iso_time(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ''
    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    except ValueError:
        return text


def _positive_number(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return ''
    if value <= 0:
        return ''
    return int(value) if float(value).is_integer() else value


def _salary_text(raw: Dict[str, Any]) -> str:
    min_salary = _positive_number(raw.get('salaryMin'))
    max_salary = _positive_number(raw.get('salaryMax'))
    if min_salary == '' and max_salary == '':
        return ''
    if min_salary != '' and max_salary != '':
        amount = f'{min_salary}-{max_salary}'
    elif min_salary != '':
        amount = f'{min_salary}+'
    else:
        amount = f'up to {max_salary}'
    return ' '.join(
        part for part in (_string(raw.get('salaryCurrency')), amount, _string(raw.get('salaryPeriod'))) if part
    )


def _job_identity(raw: Dict[str, Any]) -> str:
    identity = raw.get('id')
    if identity not in (None, ''):
        return str(identity)
    url = _string(raw.get('url'))
    if url:
        return url
    return json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)


class JobicyApiSource:
    """Jobicy 公开远程岗位源（cursor 分页 JSON，免 key）。"""

    name = 'jobicy'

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
        self.session.headers.update({'User-Agent': JOBICY_UA})

    def _request_page(self, cursor: Optional[str], page_size: int) -> Optional[Dict[str, Any]]:
        params: Dict[str, Any] = {'count': page_size}
        if cursor is not None:
            params['cursor'] = cursor
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(JOBICY_API_URL, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f'jobicy 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'jobicy 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'jobicy 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'jobicy 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, dict):
                logger.warning('jobicy 响应顶层不是对象，跳过')
                return None
            if payload.get('success') is False:
                logger.warning('jobicy 响应标记 success=false，跳过该源')
                return None
            return payload
        logger.error('jobicy 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        url = _string(raw.get('url'))
        raw_id = raw.get('id')
        job_id = f'JOBICY_{raw_id}' if raw_id not in (None, '') else ''
        job_industry = _string_list(raw.get('jobIndustry'))
        job_types = _string_list(raw.get('jobType'))
        job_type_slugs = _string_list(raw.get('jobTypeSlugs'))
        job_level_slugs = _string_list(raw.get('jobLevelSlugs'))
        salary = _salary_text(raw)
        return canonicalize({
            'company_name': _string(raw.get('companyName')),
            'job_title': _string(raw.get('jobTitle')),
            'job_id': job_id,
            'category': ', '.join(job_industry),
            'location': _string(raw.get('jobGeo')),
            'job_type': ', '.join(job_types),
            'job_description': clean_html(_string(raw.get('jobDescription'))),
            'job_requirements': '',
            'apply_url': url,
            'source_url': url or JOBICY_API_URL,
            'publication_date': _iso_time(raw.get('pubDate')),
            'expiry_date': _iso_time(raw.get('expiryDate')),
            'remote': True,
            'workplace_type': 'remote',
            'tags': job_industry + [item for item in job_types if item not in job_industry],
            'job_types': job_types,
            'job_type_slugs': job_type_slugs,
            'job_level_slugs': job_level_slugs,
            'seniority': _string(raw.get('jobLevel')),
            'salary': salary,
            'salary_min': _positive_number(raw.get('salaryMin')),
            'salary_max': _positive_number(raw.get('salaryMax')),
            'salary_currency': _string(raw.get('salaryCurrency')) if salary else '',
            'salary_period': _string(raw.get('salaryPeriod')) if salary else '',
            'company_slug': _string(raw.get('companySlug')),
            'job_slug': _string(raw.get('jobSlug')),
            'company_logo': _string(raw.get('companyLogo')),
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'jobicy 源: limit={self.limit}，跳过')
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
                logger.warning('jobicy 响应缺少 jobs 数组，停止分页')
                break
            fresh = 0
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                if raw.get('id') in (None, '') or not _string(raw.get('jobTitle')):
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
                logger.warning('jobicy 返回重复页，停止分页')
                break
            if payload.get('hasMore') is False:
                break
            next_cursor = payload.get('nextCursor')
            if next_cursor in (None, ''):
                break
            if not isinstance(next_cursor, str):
                logger.warning('jobicy nextCursor 不是字符串，停止分页')
                break
            if next_cursor in seen_cursors:
                logger.warning('jobicy 返回重复 nextCursor，停止分页')
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            time.sleep(self.request_interval)
        else:
            logger.warning(f'jobicy 超过 {MAX_PAGES} 页上限，停止分页')
        logger.info(f'jobicy 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Jobicy 公开远程岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='jobicy_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = JobicyApiSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
