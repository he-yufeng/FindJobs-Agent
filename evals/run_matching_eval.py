"""Matching eval: does the deterministic matcher rank and explain jobs as expected?

Tagging and interview already have hand-labeled fixtures; matching runs locally
without a model, so this eval runs offline on every pytest pass and from the
command line:

    python -m evals.run_matching_eval [--json]

Exit code is 1 when any expected order, score, skill set or top-gap list
differs from the fixture.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from findjobs.job_matcher import JobMatcher

FIXTURE = Path(__file__).with_name("matching_fixture.json")


def load_fixture(path: Path = FIXTURE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def check_case(case: dict, matcher: JobMatcher | None = None) -> tuple[int, list[dict]]:
    """Return (checks_run, mismatches) for one fixture case."""
    matcher = matcher or JobMatcher()
    matches = matcher.match_jobs(case["resume_skills"], case["jobs"])
    actual_order = [match["job_id"] for match in matches]
    by_id = {match["job_id"]: match for match in matches}
    mismatches: list[dict] = []
    checks = 1
    if actual_order != case["expected_order"]:
        mismatches.append(
            {
                "case": case["name"],
                "field": "expected_order",
                "expected": case["expected_order"],
                "actual": actual_order,
            }
        )
    for job_id, expected in case["expected"].items():
        got = by_id.get(job_id)
        for field in ("match_score", "matched_skills", "missing_skills"):
            checks += 1
            actual = None if got is None else got.get(field)
            if actual != expected[field]:
                mismatches.append(
                    {
                        "case": case["name"],
                        "field": f"{job_id}.{field}",
                        "expected": expected[field],
                        "actual": actual,
                    }
                )
    if "expected_gaps" in case:
        checks += 1
        actual_gaps = matcher.top_skill_gaps(matches, limit=len(case["expected_gaps"]))
        if actual_gaps != case["expected_gaps"]:
            mismatches.append(
                {
                    "case": case["name"],
                    "field": "top_skill_gaps",
                    "expected": case["expected_gaps"],
                    "actual": actual_gaps,
                }
            )
    return checks, mismatches


def run_eval(fixture: list[dict] | None = None) -> dict:
    cases = load_fixture() if fixture is None else fixture
    checks = 0
    mismatches: list[dict] = []
    matcher = JobMatcher()
    for case in cases:
        case_checks, case_mismatches = check_case(case, matcher)
        checks += case_checks
        mismatches.extend(case_mismatches)
    return {
        "ok": not mismatches,
        "cases": len(cases),
        "checks": checks,
        "mismatches": mismatches,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    args = parser.parse_args(argv)
    report = run_eval()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif report["ok"]:
        print(
            f"Matching eval OK: {report['cases']} cases, "
            f"{report['checks']} checks, 0 mismatches"
        )
    else:
        print(
            f"Matching eval FAILED: {len(report['mismatches'])} mismatch(es) "
            f"across {report['cases']} cases"
        )
        for item in report["mismatches"]:
            print(f"  {item['case']} {item['field']}: expected {item['expected']!r}, got {item['actual']!r}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
