#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Breezy HR 公开招聘 JSON 源适配器

Breezy 招聘页公开的 JSON feed 免 key，按公司 subdomain 一次返回当前岗位列表：
GET https://{company}.breezy.hr/json

每条记录包含 id、name、url、published_date、type（{id,name}）、department、
location 与 locations（name、city、state、country、is_remote）、salary、
company（name、logo_url、friendly_id）。列表 feed 不提供岗位正文或任职要求，
这里只归一已有字段，不从部门或标题猜测描述。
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

from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

BREEZY_FEED_TEMPLATE = 'https://{company}.breezy.hr/json'
BREEZY_UA = 'FindJobs-Agent/breezy-source (+https://github.com/he-yufeng/FindJobs-Agent)'
# 2026-12-30 只读实测：lufco 30 条、simera-sense 15 条在招岗位。
DEFAULT_COMPANIES = ('lufco', 'simera-sense')
_SLUG_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$')


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def _iso_time(value: Any) -> str:
    """Normalize Breezy ISO timestamps to UTC with a trailing Z when possible."""
    text = _string(value)
    if not text:
        return ''
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        return text
    return parsed.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _location_name(location: Any) -> str:
    if isinstance(location, str):
        return location.strip()
    if not isinstance(location, dict):
        return ''
    name = _string(location.get('name'))
    if name:
        return name
    parts = [_string(location.get('city'))]
    state = location.get('state')
    if isinstance(state, dict):
        parts.append(_string(state.get('name')))
    country = location.get('country')
    if isinstance(country, dict):
        parts.append(_string(country.get('name')))
    return ', '.join(part for part in parts if part)


def _locations(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = data.get('locations')
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    single = data.get('location')
    return [single] if isinstance(single, dict) else []


def _location(data: Dict[str, Any]) -> str:
    names: List[str] = []
    for item in _locations(data):
        name = _location_name(item)
        if name and name not in names:
            names.append(name)
    if not names:
        name = _location_name(data.get('location'))
        if name:
            names.append(name)
    return ', '.join(names)


def _is_remote(data: Dict[str, Any]) -> bool:
    locations = _locations(data)
    flags = [bool(item.get('is_remote')) for item in locations if 'is_remote' in item]
    return bool(flags) and all(flags)


def _job_type(value: Any) -> str:
    if isinstance(value, dict):
        return _string(value.get('name')) or _string(value.get('id'))
    return _string(value)


def _category(value: Any) -> str:
    if isinstance(value, dict):
        return _string(value.get('name'))
    if isinstance(value, list):
        return ', '.join(
            _string(item.get('name')) if isinstance(item, dict) else _string(item)
            for item in value
            if (_string(item.get('name')) if isinstance(item, dict) else _string(item))
        )
    return _string(value)


def _normalize(
    posting: Any,
    company: str,
    feed_url: str,
) -> Optional[Dict[str, Any]]:
    if not isinstance(posting, dict):
        return None
    title = _string(posting.get('name'))
    if not title:
        return None
    raw_id = _string(posting.get('id'))
    company_obj = posting.get('company')
    company_obj = company_obj if isinstance(company_obj, dict) else {}
    url = _string(posting.get('url'))
    remote = _is_remote(posting)
    return canonicalize({
        'company_name': _string(company_obj.get('name')) or company,
        'job_title': title,
        'job_id': f'BREEZY_{raw_id}' if raw_id else '',
        'category': _category(posting.get('department')),
        'location': _location(posting),
        'job_type': _job_type(posting.get('type')),
        'job_description': '',
        'job_requirements': '',
        'apply_url': url,
        'source_url': url or feed_url,
        'publication_date': _iso_time(posting.get('published_date')),
        'salary': _string(posting.get('salary')),
        'remote': remote,
        'workplace_type': 'remote' if remote else '',
        'company_slug': _string(company_obj.get('friendly_id')) or company,
        'company_logo': _string(company_obj.get('logo_url')),
    })


class BreezyApiSource:
    """Breezy HR 公开招聘 JSON 源（免 key，一公司一调用）。"""

    name = 'breezy'

    def __init__(
        self,
        companies: Optional[List[str]] = None,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        raw_companies = list(companies) if companies else list(DEFAULT_COMPANIES)
        self.companies: List[str] = []
        for raw in raw_companies:
            slug = _string(raw).lower()
            if not slug:
                continue
            if not _SLUG_RE.fullmatch(slug):
                logger.warning(f'breezy: 忽略无效公司 subdomain: {raw}')
                continue
            if slug not in self.companies:
                self.companies.append(slug)
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': BREEZY_UA})

    def _fetch_company(self, company: str) -> List[Dict[str, Any]]:
        url = BREEZY_FEED_TEMPLATE.format(company=company)
        payload: Any = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(
                    f'breezy {company} 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f'breezy: {company} 不是有效 Breezy 招聘板（404），跳过')
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'breezy {company} 返回 {resp.status_code}，'
                    f'第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'breezy {company} 返回 {resp.status_code}，不重试，跳过')
                return []
            try:
                # Parse bytes so a shared response or non-UTF-8 default cannot
                # turn readable text into mojibake.
                payload = json.loads(resp.content.decode('utf-8-sig'))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                logger.warning(
                    f'breezy {company} 响应不是合法 JSON（{exc}），'
                    f'第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            break
        if payload is None:
            logger.error(f'breezy {company} 重试耗尽，跳过')
            return []
        if not isinstance(payload, list):
            logger.warning(f'breezy {company} 响应顶层不是数组，跳过')
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        for posting in payload:
            if not isinstance(posting, dict):
                continue
            raw_id = _string(posting.get('id'))
            title = _string(posting.get('name'))
            identity = raw_id or f'{title}|{_location(posting)}'
            if identity in seen_ids:
                continue
            seen_ids.add(identity)
            job = _normalize(posting, company, url)
            if job is not None:
                jobs.append(job)
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'breezy 源: limit={self.limit}，跳过')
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
            f'breezy 源: {len(jobs)} 个岗位（{fetched_companies}/{len(self.companies)} 家公司）'
        )
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Breezy HR 招聘板岗位源（免 API key）')
    parser.add_argument(
        '-c', '--companies', default='',
        help='Breezy HR 公司 subdomain，逗号分隔（默认 lufco,simera-sense）',
    )
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='breezy_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = BreezyApiSource(companies=_split(args.companies) or None, limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
