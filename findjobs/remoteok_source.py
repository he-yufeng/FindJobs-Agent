#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Remote OK 公开远程岗位源适配器

公开 JSON API 免 key：GET https://remoteok.com/api 返回数组，首条是
服务条款说明，其余岗位自带公司、标题、标签、HTML 描述、地点、薪资范围、
发布日期和 Remote OK 岗位链接。按 API 条款保留 source_url 指回 Remote OK，
申请链接优先使用 apply_url。详情随列表返回，无需再抓网页。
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

REMOTEOK_API_URL = 'https://remoteok.com/api'
REMOTEOK_UA = 'FindJobs-Agent/remoteok-source (+https://github.com/he-yufeng/FindJobs-Agent)'

_JOB_TYPE_TAGS = {'full time', 'part time', 'contract', 'internship', 'freelance', 'temporary'}
_SENIORITY_TAGS = {'intern', 'junior', 'senior', 'lead', 'executive'}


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
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ''
    if value <= 0:
        return ''
    return int(value) if float(value).is_integer() else value


def _salary_text(minimum: Any, maximum: Any) -> str:
    if minimum == '' and maximum == '':
        return ''
    if minimum != '' and maximum != '':
        amount = f'{minimum}-{maximum}'
    elif minimum != '':
        amount = f'{minimum}+'
    else:
        amount = f'up to {maximum}'
    return f'USD {amount} year'


class RemoteOkApiSource:
    """Remote OK 公开远程岗位源（免 key 的单次列表 API）。"""

    name = 'remoteok'

    def __init__(
        self,
        limit: int = 300,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        self.limit = limit
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': REMOTEOK_UA})

    def _request(self) -> Optional[List[Any]]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(REMOTEOK_API_URL, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f'remoteok 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'remoteok 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'remoteok 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(
                    f'remoteok 响应不是合法 JSON（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, list):
                logger.warning('remoteok 响应顶层不是数组，跳过')
                return None
            return payload
        logger.error('remoteok 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(raw: Dict[str, Any]) -> Dict[str, Any]:
        tags = _string_list(raw.get('tags'))
        job_types = [tag for tag in tags if tag.lower() in _JOB_TYPE_TAGS]
        seniority = next((tag.lower() for tag in tags if tag.lower() in _SENIORITY_TAGS), '')
        salary_min = _positive_number(raw.get('salary_min'))
        salary_max = _positive_number(raw.get('salary_max'))
        url = _string(raw.get('url'))
        apply_url = _string(raw.get('apply_url')) or url
        raw_id = raw.get('id')
        job_id = f'ROK_{raw_id}' if raw_id not in (None, '') else ''
        return canonicalize({
            'company_name': _string(raw.get('company')),
            'job_title': _string(raw.get('position')),
            'job_id': job_id,
            'category': ', '.join(tags),
            'location': _string(raw.get('location')),
            'job_type': ', '.join(job_types),
            'job_description': clean_html(_string(raw.get('description'))),
            'job_requirements': '',
            'apply_url': apply_url,
            'source_url': url or REMOTEOK_API_URL,
            'publication_date': _iso_time(raw.get('date')),
            'remote': True,
            'workplace_type': 'remote',
            'tags': tags,
            'job_types': job_types,
            'salary': _salary_text(salary_min, salary_max),
            'salary_min': salary_min,
            'salary_max': salary_max,
            'salary_currency': 'USD' if salary_min != '' or salary_max != '' else '',
            'salary_period': 'year' if salary_min != '' or salary_max != '' else '',
            'seniority': seniority,
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'remoteok 源: limit={self.limit}，跳过')
            return []
        payload = self._request()
        if payload is None:
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            if not raw.get('id') or not raw.get('position'):
                continue
            identity = str(raw.get('id'))
            if identity in seen_ids:
                continue
            seen_ids.add(identity)
            jobs.append(self._normalize(raw))
            if len(jobs) >= self.limit:
                break
        logger.info(f'remoteok 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Remote OK 公开远程岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='remoteok_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = RemoteOkApiSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
