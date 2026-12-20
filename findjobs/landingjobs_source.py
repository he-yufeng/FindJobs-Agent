#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Landing.jobs 公开岗位源适配器

公开 JSON API 免 key：GET https://landing.jobs/api/v1/jobs，通过 limit
（单页最多 50 条）和 offset 分页。每条记录自带标题、HTML 职责描述、任职要求、
加分项、福利、地点、远程标记、岗位类型、标签、薪资区间、币种、发布日期、
过期日期和岗位链接，无需详情补齐。列表响应不包含公司名，适配器从
`/at/<company-slug>/...` 形式的岗位 URL 中提取公司 slug。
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
from urllib.parse import unquote, urlparse

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

LANDINGJOBS_API_URL = 'https://landing.jobs/api/v1/jobs'
LANDINGJOBS_UA = (
    'FindJobs-Agent/landingjobs-source (+https://github.com/he-yufeng/FindJobs-Agent)'
)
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
    if len(text) == 10:
        try:
            datetime.strptime(text, '%Y-%m-%d')
            return text
        except ValueError:
            return text
    try:
        return (
            datetime.fromisoformat(text.replace('Z', '+00:00'))
            .astimezone(timezone.utc)
            .isoformat()
            .replace('+00:00', 'Z')
        )
    except ValueError:
        return text


def _positive_number(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return ''
    if value <= 0:
        return ''
    return int(value) if float(value).is_integer() else value


def _company_slug(url: str) -> str:
    segments = [segment for segment in urlparse(url).path.split('/') if segment]
    if len(segments) >= 2 and segments[0] == 'at':
        return unquote(segments[1]).strip()
    return ''


def _location_text(raw: Dict[str, Any]) -> str:
    locations = raw.get('locations')
    if not isinstance(locations, list):
        return ''
    parts: List[str] = []
    for location in locations:
        if not isinstance(location, dict):
            continue
        city = _string(location.get('city'))
        country = _string(location.get('country_code'))
        text = f'{city}, {country}' if city and country else (city or country)
        if text and text not in parts:
            parts.append(text)
    return '; '.join(parts)


def _salary_fields(raw: Dict[str, Any]) -> tuple[str, Any, Any, str, str]:
    low = _positive_number(raw.get('gross_salary_low'))
    high = _positive_number(raw.get('gross_salary_high'))
    if low == '' and high == '':
        return '', '', '', '', ''
    if low != '' and high != '':
        amount = f'{low}-{high}'
    elif low != '':
        amount = f'{low}+'
    else:
        amount = f'up to {high}'
    currency = _string(raw.get('currency_code')).upper()
    salary = ' '.join(part for part in (currency, amount, 'year') if part)
    return salary, low, high, currency, 'year'


class LandingJobsApiSource:
    """Landing.jobs 公开岗位源（offset 分页 JSON，免 key）。"""

    name = 'landingjobs'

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
        self.session.headers.update({'User-Agent': LANDINGJOBS_UA})

    def _request_page(self, offset: int, page_size: int) -> Optional[List[Any]]:
        params: Dict[str, Any] = {'limit': page_size, 'offset': offset}
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(LANDINGJOBS_API_URL, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(
                    f'landingjobs 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'landingjobs 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'landingjobs 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'landingjobs 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, list):
                logger.warning('landingjobs 响应顶层不是数组，跳过')
                return None
            return payload
        logger.error('landingjobs 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        url = _string(raw.get('url'))
        slug = _company_slug(url)
        raw_id = raw.get('id')
        job_id = f'LJ_{raw_id}' if raw_id not in (None, '') else ''
        tags = _string_list(raw.get('tags'))
        salary, low, high, currency, period = _salary_fields(raw)
        remote = raw.get('remote') is True
        return canonicalize({
            'company_name': slug,
            'job_title': _string(raw.get('title')),
            'job_id': job_id,
            'category': ', '.join(tags),
            'location': _location_text(raw),
            'job_type': _string(raw.get('type')),
            'job_description': clean_html(_string(raw.get('role_description'))),
            'job_requirements': clean_html(_string(raw.get('main_requirements'))),
            'apply_url': url,
            'source_url': url or LANDINGJOBS_API_URL,
            'publication_date': _iso_time(raw.get('published_at')),
            'expiry_date': _iso_time(raw.get('expires_at')),
            'remote': remote,
            'workplace_type': 'remote' if remote else '',
            'tags': tags,
            'company_slug': slug,
            'salary': salary,
            'salary_min': low,
            'salary_max': high,
            'salary_currency': currency,
            'salary_period': period,
            'nice_to_have': clean_html(_string(raw.get('nice_to_have'))),
            'perks': clean_html(_string(raw.get('perks'))),
            'relocation_paid': raw.get('relocation_paid') is True,
            'created_at': _iso_time(raw.get('created_at')),
            'updated_at': _iso_time(raw.get('updated_at')),
            'published_at': _iso_time(raw.get('published_at')),
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'landingjobs 源: limit={self.limit}，跳过')
            return []
        page_size = max(1, min(self.page_size, self.limit))
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        offset = 0
        for _ in range(MAX_PAGES):
            rows = self._request_page(offset, page_size)
            if rows is None:
                break
            fresh = 0
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                raw_id = raw.get('id')
                if raw_id in (None, '') or not _string(raw.get('title')):
                    continue
                identity = str(raw_id)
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
                logger.warning('landingjobs 返回重复页，停止分页')
                break
            offset += len(rows)
            if len(rows) < page_size:
                break
            time.sleep(self.request_interval)
        else:
            logger.warning(f'landingjobs 超过 {MAX_PAGES} 页上限，停止分页')
        logger.info(f'landingjobs 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Landing.jobs 公开岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='landingjobs_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = LandingJobsApiSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
