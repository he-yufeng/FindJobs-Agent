"""Build a reviewable snapshot without changing data/ or calling an LLM."""

from collections import Counter

from findjobs.job_crawler_v2 import NAMES, run_crawlers

COMPANIES = ["tencent", "netease", "bytedance", "amazon"]


def main():
    rows = run_crawlers(COMPANIES, "latest_jobs.json")
    counts = Counter(row["company_name"] for row in rows)
    missing = [key for key in COMPANIES if not counts[NAMES[key]]]
    if missing:
        raise SystemExit(f"No jobs returned by: {', '.join(missing)}")


if __name__ == "__main__":
    main()
