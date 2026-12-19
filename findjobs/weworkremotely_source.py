#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""We Work Remotely 公开远程岗位源适配器

公开 RSS（免 key，单次返回最新 100 条）：
GET https://weworkremotely.com/remote-jobs.rss
每条 item 自带公司 + 职位标题（用第一个冒号分隔）、地区/州/国家、技能、
分类、雇佣类型、HTML 描述、发布日期与过期时间、规范 guid 与带 utm 的链接。
岗位全部是远程，无需详情补齐；source_url/apply_url 都指向规范岗位链接。
"""

from __future__ import annotations

import argparse
from datetime import timezone
from email.utils import parsedate_to_datetime
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import xml.etree.ElementTree as ET

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

WWR_RSS_URL = 'https://weworkremotely.com/remote-jobs.rss'
WWR_UA = 'FindJobs-Agent/weworkremotely-source (+https://github.com/he-yufeng/FindJobs-Agent)'
_MEDIA_CONTENT = '{http://search.yahoo.com/mrss/}content'


def _child_text(item: ET.Element, tag: str) -> str:
    node = item.find(tag)
    if node is None or node.text is None:
        return ''
    return node.text.strip()


def _split_title(raw_title: str) -> tuple[str, str]:
    company, sep, title = raw_title.partition(':')
    if not sep:
        return '', raw_title.strip()
    return company.strip(), title.strip()


def _parse_skills(value: str) -> List[str]:
    skills: List[str] = []
    for part in value.split(','):
        text = part.strip()
        if text.lower().startswith('and '):
            text = text[4:].strip()
        if text and text not in skills:
            skills.append(text)
    return skills


def _rfc2822_time(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ''
    text = value.strip()
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return text
    if parsed is None:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def _job_slug(guid: str, link: str) -> str:
    base = (guid or link).split('?', 1)[0].rstrip('/')
    return base.rsplit('/', 1)[-1].strip() if base else ''


def _parse_feed(content: bytes) -> ET.Element:
    # RSS never needs a DTD; rejecting one keeps entity expansion out of the picture.
    upper = content.upper()
    if b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ET.ParseError('DTD and entity declarations are not accepted')
    return ET.fromstring(content)


class WeWorkRemotelySource:
    """We Work Remotely 公开远程岗位源（免 key RSS 列表）。"""

    name = 'weworkremotely'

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
        self.session.headers.update({'User-Agent': WWR_UA})

    def _request_feed(self) -> Optional[ET.Element]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(WWR_RSS_URL, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(
                    f'weworkremotely 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'weworkremotely 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'weworkremotely 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                return _parse_feed(resp.content)
            except ET.ParseError as exc:
                logger.warning(
                    f'weworkremotely RSS 解析失败（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
        logger.error('weworkremotely 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(item: ET.Element) -> Dict[str, Any]:
        raw_title = _child_text(item, 'title')
        company, title = _split_title(raw_title)
        guid = _child_text(item, 'guid')
        link = _child_text(item, 'link')
        canonical_url = guid or link
        slug = _job_slug(guid, link)
        skills = _parse_skills(_child_text(item, 'skills'))
        category = _child_text(item, 'category')
        location = ', '.join(
            part
            for part in (
                _child_text(item, 'region'),
                _child_text(item, 'state'),
                _child_text(item, 'country'),
            )
            if part
        )
        logo_node = item.find(_MEDIA_CONTENT)
        logo = (logo_node.get('url') or '').strip() if logo_node is not None else ''
        tags = skills + [category] if category and category not in skills else list(skills)
        return canonicalize({
            'company_name': company,
            'job_title': title or raw_title,
            'job_id': f'WWR_{slug}' if slug else '',
            'category': category,
            'location': location,
            'job_type': _child_text(item, 'type'),
            'job_description': clean_html(_child_text(item, 'description')),
            'job_requirements': '',
            'apply_url': canonical_url,
            'source_url': canonical_url or WWR_RSS_URL,
            'publication_date': _rfc2822_time(_child_text(item, 'pubDate')),
            'expiry_date': _rfc2822_time(_child_text(item, 'expires_at')),
            'remote': True,
            'workplace_type': 'remote',
            'tags': tags,
            'skills': skills,
            'company_logo': logo,
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'weworkremotely 源: limit={self.limit}，跳过')
            return []
        root = self._request_feed()
        if root is None:
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        for item in root.findall('./channel/item'):
            raw_title = _child_text(item, 'title')
            if not raw_title:
                continue
            guid = _child_text(item, 'guid')
            link = _child_text(item, 'link')
            identity = guid or link or raw_title
            if identity in seen_ids:
                continue
            seen_ids.add(identity)
            jobs.append(self._normalize(item))
            if len(jobs) >= self.limit:
                break
        logger.info(f'weworkremotely 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='We Work Remotely 公开远程岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='weworkremotely_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = WeWorkRemotelySource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
