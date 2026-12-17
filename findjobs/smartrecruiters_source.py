#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SmartRecruiters 招聘板岗位源适配器

公开 Postings API 免 key，列表用 offset/limit/totalFound 做服务端分页：
GET https://api.smartrecruiters.com/v1/companies/{company}/postings

列表项的 ref 指向完整岗位。逐岗补 jobAd、qualifications 和申请链接，
limit 限制本进程最终岗位数；重复页、短页、404 和详情失败都有明确边界。
"""

from __future__ import annotations

import argparse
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

SMARTRECRUITERS_API_TEMPLATE = 'https://api.smartrecruiters.com/v1/companies/{company}/postings'
SMARTRECRUITERS_UA = 'FindJobs-Agent/smartrecruiters-source (+https://github.com/he-yufeng/FindJobs-Agent)'
DEFAULT_COMPANIES = ('smartrecruiters',)


def _section_text(job_ad: Any, name: str) -> str:
    if not isinstance(job_ad, dict):
        return ''
    sections = job_ad.get('sections')
    if not isinstance(sections, dict):
        return ''
    section = sections.get(name)
    if isinstance(section, dict):
        return clean_html(section.get('text') or '')
    if isinstance(section, str):
        return clean_html(section)
    return ''


def _location_text(location: Any) -> str:
    if not isinstance(location, dict):
        return ''
    if location.get('fullLocation'):
        return str(location['fullLocation'])
    parts = []
    for key in ('city', 'region', 'country'):
        value = location.get(key)
        if value and value not in parts:
            parts.append(str(value))
    return ', '.join(parts)


def _workplace_type(location: Any) -> str:
    if not isinstance(location, dict):
        return ''
    if location.get('remote') is True:
        return 'remote'
    if location.get('hybrid') is True:
        return 'hybrid'
    return ''


def _label(value: Any) -> str:
    return str(value.get('label') or '') if isinstance(value, dict) else ''


class SmartRecruitersApiSource:
    """SmartRecruiters 公开岗位源（分页列表 + 逐岗详情，免 key）。"""

    name = 'smartrecruiters'

    def __init__(
        self,
        companies: Optional[List[str]] = None,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        page_size: int = 100,
        session: Optional[requests.Session] = None,
    ):
        self.companies = list(companies) if companies else list(DEFAULT_COMPANIES)
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.page_size = max(1, min(page_size, 100))
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': SMARTRECRUITERS_UA})

    def _request_json(self, url: str, params: Optional[Dict[str, int]] = None) -> Any:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f"smartrecruiters 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试")
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f'smartrecruiters 资源不存在（404），跳过: {url}')
                return None
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'smartrecruiters 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'smartrecruiters 返回 {resp.status_code}，不重试: {url}')
                return None
            try:
                return resp.json()
            except ValueError as exc:
                logger.warning(
                    f'smartrecruiters 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
        logger.error(f'smartrecruiters 重试耗尽: {url}')
        return None

    @staticmethod
    def _summary_identity(raw: Dict[str, Any]) -> str:
        identity = raw.get('id') or raw.get('uuid') or raw.get('ref')
        if identity not in (None, ''):
            return str(identity)
        return json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)

    def _normalize(
        self,
        summary: Dict[str, Any],
        detail: Dict[str, Any],
        company: str,
        list_url: str,
        detail_url: str,
    ) -> Dict[str, Any]:
        raw = summary | detail
        company_data = raw.get('company') if isinstance(raw.get('company'), dict) else {}
        raw_id = raw.get('id') or raw.get('uuid')
        location = raw.get('location')
        return canonicalize({
            'company_name': company_data.get('name') or company,
            'job_title': raw.get('name') or '',
            'job_id': f'SR_{raw_id}' if raw_id not in (None, '') else '',
            'category': _label(raw.get('function')) or _label(raw.get('department')),
            'location': _location_text(location),
            'job_type': _label(raw.get('typeOfEmployment')),
            'job_description': _section_text(raw.get('jobAd'), 'jobDescription'),
            'job_requirements': _section_text(raw.get('jobAd'), 'qualifications'),
            'apply_url': raw.get('applyUrl') or raw.get('postingUrl') or '',
            'source_url': detail_url or list_url,
            'publication_date': raw.get('releasedDate') or '',
            'updated_at': raw.get('updatedAt') or '',
            'workplace_type': _workplace_type(location),
        })

    def _fetch_company(self, company: str) -> List[Dict[str, Any]]:
        list_url = SMARTRECRUITERS_API_TEMPLATE.format(company=company)
        jobs: List[Dict[str, Any]] = []
        seen_ids = set()
        offset = 0
        while len(jobs) < self.limit:
            page_limit = min(self.page_size, self.limit - len(jobs))
            payload = self._request_json(list_url, {'limit': page_limit, 'offset': offset})
            if not isinstance(payload, dict) or not isinstance(payload.get('content'), list):
                logger.warning(f'smartrecruiters {company} 列表响应缺少 content 数组，停止分页')
                break
            content = payload['content']
            fresh = []
            for raw in content:
                if not isinstance(raw, dict):
                    continue
                identity = self._summary_identity(raw)
                if identity not in seen_ids:
                    seen_ids.add(identity)
                    fresh.append(raw)
            if content and not fresh:
                logger.warning(f'smartrecruiters {company} 返回重复页，停止分页')
                break
            for summary in fresh:
                raw_id = summary.get('id') or summary.get('uuid')
                detail_url = summary.get('ref') or (f'{list_url}/{raw_id}' if raw_id not in (None, '') else '')
                detail = self._request_json(detail_url) if detail_url else None
                if not isinstance(detail, dict):
                    logger.warning(f'smartrecruiters {company} 详情获取失败，保留列表摘要: {raw_id}')
                    detail = {}
                jobs.append(self._normalize(summary, detail, company, list_url, detail_url))
                if len(jobs) >= self.limit:
                    break
                time.sleep(self.request_interval)
            offset += len(content)
            total_found = payload.get('totalFound')
            try:
                exhausted = offset >= int(total_found)
            except (TypeError, ValueError):
                exhausted = False
            if not content or len(content) < page_limit or exhausted or len(jobs) >= self.limit:
                break
            time.sleep(self.request_interval)
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'smartrecruiters 源: limit={self.limit}，跳过')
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
            f'smartrecruiters 源: {len(jobs)} 个岗位（{fetched_companies}/{len(self.companies)} 家公司）'
        )
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='SmartRecruiters 招聘板岗位源（免 API key）')
    parser.add_argument('-c', '--companies', default='', help='公司 identifier，逗号分隔（默认 smartrecruiters）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='smartrecruiters_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = SmartRecruitersApiSource(companies=_split(args.companies) or None, limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
