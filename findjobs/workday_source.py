#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Workday 公开招聘 API 岗位源适配器

大量公司用 Workday 托管招聘页，公开站点按 tenant、数据中心（wdN）和
site 三段定位：

    https://{tenant}.{wd}.myworkdayjobs.com/{site}

它的公开 CXS API 免 key：POST .../wday/cxs/{tenant}/{site}/jobs 按 offset
分页返回岗位列表（每页最多 20 条，total 为总数），GET 同一前缀加
externalPath 返回完整 HTML 描述、工作类型、远程类型、发布日和申请链接。
这里把列表和详情归一到 pipeline 的岗位 schema。公司参数支持紧凑写法
``tenant/wdN/site``，也支持直接黏贴公开的 Workday 招聘页 URL。列表页本身
不含正文，所以详情按岗位逐个补；可用 include_details=False 关闭详情请求。
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urlparse

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

WORKDAY_UA = 'FindJobs-Agent/workday-source (+https://github.com/he-yufeng/FindJobs-Agent)'
# 2027-01-01 只读实测：salesforce 1,101 条、capitalone 1,932 条在招。
DEFAULT_COMPANIES = (
    'salesforce/wd12/External_Career_Site',
    'capitalone/wd12/Capital_One',
)
_TENANT_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$')
_WD_RE = re.compile(r'^wd[0-9]+$')
_SITE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
_LOCALE_RE = re.compile(r'^[a-z]{2}-[A-Z]{2}$')


class WorkdaySourceError(Exception):
    """A Workday list or detail request failed."""


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def _parse_spec(raw: str) -> Optional[Tuple[str, str, str]]:
    """Parse a Workday board spec into (tenant, wd, site)."""
    text = _string(raw)
    if not text:
        return None
    if text.startswith(('http://', 'https://')):
        parsed = urlparse(text)
        host = (parsed.hostname or '').lower().split('.')
        if len(host) < 4 or host[-2] != 'myworkdayjobs' or host[-1] != 'com':
            return None
        tenant, wd = host[0], host[1]
        segments = [segment for segment in parsed.path.split('/') if segment]
        if segments and _LOCALE_RE.fullmatch(segments[0]):
            segments = segments[1:]
        if not segments:
            return None
        site = segments[0]
    else:
        parts = [part for part in re.split(r'[/:]', text.strip('/')) if part]
        if len(parts) != 3:
            return None
        tenant, wd, site = parts
        tenant, wd = tenant.lower(), wd.lower()
    if not (_TENANT_RE.fullmatch(tenant) and _WD_RE.fullmatch(wd) and _SITE_RE.fullmatch(site)):
        return None
    return tenant, wd, site


def _api_base(tenant: str, wd: str, site: str) -> str:
    return f'https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}'


def _public_base(tenant: str, wd: str, site: str) -> str:
    return f'https://{tenant}.{wd}.myworkdayjobs.com/{site}'


def _normalize_date(value: Any) -> str:
    text = _string(value)
    if not text:
        return ''
    try:
        date.fromisoformat(text[:10])
    except ValueError:
        return text
    return text


def _workplace_type(remote_type: str) -> str:
    lowered = remote_type.lower()
    if 'remote' in lowered:
        return 'remote'
    if 'hybrid' in lowered:
        return 'hybrid'
    return ''


def _normalize(
    posting: Dict[str, Any],
    info: Dict[str, Any],
    tenant: str,
    site: str,
    public_base: str,
) -> Optional[Dict[str, Any]]:
    title = _string(info.get('title')) or _string(posting.get('title'))
    if not title:
        return None
    external_path = _string(posting.get('externalPath')) or _string(info.get('externalPath'))
    if external_path and not external_path.startswith('/'):
        external_path = '/' + external_path
    raw_id = ''
    bullets = posting.get('bulletFields')
    if isinstance(bullets, list) and bullets:
        raw_id = _string(bullets[0])
    if not raw_id:
        raw_id = _string(info.get('jobReqId'))
    external_url = _string(info.get('externalUrl'))
    if not external_url and external_path:
        external_url = f'{public_base}{external_path}'
    remote_type = _string(info.get('remoteType'))
    workplace = _workplace_type(remote_type)
    job_description = clean_html(_string(info.get('jobDescription')))
    location = _string(info.get('location')) or _string(posting.get('locationsText'))
    time_type = _string(info.get('timeType')) or _string(posting.get('timeType'))
    return canonicalize({
        'company_name': tenant,
        'job_title': title,
        'job_id': f'WORKDAY_{tenant}_{raw_id}' if raw_id else '',
        'category': _string(info.get('jobFamily')) or _string(info.get('jobCategory')),
        'location': location,
        'job_type': time_type,
        'job_description': job_description,
        'job_requirements': '',
        'apply_url': external_url,
        'source_url': external_url,
        'publication_date': _normalize_date(info.get('startDate')),
        'remote': workplace == 'remote',
        'workplace_type': workplace,
        'company_slug': tenant,
        'workday_site': site,
        'workday_external_path': external_path,
        'workday_posted_on': _string(posting.get('postedOn')) or _string(info.get('postedOn')),
        'workday_remote_type': remote_type,
    })


class WorkdayApiSource:
    """Workday 公开招聘 API 源（免 key，一公司三板参数、逐岗补详情）。"""

    name = 'workday'

    def __init__(
        self,
        companies: Optional[List[str]] = None,
        limit: int = 100,
        search: str = '',
        timeout: int = 30,
        max_retries: int = 3,
        request_interval: float = 0.25,
        include_details: bool = True,
        session: Optional[requests.Session] = None,
    ):
        raw_companies = list(companies) if companies else list(DEFAULT_COMPANIES)
        self.companies: List[Tuple[str, str, str]] = []
        for raw in raw_companies:
            parsed = _parse_spec(raw)
            if parsed is None:
                logger.warning(f'workday: 忽略无效公司配置 {raw!r}')
                continue
            if parsed not in self.companies:
                self.companies.append(parsed)
        self.limit = max(0, int(limit))
        self.search = _string(search)
        self.timeout = timeout
        self.max_retries = max(1, int(max_retries))
        self.request_interval = max(0.0, float(request_interval))
        self.include_details = bool(include_details)
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': WORKDAY_UA, 'Accept': 'application/json'})
        self._last_request_ts = 0.0

    def _pace(self) -> None:
        if self.request_interval <= 0:
            return
        wait = self.request_interval - (time.monotonic() - self._last_request_ts)
        if wait > 0:
            time.sleep(wait)

    def _retry_after(self, resp: Any, attempt: int) -> float:
        raw = resp.headers.get('Retry-After') if getattr(resp, 'headers', None) else None
        try:
            wait = float(raw) if raw else float(2 ** attempt)
        except ValueError:
            wait = float(2 ** attempt)
        return min(max(wait, 0.0), 60.0)

    def _request_json(
        self,
        method: str,
        url: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            self._pace()
            try:
                if method == 'POST':
                    resp = self.session.post(url, json=payload, timeout=self.timeout)
                else:
                    resp = self.session.get(url, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 30))
                continue
            finally:
                self._last_request_ts = time.monotonic()
            status = int(getattr(resp, 'status_code', 0) or 0)
            if status == 429 or status >= 500:
                last_error = WorkdaySourceError(f'{method} {url} -> {status}')
                if attempt < self.max_retries:
                    time.sleep(self._retry_after(resp, attempt))
                continue
            if status >= 400:
                raise WorkdaySourceError(
                    f'{method} {url} -> {status}: {getattr(resp, "text", "")[:200]}'
                )
            raw = getattr(resp, 'content', None)
            try:
                if isinstance(raw, (bytes, bytearray)):
                    parsed = json.loads(raw.decode('utf-8-sig'))
                else:
                    parsed = resp.json()
            except (UnicodeDecodeError, ValueError) as exc:
                last_error = WorkdaySourceError(
                    f'{method} {url} returned invalid JSON: {exc}'
                )
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 30))
                continue
            if not isinstance(parsed, dict):
                raise WorkdaySourceError(f'{method} {url} returned non-object JSON')
            return parsed
        raise WorkdaySourceError(
            f'{method} {url} failed after {self.max_retries + 1} attempts: {last_error}'
        )

    def _fetch_detail(self, api_base: str, external_path: str) -> Dict[str, Any]:
        if not external_path:
            return {}
        if not external_path.startswith('/'):
            external_path = '/' + external_path
        try:
            payload = self._request_json('GET', api_base + external_path)
        except WorkdaySourceError as exc:
            logger.warning(f'workday: 详情获取失败，保留列表字段: {exc}')
            return {}
        info = payload.get('jobPostingInfo')
        return info if isinstance(info, dict) else {}

    def _fetch_company(
        self,
        tenant: str,
        wd: str,
        site: str,
        remaining: int,
    ) -> List[Dict[str, Any]]:
        api_base = _api_base(tenant, wd, site)
        public_base = _public_base(tenant, wd, site)
        jobs: List[Dict[str, Any]] = []
        seen: set = set()
        offset = 0
        while len(jobs) < remaining:
            payload = {
                'appliedFacets': {},
                'limit': 20,
                'offset': offset,
                'searchText': self.search,
            }
            data = self._request_json('POST', api_base + '/jobs', payload)
            postings = data.get('jobPostings')
            if not isinstance(postings, list) or not postings:
                break
            for posting in postings:
                if len(jobs) >= remaining:
                    break
                if not isinstance(posting, dict):
                    continue
                external_path = _string(posting.get('externalPath'))
                raw_id = ''
                bullets = posting.get('bulletFields')
                if isinstance(bullets, list) and bullets:
                    raw_id = _string(bullets[0])
                identity = raw_id or external_path or _string(posting.get('title'))
                if identity and identity in seen:
                    continue
                if identity:
                    seen.add(identity)
                info = (
                    self._fetch_detail(api_base, external_path)
                    if self.include_details
                    else {}
                )
                job = _normalize(posting, info, tenant, site, public_base)
                if job is not None:
                    jobs.append(job)
            offset += len(postings)
            total = data.get('total')
            try:
                total_count = int(total) if total is not None else None
            except (TypeError, ValueError):
                total_count = None
            if total_count is not None and offset >= total_count:
                break
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'workday 源: limit={self.limit}，跳过')
            return []
        jobs: List[Dict[str, Any]] = []
        fetched_companies = 0
        for tenant, wd, site in self.companies:
            if len(jobs) >= self.limit:
                break
            try:
                jobs.extend(self._fetch_company(tenant, wd, site, self.limit - len(jobs)))
                fetched_companies += 1
            except WorkdaySourceError as exc:
                logger.warning(f'workday {tenant}/{wd}/{site} 拉取失败，跳过: {exc}')
        jobs = jobs[: self.limit]
        logger.info(
            f'workday 源: {len(jobs)} 个岗位（{fetched_companies}/{len(self.companies)} 个站点）'
        )
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Workday 公开招聘岗位源（免 API key）')
    parser.add_argument(
        '-c', '--companies', default='',
        help='Workday 站点 tenant/wdN/site 或招聘页 URL，逗号分隔',
    )
    parser.add_argument('--search', default='', help='搜索关键词（默认空）')
    parser.add_argument('-m', '--max', type=int, default=100, dest='max_jobs', help='最大岗位数')
    parser.add_argument('--no-details', action='store_true', help='只取列表字段，不逐岗请求详情')
    parser.add_argument('-f', '--file', default='workday_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = WorkdayApiSource(
        companies=_split(args.companies) or None,
        limit=args.max_jobs,
        search=args.search,
        include_details=not args.no_details,
    )
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
