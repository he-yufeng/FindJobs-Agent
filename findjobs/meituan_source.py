#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""美团招聘公开 JSON 岗位源适配器

公开接口免 key，POST 分页参数放在嵌套的 page 对象里：
POST https://zhaopin.meituan.com/api/official/job/getJobList
{"page": {"pageNo": 1, "pageSize": 20}}

响应 data.list 中的岗位已带职位职责、任职要求和刷新时间，按
page.pageNo / pageSize / totalPage / totalCount 翻页。无需浏览器或
Selenium；归一到 pipeline 的统一岗位 schema。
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

MEITUAN_API_URL = 'https://zhaopin.meituan.com/api/official/job/getJobList'
MEITUAN_DETAIL_URL = 'https://zhaopin.meituan.com/web/position/detail?jobUnionId={job_id}'
MEITUAN_UA = 'FindJobs-Agent/meituan-source (+https://github.com/he-yufeng/FindJobs-Agent)'
DEFAULT_PAGE_SIZE = 20


def _iso_time(value: Any) -> str:
    """Convert a millisecond epoch timestamp to ISO-8601 UTC when possible."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat().replace('+00:00', 'Z')
        except (OverflowError, OSError, ValueError):
            return str(value)
    if isinstance(value, str):
        try:
            return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).isoformat().replace('+00:00', 'Z')
        except (OverflowError, OSError, ValueError):
            return value
    return ''


def _location_text(value: Any) -> str:
    if not isinstance(value, list):
        return ''
    names: List[str] = []
    for city in value:
        name = city.get('name') if isinstance(city, dict) else None
        if isinstance(name, str) and name.strip() and name.strip() not in names:
            names.append(name.strip())
    return ', '.join(names)


class MeituanApiSource:
    """美团招聘公开 JSON 源（POST 分页，免 key、免浏览器）。"""

    name = 'meituan'

    def __init__(
        self,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        page_size: int = DEFAULT_PAGE_SIZE,
        session: Optional[requests.Session] = None,
    ):
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.page_size = max(1, page_size)
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': MEITUAN_UA})

    def _request_page(self, page_no: int) -> Optional[Dict[str, Any]]:
        body = {'page': {'pageNo': page_no, 'pageSize': self.page_size}}
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.post(
                    MEITUAN_API_URL,
                    json=body,
                    timeout=self.timeout,
                    headers={'Referer': 'https://zhaopin.meituan.com/web/social'},
                )
            except requests.RequestException as exc:
                logger.warning(f'meituan 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f'meituan 接口不存在 (404)，跳过: {MEITUAN_API_URL}')
                return None
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'meituan 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'meituan 返回 {resp.status_code}，不重试')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(f'meituan 响应不是合法 JSON ({exc})，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, dict):
                logger.warning('meituan 响应顶层不是对象，跳过')
                return None
            if payload.get('status') != 1:
                logger.warning(f"meituan 响应状态异常: {payload.get('status')} {payload.get('message') or ''}")
                return None
            return payload
        logger.error('meituan 重试耗尽')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        raw_id = raw.get('jobUnionId')
        job_id = f'MT_{raw_id}' if raw_id not in (None, '') else ''
        job_url = MEITUAN_DETAIL_URL.format(job_id=raw_id) if raw_id not in (None, '') else ''
        family = str(raw.get('jobFamily') or '').strip()
        family_group = str(raw.get('jobFamilyGroup') or '').strip()
        category = ' / '.join(dict.fromkeys(part for part in (family, family_group) if part))
        refresh_raw = raw.get('refreshTime')
        first_raw = raw.get('firstPostTime') or refresh_raw
        return canonicalize({
            'company_name': '美团',
            'job_title': raw.get('name') or '',
            'job_id': job_id,
            'category': category,
            'location': _location_text(raw.get('cityList')),
            'job_type': '',
            'special_program': raw.get('projectName') or '',
            'job_description': clean_html(raw.get('jobDuty') or ''),
            'job_requirements': clean_html(raw.get('jobRequirement') or ''),
            'apply_url': job_url,
            'source_url': job_url or MEITUAN_API_URL,
            'publication_date': _iso_time(first_raw),
            'updated_at': _iso_time(refresh_raw),
            'workplace_type': '',
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'meituan 源: limit={self.limit}，跳过')
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        page_no = 1
        while len(jobs) < self.limit:
            payload = self._request_page(page_no)
            if payload is None:
                break
            data = payload.get('data')
            if not isinstance(data, dict) or not isinstance(data.get('list'), list):
                logger.warning('meituan 列表响应缺少 data.list 数组，停止分页')
                break
            rows = data['list']
            fresh = 0
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                identity = raw.get('jobUnionId')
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
            if not rows or fresh == 0:
                if rows and fresh == 0:
                    logger.warning('meituan 返回重复页，停止分页')
                break
            page_info = data.get('page') if isinstance(data.get('page'), dict) else {}
            try:
                total_page = int(page_info.get('totalPage'))
            except (TypeError, ValueError):
                total_page = None
            if total_page is not None and page_no >= total_page:
                break
            page_no += 1
            time.sleep(self.request_interval)
        logger.info(f'meituan 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='美团招聘公开 JSON 岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='meituan_jobs_raw.json', help='输出文件')
    parser.add_argument('--page-size', type=int, default=DEFAULT_PAGE_SIZE, help='每页请求数量')
    args = parser.parse_args(argv)

    source = MeituanApiSource(limit=args.max, page_size=args.page_size)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
