import pytest

from scripts import crawl_snapshot


def test_snapshot_uses_only_api_sources(monkeypatch):
    def crawl(companies, output):
        assert companies == ["tencent", "netease", "bytedance", "amazon"]
        assert output == "latest_jobs.json"
        return [{"company_name": name} for name in ["腾讯", "网易", "字节跳动", "Amazon"]]

    monkeypatch.setattr(crawl_snapshot, "run_crawlers", crawl)
    crawl_snapshot.main()


@pytest.mark.parametrize("rows", [[], [{"company_name": "腾讯"}]])
def test_incomplete_snapshot_fails_before_upload(monkeypatch, rows):
    monkeypatch.setattr(crawl_snapshot, "run_crawlers", lambda *_: rows)
    with pytest.raises(SystemExit, match="amazon"):
        crawl_snapshot.main()
