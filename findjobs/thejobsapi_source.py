"""The Jobs API 的美国岗位公开日更数据源（免 key）。"""

import logging
from urllib.parse import urlsplit

import requests

from .job_source import canonicalize

logger = logging.getLogger(__name__)
FEED = "https://api.thejobsapi.com/v1/demo/jobs"


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def normalize(row):
    if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] <= 0:
        return None
    title = _text(row.get("title"))
    company = _text(row.get("organization"))
    url = _text(row.get("url"))
    try:
        link = urlsplit(url)
    except ValueError:
        return None
    if not title or not company or link.scheme != "https" or not link.hostname:
        return None
    if row.get("country") != "US" or row.get("status") != "active":
        return None
    locations = row.get("locations")
    labels = (
        [_text(item.get("label")) for item in locations if isinstance(item, dict)]
        if isinstance(locations, list)
        else []
    )
    return canonicalize(
        {
            "company_name": company,
            "job_title": title,
            "job_id": f"THEJOBSAPI_{row['id']}",
            "location": " / ".join(dict.fromkeys(filter(None, labels))),
            "job_description": _text(row.get("description_text")),
            "apply_url": url,
            "source_url": url,
        }
    )


class TheJobsApiSource:
    name = "thejobsapi"

    def __init__(self, limit=100):
        self.limit = max(0, min(limit, 500))

    def fetch(self):
        jobs = {}
        params = {"limit": min(self.limit, 100)}
        seen = set()
        for _ in range(5):
            if len(jobs) >= self.limit:
                break
            try:
                response = requests.get(FEED, params=params, timeout=20)
                response.raise_for_status()
                page = response.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning("The Jobs API: %s", exc)
                break
            if not isinstance(page, dict) or not isinstance(page.get("jobs"), list):
                logger.warning("The Jobs API: invalid feed response")
                break
            for row in page["jobs"]:
                job = normalize(row)
                if job:
                    jobs.setdefault(job["job_id"], job)
                if len(jobs) == self.limit:
                    break
            cursor = _text(page.get("next_cursor"))
            if not cursor or cursor in seen or not page["jobs"]:
                break
            seen.add(cursor)
            params["cursor"] = cursor
        return list(jobs.values())
