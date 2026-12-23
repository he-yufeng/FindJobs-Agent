#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jobspresso 公开远程岗位源适配器

公开 RSS（免 key，最新 20 条、无分页）：
GET https://jobspresso.co/feed/?post_type=job_listing

每条 item 的 title 是职位标题，dc:creator 形如
`Company<br>⚲&nbsp;United States`（`<br>` 前是公司，`⚲` 后是地点），
link/guid 指向规范岗位页，pubDate 是 RFC 2822 时间，content:encoded 是完整
HTML 描述（description 只有摘要），mrss:content 给公司 logo，post-id 是稳定 ID。
岗位全部是远程，无需详情补齐；source_url/apply_url 都指向规范岗位链接。
"""

from __future__ import annotations

import argparse
from datetime import timezone
from email.utils import parsedate_to_datetime
import html
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import xml.etree.ElementTree as ET

import requests

from .greenhouse_source import clean_html
from .job_source import canonicalize

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent

JOBSPRESSO_RSS_URL = 'https://jobspresso.co/feed/?post_type=job_listing'
JOBSPRESSO_UA = 'FindJobs-Agent/jobspresso-source (+https://github.com/he-yufeng/FindJobs-Agent)'
_DC_CREATOR = '{http://purl.org/dc/elements/1.1/}creator'
_CONTENT_ENCODED = '{http://purl.org/rss/1.0/modules/content/}encoded'
_MEDIA_CONTENT = '{http://search.yahoo.com/mrss/}content'
_POST_ID = '{com-wordpress:feed-additions:1}post-id'

_BR_RE = re.compile(r'<br\s*/?>', re.IGNORECASE)
_TAG_RE = re.compile(r'<[^>]+>')


def _child_text(item: ET.Element, tag: str) -> str:
    node = item.find(tag)
    if node is None or node.text is None:
        return ''
    return node.text.strip()


def _clean_text(value: str) -> str:
    text = _TAG_RE.sub(' ', value or '')
    return re.sub(r'\s+', ' ', html.unescape(text)).strip()


def _split_creator(value: str) -> tuple[str, str]:
    """dc:creator 形如 `Company<br>⚲&nbsp;United States`，拆成公司与地点。"""
    parts = _BR_RE.split(value or '', maxsplit=1)
    company = _clean_text(parts[0]) if parts else ''
    location = ''
    if len(parts) > 1:
        location = _clean_text(parts[1]).lstrip('⚲').strip()
    return company, location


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


class JobspressoSource:
    """Jobspresso 公开远程岗位源（免 key RSS 列表）。"""

    name = 'jobspresso'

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
        self.session.headers.update({'User-Agent': JOBSPRESSO_UA})

    def _request_feed(self) -> Optional[ET.Element]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(JOBSPRESSO_RSS_URL, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(
                    f'jobspresso 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'jobspresso 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'jobspresso 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                return _parse_feed(resp.content)
            except ET.ParseError as exc:
                logger.warning(
                    f'jobspresso RSS 解析失败（{exc}），第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
        logger.error('jobspresso 重试耗尽，跳过该源')
        return None

    @staticmethod
    def _normalize(item: ET.Element) -> Dict[str, Any]:
        raw_title = _child_text(item, 'title')
        company, location = _split_creator(_child_text(item, _DC_CREATOR))
        guid = _child_text(item, 'guid')
        link = _child_text(item, 'link')
        canonical_url = guid or link
        post_id = _child_text(item, _POST_ID)
        slug = _job_slug(guid, link)
        description = _child_text(item, _CONTENT_ENCODED) or _child_text(item, 'description')
        logo_node = item.find(_MEDIA_CONTENT)
        logo = (logo_node.get('url') or '').strip() if logo_node is not None else ''
        identity = post_id or slug
        return canonicalize({
            'company_name': company,
            'job_title': raw_title,
            'job_id': f'JOBSPRESSO_{identity}' if identity else '',
            'category': '',
            'location': location,
            'job_type': '',
            'job_description': clean_html(description),
            'job_requirements': '',
            'apply_url': canonical_url,
            'source_url': canonical_url or JOBSPRESSO_RSS_URL,
            'publication_date': _rfc2822_time(_child_text(item, 'pubDate')),
            'remote': True,
            'workplace_type': 'remote',
            'company_logo': logo,
        })

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'jobspresso 源: limit={self.limit}，跳过')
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
        logger.info(f'jobspresso 源: {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Jobspresso 公开远程岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=300, help='最大岗位数')
    parser.add_argument('-f', '--file', default='jobspresso_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = JobspressoSource(limit=args.max)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
