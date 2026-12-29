#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Personio 公开招聘 XML 源适配器

Personio 招聘页公开的 XML feed 免 key，按公司 subdomain 一次返回当前岗位：
GET https://{company}.jobs.personio.de/xml?language=en

每个 <position> 包含 id、subcompany、office、department、name、
jobDescriptionCombined（CDATA HTML）、employmentType、seniority、schedule、
occupation/occupationCategory、createdAt、applyUrl，以及可选的 additionalOffices、
yearsOfExperience 和逗号分隔的 keywords。这里把 HTML 清成纯文本并归一到
pipeline 的岗位 schema；feed 不提供工作方式或薪资，不从文本猜测。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

PERSONIO_FEED_TEMPLATE = 'https://{company}.jobs.personio.de/xml'
PERSONIO_UA = 'FindJobs-Agent/personio-source (+https://github.com/he-yufeng/FindJobs-Agent)'

# 2026-12-30 只读实测：personio 公开 feed 返回 68 条岗位，字段完整。
DEFAULT_COMPANIES = ('personio',)


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def _iso_time(value: Any) -> str:
    """Normalize Personio ISO timestamps to UTC with a trailing Z when possible."""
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


def _tags(value: Any) -> List[str]:
    text = _string(value)
    if not text:
        return []
    items: List[str] = []
    for item in text.split(','):
        tag = item.strip()
        if tag and tag not in items:
            items.append(tag)
    return items


def _text(position: ET.Element, tag: str) -> str:
    return _string(position.findtext(tag))


def _location(position: ET.Element) -> str:
    places: List[str] = []
    office = _text(position, 'office')
    if office:
        places.append(office)
    additional = position.find('additionalOffices')
    if additional is not None:
        for item in additional.findall('office'):
            place = _string(item.text)
            if place and place not in places:
                places.append(place)
    return ', '.join(places)


def _description(position: ET.Element) -> str:
    combined = _text(position, 'jobDescriptionCombined')
    if combined:
        return clean_html(combined)
    sections: List[str] = []
    for section in position.findall('jobDescriptions/jobDescription'):
        name = _string(section.findtext('name'))
        value = clean_html(_text(section, 'value'))
        if name and value:
            sections.append(f'{name} {value}')
        elif value:
            sections.append(value)
        elif name:
            sections.append(name)
    return ' '.join(sections).strip()


def _board_company(root: ET.Element, company: str) -> str:
    """Use the feed's most common subcompany for rows missing <subcompany>."""
    counts: Dict[str, int] = {}
    for position in root.findall('position'):
        name = _text(position, 'subcompany')
        if name:
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return company
    return max(counts, key=counts.get)


def _normalize(
    position: ET.Element,
    company: str,
    feed_url: str,
    default_company: str,
) -> Optional[Dict[str, Any]]:
    title = _text(position, 'name')
    if not title:
        return None
    raw_id = _text(position, 'id')
    apply_url = _text(position, 'applyUrl')
    company_name = _text(position, 'subcompany') or default_company
    return canonicalize({
        'company_name': company_name,
        'job_title': title,
        'job_id': f'PERSONIO_{raw_id}' if raw_id else '',
        'category': _text(position, 'department'),
        'location': _location(position),
        'job_type': _text(position, 'schedule') or _text(position, 'employmentType'),
        'job_description': _description(position),
        'job_requirements': '',
        'apply_url': apply_url,
        'source_url': apply_url or feed_url,
        'publication_date': _iso_time(_text(position, 'createdAt')),
        'employment_type': _text(position, 'employmentType'),
        'seniority': _text(position, 'seniority'),
        'tags': _tags(_text(position, 'keywords')),
        'years_of_experience': _text(position, 'yearsOfExperience'),
        'occupation': _text(position, 'occupation'),
        'occupation_category': _text(position, 'occupationCategory'),
        'workplace_type': '',
        'company_slug': company,
    })


class PersonioApiSource:
    """Personio 公开招聘 XML 源（免 key，一公司一调用）。"""

    name = 'personio'

    def __init__(
        self,
        companies: Optional[List[str]] = None,
        limit: int = 300,
        language: str = 'en',
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        self.companies = list(companies) if companies else list(DEFAULT_COMPANIES)
        self.limit = limit
        self.language = _string(language) or 'en'
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': PERSONIO_UA})

    def _fetch_company(self, company: str) -> List[Dict[str, Any]]:
        url = PERSONIO_FEED_TEMPLATE.format(company=company)
        params = {'language': self.language}
        root: Optional[ET.Element] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(f'personio {company} 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 404:
                logger.warning(f'personio: {company} 不是有效 Personio 招聘板（404），跳过')
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(f'personio {company} 返回 {resp.status_code}，'
                               f'第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'personio {company} 返回 {resp.status_code}，不重试，跳过')
                return []
            data = resp.content
            upper = data.upper()
            if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
                logger.warning(f'personio {company} 响应包含 DTD/实体声明，拒绝解析')
                return []
            try:
                root = ET.fromstring(data)
            except ET.ParseError as exc:
                logger.warning(f'personio {company} 响应不是合法 XML（{exc}），'
                               f'第 {attempt}/{self.max_retries} 次重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            break
        if root is None:
            logger.error(f'personio {company} 重试耗尽，跳过')
            return []
        if root.tag != 'workzag-jobs':
            logger.warning(f'personio {company} 响应缺少 workzag-jobs 根节点，跳过')
            return []

        default_company = _board_company(root, company)
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        for position in root.findall('position'):
            raw_id = _text(position, 'id')
            title = _text(position, 'name')
            identity = raw_id or f'{title}|{_location(position)}'
            if identity in seen_ids:
                continue
            seen_ids.add(identity)
            job = _normalize(position, company, url, default_company)
            if job is not None:
                jobs.append(job)
        return jobs

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'personio 源: limit={self.limit}，跳过')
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
        logger.info(f'personio 源: {len(jobs)} 个岗位（{fetched_companies}/{len(self.companies)} 家公司）')
        return jobs


def _split(arg: str) -> List[str]:
    return [s.strip() for s in arg.split(',') if s.strip()]


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Personio 招聘板岗位源（免 API key）')
    parser.add_argument(
        '-c', '--companies', default='',
        help='Personio 公司 subdomain，逗号分隔（默认 personio）',
    )
    parser.add_argument('-l', '--language', default='en', help='feed 语言（默认 en）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='personio_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = PersonioApiSource(
        companies=_split(args.companies) or None,
        limit=args.max,
        language=args.language,
    )
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
