#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Recruitee 招聘板岗位源适配器

Recruitee 的公开 offers API 免 key，按公司 subdomain 一次调用返回当前发布岗位：
GET https://{company}.recruitee.com/api/offers/

响应是 {"offers": [...]} 对象，字段包括 id、title、department、location、
description/requirements（HTML）、careers_url、careers_apply_url、published_at、
employment_type_code、remote/hybrid/on_site、salary、tags 等。这里归一到
pipeline 的岗位 schema；limit 只在本进程截断，不伪造服务端分页。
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

RECRUITEE_API_TEMPLATE = 'https://{company}.recruitee.com/api/offers/'
RECRUITEE_UA = 'FindJobs-Agent/recruitee-source (+https://github.com/he-yufeng/FindJobs-Agent)'

# 2026-12-23 只读实测：bunq 有在招岗位，personio、peak 是有效板（peak 为空板）。
DEFAULT_COMPANIES = ('bunq', 'personio', 'peak')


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


def _positive_number(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return ''
    if value <= 0:
        return ''
    return int(value) if float(value).is_integer() else value


def _iso_time(value: Any) -> str:
    """Recruitee 时间形如 '2026-12-15 10:26:39 UTC'；无法识别时保留原串。"""
    text = _string(value)
    if not text:
        return ''
    try:
        return (
            datetime.strptime(text, '%Y-%m-%d %H:%M:%S UTC')
            .replace(tzinfo=timezone.utc)
            .isoformat()
            .replace('+00:00', 'Z')
        )
    except ValueError:
        return text


def _salary(raw: Dict[str, Any]) -> tuple[str, Any, Any, str, str]:
    salary = raw.get('salary')
    if not isinstance(salary, dict):
        return '', '', '', '', ''
    low = _positive_number(salary.get('min'))
    high = _positive_number(salary.get('max'))
    currency = _string(salary.get('currency'))
    period = _string(salary.get('period'))
    if low == '' and high == '':
        return '', '', '', '', ''
    if low != '' and high != '':
        amount = f'{low}-{high}'
    elif low != '':
        amount = f'{low}+'
    else:
        amount = f'up to {high}'
    text = ' '.join(part for part in (currency, amount, period) if part)
    return text, low, high, currency, period


def _workplace_type(raw: Dict[str, Any]) -> str:
    if raw.get('remote') is True:
        return 'remote'
    if raw.get('hybrid') is True:
        return 'hybrid'
    if raw.get('on_site') is True:
        return 'on_site'
    return ''


def _location(raw: Dict[str, Any]) -> str:
    location = _string(raw.get('location'))
    if location:
        return location
    parts = []
    for key in ('city', 'state_name', 'country'):
        value = _string(raw.get(key))
        if value and value not in parts:
            parts.append(value)
    return ', '.join(parts)


class RecruiteeApiSource:
    """Recruitee 招聘板源（免 key 公开 offers JSON，一公司一调用）。"""

    name = 'recruitee'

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
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': RECRUITEE_UA})

    def _fetch_company(self, company: str) -> List[Dict[str, Any]]:
        url = RECRUITEE_API_TEMPLATE.format(company=company)
        payload: Optional[Dict[str, Any]] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f'recruitee {company} 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f'recruitee: {company} 不是有效 Recruitee 招聘板（404），跳过')
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'recruitee {company} {resp.status_code}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'recruitee {company} 返回 {resp.status_code}，不重试，跳过')
                return []
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(f'recruitee {company} 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            break
        if payload is None:
            logger.error(f'recruitee {company} 重试耗尽，跳过')
            return []
        if not isinstance(payload, dict):
            logger.warning(f'recruitee {company} 响应顶层不是对象，跳过')
            return []
        offers = payload.get('offers')
        if not isinstance(offers, list):
            logger.warning(f'recruitee {company} 响应缺少 offers 数组，跳过')
            return []

        jobs: List[Dict[str, Any]] = []
        for raw in offers:
            if not isinstance(raw, dict):
                continue
            status = _string(raw.get('status'))
            if status and status != 'published':
                continue
            title = _string(raw.get('title'))
            if not title:
                continue
            raw_id = raw.get('id')
            salary_text, low, high, currency, period = _salary(raw)
            careers_url = _string(raw.get('careers_url'))
            careers_apply_url = _string(raw.get('careers_apply_url'))
            jobs.append(canonicalize({
                'company_name': _string(raw.get('company_name')) or company,
                'job_title': title,
                'job_id': f'RECRUITEE_{raw_id}' if raw_id not in (None, '') else '',
                'category': _string(raw.get('department')),
                'location': _location(raw),
                'job_type': _string(raw.get('employment_type_code')),
                'job_description': clean_html(_string(raw.get('description'))),
                'job_requirements': clean_html(_string(raw.get('requirements'))),
                'apply_url': careers_apply_url or careers_url,
                'source_url': careers_url or url,
                'publication_date': _iso_time(raw.get('published_at')),
                'updated_at': _iso_time(raw.get('updated_at')),
                'expiry_date': _iso_time(raw.get('close_at')),
                'workplace_type': _workplace_type(raw),
                'tags': _string_list(raw.get('tags')),
                'seniority': _string(raw.get('experience_code')),
                'salary': salary_text,
                'salary_min': low,
                'salary_max': high,
                'salary_currency': currency if salary_text else '',
                'salary_period': period if salary_text else '',
                'company_slug': company,
                'job_slug': _string(raw.get('slug')),
            }))
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'recruitee 源: limit={self.limit}，跳过')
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
        logger.info(f'recruitee 源: {len(jobs)} 个岗位（{fetched_companies}/{len(self.companies)} 家公司）')
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Recruitee 招聘板岗位源（免 API key）')
    parser.add_argument(
        '-c', '--companies', default='',
        help='Recruitee 公司 subdomain，逗号分隔（默认 bunq,personio,peak）',
    )
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='recruitee_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = RecruiteeApiSource(companies=_split(args.companies) or None, limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
