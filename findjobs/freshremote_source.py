#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FreshRemoteRoles 公开招聘 API 源适配器

FreshRemoteRoles 的公开 API 免 key，收录的都是确认全远程的岗位。列表接口
GET /api/v1/jobs?include=description 内联纯文本 JD；分页必须原样跟随响应里的
next（短页很常见），JD 超过单段上限时按 next_description 继续拼接，全部段落
和分页完成后再返回。岗位链接使用 API 返回的 url 作为 source_url。
文档: https://freshremoteroles.com/developers/api
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, urljoin, urlparse

import requests

from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

FRESHREMOTE_BASE_URL = 'https://freshremoteroles.com'
FRESHREMOTE_UA = (
    'FindJobs-Agent/1.37.0 (+https://github.com/he-yufeng/FindJobs-Agent)'
)
FRESHREMOTE_MAX_PAGES = 500
FRESHREMOTE_MAX_DESCRIPTION_PARTS = 64


class FreshRemoteRolesError(Exception):
    """FreshRemoteRoles 请求或响应格式错误。"""


class FreshRemoteRolesCatalogChanged(FreshRemoteRolesError):
    """分页期间 catalog snapshot 变化（HTTP 409 或 snapshot 不一致）。"""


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
        return text
    return parsed.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _labels(items: Any) -> List[str]:
    labels: List[str] = []
    if not isinstance(items, list):
        return labels
    for item in items:
        if isinstance(item, dict):
            label = _string(item.get('label')) or _string(item.get('code'))
        else:
            label = _string(item)
        if label and label not in labels:
            labels.append(label)
    return labels


def _salary_text(salary: Any) -> str:
    if isinstance(salary, str):
        return salary.strip()
    if not isinstance(salary, dict):
        return ''
    label = _string(salary.get('label'))
    if label:
        return label
    parts: List[str] = []
    ranges = salary.get('ranges')
    if not isinstance(ranges, list):
        return ''
    for item in ranges:
        if not isinstance(item, dict):
            continue
        currency = _string(item.get('currency'))
        low = item.get('min')
        high = item.get('max')
        interval = _string(item.get('interval'))
        bounds = ''
        if low is not None and high is not None:
            bounds = f'{low}-{high}'
        elif low is not None:
            bounds = f'{low}+'
        elif high is not None:
            bounds = f'up to {high}'
        else:
            continue
        text = ' '.join(part for part in (currency, bounds) if part)
        if interval:
            text = f'{text}/{interval}'
        parts.append(text)
    return '; '.join(parts)


def _location(raw: Dict[str, Any]) -> str:
    location = _string(raw.get('location'))
    if location:
        return location
    places = [str(place) for place in (raw.get('countries') or []) if _string(place)]
    places += [str(place) for place in (raw.get('regions') or []) if _string(place)]
    if places:
        return ', '.join(dict.fromkeys(places))
    return 'Worldwide' if raw.get('worldwide') else ''


def _normalize(
    raw: Dict[str, Any],
    description: str,
    source_url: str,
) -> Optional[Dict[str, Any]]:
    title = _string(raw.get('title'))
    if not title:
        return None
    job_id = _string(raw.get('id'))
    employment = raw.get('employment_type')
    job_type = ''
    if isinstance(employment, dict):
        job_type = _string(employment.get('label')) or _string(employment.get('code'))
    elif isinstance(employment, str):
        job_type = employment.strip()
    return canonicalize({
        'company_name': _string(raw.get('company')) or 'FreshRemoteRoles',
        'job_title': title,
        'job_id': f'FRR_{job_id}' if job_id else '',
        'category': _string(raw.get('direction')),
        'location': _location(raw),
        'job_type': job_type,
        'job_description': description,
        'job_requirements': '',
        'apply_url': source_url,
        'source_url': source_url,
        'publication_date': _iso_time(raw.get('published_at')),
        'salary': _salary_text(raw.get('salary')),
        'remote': True,
        'workplace_type': 'remote',
        'levels': _labels(raw.get('levels')),
        'technologies': _labels(raw.get('technologies')),
        'countries': [str(item) for item in raw.get('countries') or [] if _string(item)],
        'regions': [str(item) for item in raw.get('regions') or [] if _string(item)],
        'worldwide': bool(raw.get('worldwide')),
    })


class FreshRemoteRolesSource:
    """FreshRemoteRoles 全远程岗位公开 API（免 key，默认关闭）。"""

    name = 'freshremote'

    def __init__(
        self,
        max_jobs: int = 300,
        country: str = '',
        region: str = '',
        direction: str = '',
        technology: str = '',
        worldwide: bool = False,
        timeout: int = 20,
        max_retries: int = 3,
        request_interval: float = 2.0,
        session: Optional[requests.Session] = None,
    ):
        self.max_jobs = max(0, int(max_jobs))
        self.country = _string(country).upper()
        self.region = _string(region).lower()
        self.direction = _string(direction).lower()
        self.technology = _string(technology).lower()
        self.worldwide = bool(worldwide)
        filters = [
            name
            for name, enabled in (
                ('country', self.country),
                ('region', self.region),
                ('direction', self.direction),
                ('technology', self.technology),
                ('worldwide', self.worldwide),
            )
            if enabled
        ]
        if len(filters) > 1:
            raise ValueError(
                'freshremote: choose at most one filter (country, region, direction, '
                'technology, or worldwide)'
            )
        self.timeout = timeout
        self.max_retries = max(1, int(max_retries))
        self.request_interval = max(0.0, float(request_interval))
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': FRESHREMOTE_UA})
        self._last_request_ts = 0.0

    def _pace(self) -> None:
        if self.request_interval <= 0:
            return
        wait = self.request_interval - (time.monotonic() - self._last_request_ts)
        if wait > 0:
            time.sleep(wait)

    def _resolve_link(self, link: str, current_url: str) -> str:
        target = urljoin(current_url, link)
        base = urlparse(FRESHREMOTE_BASE_URL)
        parsed = urlparse(target)
        if (parsed.scheme, parsed.netloc.lower()) != (base.scheme, base.netloc.lower()):
            raise FreshRemoteRolesError(f'refusing off-site link: {target}')
        return target

    def _retry_after(self, resp: Any, attempt: int) -> float:
        raw = resp.headers.get('Retry-After') if getattr(resp, 'headers', None) else None
        try:
            wait = float(raw) if raw else float(2 ** attempt)
        except ValueError:
            wait = float(2 ** attempt)
        return min(max(wait, 0.0), 60.0)

    def _get_json(self, url: str) -> Dict[str, Any]:
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            self._pace()
            try:
                resp = self.session.get(url, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 30))
                continue
            finally:
                self._last_request_ts = time.monotonic()
            status = getattr(resp, 'status_code', 0)
            if status == 409:
                raise FreshRemoteRolesCatalogChanged('catalog changed during import (409)')
            if status == 429 or status == 503:
                last_error = FreshRemoteRolesError(f'GET {url} -> {status}')
                if attempt < self.max_retries:
                    time.sleep(self._retry_after(resp, attempt))
                continue
            if status >= 500:
                last_error = FreshRemoteRolesError(f'GET {url} -> {status}')
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 30))
                continue
            if status >= 400:
                raise FreshRemoteRolesError(f'GET {url} -> {status}: {getattr(resp, "text", "")[:200]}')
            raw = getattr(resp, 'content', None)
            try:
                if isinstance(raw, (bytes, bytearray)):
                    payload = json.loads(raw.decode('utf-8-sig'))
                else:
                    payload = resp.json()
            except (UnicodeDecodeError, ValueError) as exc:
                last_error = FreshRemoteRolesError(f'GET {url} returned invalid JSON: {exc}')
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 30))
                continue
            if not isinstance(payload, dict):
                raise FreshRemoteRolesError(f'GET {url} returned non-object JSON')
            return payload
        raise FreshRemoteRolesError(
            f'GET {url} failed after {self.max_retries + 1} attempts: {last_error}'
        )

    def _first_url(self) -> str:
        params: Dict[str, str] = {'include': 'description'}
        if self.country:
            params['country'] = self.country
        elif self.region:
            params['region'] = self.region
        elif self.direction:
            params['direction'] = self.direction
        elif self.technology:
            params['technology'] = self.technology
        elif self.worldwide:
            params['worldwide'] = 'true'
        return f'{FRESHREMOTE_BASE_URL}/api/v1/jobs?{urlencode(params)}'

    def _description(self, raw: Dict[str, Any], snapshot: str, page_url: str) -> str:
        first = raw.get('description')
        parts = [first] if isinstance(first, str) else []
        link = raw.get('next_description')
        current = page_url
        count = 0
        while link:
            if not isinstance(link, str):
                raise FreshRemoteRolesError('next_description must be a string')
            count += 1
            if count > FRESHREMOTE_MAX_DESCRIPTION_PARTS:
                raise FreshRemoteRolesError(
                    f'description split exceeded {FRESHREMOTE_MAX_DESCRIPTION_PARTS} parts'
                )
            next_url = self._resolve_link(link, current)
            payload = self._get_json(next_url)
            payload_snapshot = _string(payload.get('snapshot'))
            if snapshot and payload_snapshot and payload_snapshot != snapshot:
                raise FreshRemoteRolesCatalogChanged('snapshot changed in description continuation')
            job_part = payload.get('job') if isinstance(payload.get('job'), dict) else payload
            chunk = job_part.get('description')
            if isinstance(chunk, str):
                parts.append(chunk)
            link = job_part.get('next_description')
            current = next_url
        return ''.join(parts)

    def _fetch_catalog(self) -> List[Dict[str, Any]]:
        url = self._first_url()
        snapshot = ''
        seen_ids: set = set()
        jobs: List[Dict[str, Any]] = []
        pages = 0
        while url:
            pages += 1
            if pages > FRESHREMOTE_MAX_PAGES:
                raise FreshRemoteRolesError(
                    f'pagination exceeded {FRESHREMOTE_MAX_PAGES} pages'
                )
            payload = self._get_json(url)
            page_snapshot = _string(payload.get('snapshot'))
            if snapshot and page_snapshot and page_snapshot != snapshot:
                raise FreshRemoteRolesCatalogChanged('snapshot changed between pages')
            snapshot = snapshot or page_snapshot
            raw_jobs = payload.get('jobs')
            if not isinstance(raw_jobs, list):
                raise FreshRemoteRolesError('response jobs must be a list')
            for raw in raw_jobs:
                if len(jobs) >= self.max_jobs:
                    return jobs
                if not isinstance(raw, dict):
                    continue
                raw_id = _string(raw.get('id'))
                if raw_id and raw_id in seen_ids:
                    continue
                if raw_id:
                    seen_ids.add(raw_id)
                description = self._description(raw, snapshot, url)
                source_url = _string(raw.get('url'))
                job = _normalize(raw, description, source_url)
                if job is not None:
                    jobs.append(job)
            if len(jobs) >= self.max_jobs:
                return jobs
            next_link = payload.get('next')
            if next_link:
                if not isinstance(next_link, str):
                    raise FreshRemoteRolesError('next must be a string or null')
                url = self._resolve_link(next_link, url)
            else:
                url = ''
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.max_jobs <= 0:
            logger.info('freshremote 源: max_jobs=0，跳过')
            return []
        for attempt in range(2):
            try:
                jobs = self._fetch_catalog()
                logger.info(f'freshremote 源: 拉取到 {len(jobs)} 个全远程岗位')
                return jobs
            except FreshRemoteRolesCatalogChanged as exc:
                logger.warning(f'freshremote 分页期间目录变化（{exc}），从头重试')
                if attempt == 1:
                    return []
            except FreshRemoteRolesError as exc:
                logger.warning(f'freshremote 源拉取失败，跳过该源: {exc}')
                return []
        return []


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description='FreshRemoteRoles 全远程岗位源（公开 API，免 key）'
    )
    parser.add_argument('--country', default='', help='国家代码，如 DE')
    parser.add_argument('--region', default='', help='地区代码，如 europe')
    parser.add_argument('--direction', default='', help='职能方向，如 engineering')
    parser.add_argument('--technology', default='', help='技术代码，如 python')
    parser.add_argument('--worldwide', action='store_true', help='只取 worldwide 岗位')
    parser.add_argument('-m', '--max', type=int, default=300, dest='max_jobs', help='最大岗位数')
    parser.add_argument('-f', '--file', default='freshremote_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = FreshRemoteRolesSource(
        max_jobs=args.max_jobs,
        country=args.country,
        region=args.region,
        direction=args.direction,
        technology=args.technology,
        worldwide=args.worldwide,
    )
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
