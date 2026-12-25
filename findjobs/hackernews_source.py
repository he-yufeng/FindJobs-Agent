#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hacker News “Ask HN: Who is hiring?” 公开岗位源适配器

Hacker News 每月由 whoishiring 账号发帖，Algolia 公开搜索与条目 API 免 key：
GET https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring
GET https://hn.algolia.com/api/v1/items/{thread_id}

线程里的顶层评论按常见格式 `Company | Role | Location | ...` 写成 HTML，
也经常只有一句话加招聘链接。适配器把每条顶层评论归一到一个岗位：第一段
按 `|` 拆出公司、职位与地点（不足时职位取首段、公司留空），全文清理为
纯文本，第一个外部 http(s) 链接作为申请链接（没有时指向 HN 评论），
source_url 始终保留 HN 评论链接。缺失字段留空，不猜。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import html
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

HN_SEARCH_URL = 'https://hn.algolia.com/api/v1/search_by_date'
HN_ITEM_URL_TEMPLATE = 'https://hn.algolia.com/api/v1/items/{thread_id}'
HN_COMMENT_URL_TEMPLATE = 'https://news.ycombinator.com/item?id={comment_id}'
HN_UA = 'FindJobs-Agent/hackernews-source (+https://github.com/he-yufeng/FindJobs-Agent)'

_P_RE = re.compile(r'</?p\s*>', re.IGNORECASE)
_BR_RE = re.compile(r'<br\s*/?>', re.IGNORECASE)
_TAG_RE = re.compile(r'<[^>]+>')
_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
_WS_RE = re.compile(r'\s+')
_REMOTE_RE = re.compile(r'\bremote\b', re.IGNORECASE)
_HYBRID_RE = re.compile(r'\bhybrid\b', re.IGNORECASE)
_ONSITE_RE = re.compile(r'\b(?:on[- ]?site|onsite|in[- ]office|in person)\b', re.IGNORECASE)
_JOB_TYPE_RE = re.compile(
    r'\b(full[- ]time|part[- ]time|contract(?:or)?|intern(?:ship)?|freelance)\b',
    re.IGNORECASE,
)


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
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _plain_text(raw: str) -> str:
    text = _P_RE.sub('\n', raw or '')
    text = _BR_RE.sub('\n', text)
    text = _TAG_RE.sub(' ', text)
    text = html.unescape(text)
    lines = (_WS_RE.sub(' ', line).strip() for line in text.splitlines())
    return '\n'.join(line for line in lines if line)


def _first_link(raw: str) -> str:
    for href in _HREF_RE.findall(html.unescape(raw or '')):
        url = html.unescape(href).strip()
        if url.startswith(('http://', 'https://')):
            return url
    return ''


def _is_workplace_text(text: str) -> bool:
    return bool(_REMOTE_RE.search(text) or _HYBRID_RE.search(text) or _ONSITE_RE.search(text))


def _is_job_type_text(text: str) -> bool:
    return _JOB_TYPE_RE.fullmatch(text.strip()) is not None


def _header(text: str) -> tuple[str, str, str, str]:
    first_line = text.split('\n', 1)[0].strip()
    parts = [part.strip() for part in first_line.split('|') if part.strip()]
    if len(parts) >= 2:
        company = parts[0]
        if _is_workplace_text(parts[1]) or _is_job_type_text(parts[1]):
            title, location = first_line, parts[2] if len(parts) >= 3 else ''
        elif (len(parts) == 3 and _is_job_type_text(parts[2])) or (
            len(parts) >= 4 and _is_job_type_text(parts[2]) and not _is_job_type_text(parts[-1])
        ):
            title, location = first_line, parts[1]
        else:
            title = parts[1]
            location = parts[2] if len(parts) >= 3 else ''
    else:
        company, title, location = '', first_line, ''
    return company, title[:240].rstrip(), location, first_line


def _workplace(first_line: str) -> tuple[str, bool]:
    if _REMOTE_RE.search(first_line):
        return 'remote', True
    if _HYBRID_RE.search(first_line):
        return 'hybrid', False
    if _ONSITE_RE.search(first_line):
        return 'on_site', False
    return '', False


def _job_type(first_line: str) -> str:
    match = _JOB_TYPE_RE.search(first_line)
    return match.group(1) if match else ''


def _normalize_comment(comment: Dict[str, Any], thread_id: str) -> Optional[Dict[str, Any]]:
    raw = _string(comment.get('text'))
    if not raw:
        return None
    comment_id = _string(str(comment.get('objectID') or comment.get('id') or ''))
    if not comment_id:
        return None
    text = _plain_text(raw)
    if not text:
        return None
    company, title, location, first_line = _header(text)
    if not title:
        return None
    workplace, remote = _workplace(first_line)
    source_url = HN_COMMENT_URL_TEMPLATE.format(comment_id=comment_id)
    return canonicalize({
        'company_name': company,
        'job_title': title,
        'job_id': f'HN_{comment_id}',
        'category': '',
        'location': location,
        'job_type': _job_type(first_line),
        'job_description': text,
        'job_requirements': '',
        'apply_url': _first_link(raw) or source_url,
        'source_url': source_url,
        'publication_date': _iso_time(comment.get('created_at')),
        'workplace_type': workplace,
        'remote': remote,
        'thread_id': str(thread_id),
        'comment_id': comment_id,
    })


class HackerNewsSource:
    """Hacker News 每月 “Ask HN: Who is hiring?” 公开帖子源（免 key）。"""

    name = 'hackernews'

    def __init__(
        self,
        limit: int = 100,
        thread_id: Optional[str] = None,
        timeout: int = 60,
        max_retries: int = 3,
        request_interval: float = 1.0,
        session: Optional[requests.Session] = None,
    ):
        self.limit = limit
        self.thread_id = (thread_id or '').strip() or None
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.request_interval = request_interval
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': HN_UA})

    def _request_json(self, url: str, params: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.warning(
                    f'hackernews 请求异常 {exc}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                logger.warning(
                    f'hackernews 返回 {resp.status_code}，第 {attempt}/{self.max_retries} 次重试'
                )
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if resp.status_code != 200:
                logger.error(f'hackernews 返回 {resp.status_code}，不重试，跳过该源')
                return None
            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning(f'hackernews 响应不是合法 JSON（{exc}），重试')
                if attempt < self.max_retries:
                    time.sleep(self.request_interval * attempt)
                continue
            if not isinstance(payload, dict):
                logger.warning('hackernews 响应格式异常，跳过该源')
                return None
            return payload
        logger.error('hackernews 重试耗尽，跳过该源')
        return None

    def _latest_thread_id(self) -> Optional[str]:
        payload = self._request_json(
            HN_SEARCH_URL,
            params={'tags': 'story,author_whoishiring', 'hitsPerPage': 20},
        )
        if not payload:
            return None
        for hit in payload.get('hits') or []:
            if not isinstance(hit, dict):
                continue
            title = _string(hit.get('title'))
            if title.lower().startswith('ask hn: who is hiring?'):
                thread_id = _string(str(hit.get('objectID') or hit.get('story_id') or ''))
                if thread_id:
                    return thread_id
        logger.error('hackernews 未找到最近的 Who is hiring? 线程')
        return None

    def fetch(self) -> List[Dict[str, Any]]:
        if self.limit <= 0:
            logger.info(f'hackernews 源: limit={self.limit}，跳过')
            return []
        thread_id = self.thread_id or self._latest_thread_id()
        if not thread_id:
            return []
        payload = self._request_json(HN_ITEM_URL_TEMPLATE.format(thread_id=thread_id))
        if not payload:
            return []
        children = payload.get('children')
        if not isinstance(children, list):
            logger.error(f'hackernews 线程 {thread_id} 缺少 children')
            return []
        jobs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        for comment in children:
            if not isinstance(comment, dict):
                continue
            comment_id = _string(str(comment.get('objectID') or comment.get('id') or ''))
            if not comment_id or comment_id in seen_ids:
                continue
            job = _normalize_comment(comment, thread_id)
            if job is None:
                continue
            seen_ids.add(comment_id)
            jobs.append(job)
            if len(jobs) >= self.limit:
                break
        logger.info(f'hackernews 源: 线程 {thread_id} 解析 {len(jobs)} 个岗位')
        return jobs


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description='Hacker News Who is hiring? 公开岗位源（免 API key）')
    parser.add_argument('-m', '--max', type=int, default=100, help='最大岗位数')
    parser.add_argument('--thread', default='', help='指定 HN 线程 item id；不填则取最近一期')
    parser.add_argument('-f', '--file', default='hackernews_jobs_raw.json', help='输出文件')
    args = parser.parse_args(argv)

    source = HackerNewsSource(limit=args.max, thread_id=args.thread or None)
    jobs = source.fetch()
    out = ROOT_DIR / args.file
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)
    logger.info(f'✅ {len(jobs)} 个岗位已保存到: {out}')


if __name__ == '__main__':
    main()
