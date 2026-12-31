from unittest.mock import Mock

import pytest
import requests

from findjobs.job_source import CANONICAL_KEYS, all_sources
from findjobs.thejobsapi_source import FEED, TheJobsApiSource, normalize

ROW = {
    "id": 3,
    "title": "Developer",
    "organization": "Example",
    "url": "https://example.org/job/3",
    "country": "US",
    "status": "active",
    "description_text": "Write tests",
    "locations": [{"label": "NY"}, {"label": "NY"}, None],
}


def page(rows, cursor=None):
    response = Mock()
    response.json.return_value = {"jobs": rows, "next_cursor": cursor}
    return response


def test_optional_feed(monkeypatch):
    assert "thejobsapi" not in [s.name for s in all_sources()]
    source = all_sources(thejobsapi=2)[-1]
    assert source.name == "thejobsapi"
    get = Mock(
        side_effect=[page([ROW, ROW], "next"), page([dict(ROW, id=4), dict(ROW, id=5)])]
    )
    monkeypatch.setattr(requests, "get", get)
    rows = source.fetch()
    assert [r["job_id"] for r in rows] == ["THEJOBSAPI_3", "THEJOBSAPI_4"]
    assert set(CANONICAL_KEYS) <= rows[0].keys()
    assert rows[0]["location"] == "NY"
    assert rows[0]["apply_url"] == ROW["url"]
    assert rows[0]["job_description"] == ROW["description_text"]
    get.assert_called_with(FEED, params={"limit": 2, "cursor": "next"}, timeout=20)


@pytest.mark.parametrize(
    "change",
    [
        {"country": "CA"},
        {"status": "expired"},
        {"title": " "},
        {"id": None},
        {"url": "javascript:void(0)"},
        {"url": "https://["},
        {"organization": None},
    ],
)
def test_invalid_rows(change):
    assert normalize(ROW | change) is None


@pytest.mark.parametrize(
    "second", [requests.Timeout(), page([ROW], "same"), page(None)]
)
def test_keep_previous_page_and_stop(monkeypatch, second):
    get = Mock(side_effect=[page([ROW], "same"), second])
    monkeypatch.setattr(requests, "get", get)
    assert TheJobsApiSource(0).fetch() == []
    assert TheJobsApiSource(500).fetch() == [normalize(ROW)]
    assert get.call_count == 2
