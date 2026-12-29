"""Offline matching eval: fixture honesty, pinned rankings and failure reporting."""

from __future__ import annotations

import json

from evals.run_matching_eval import check_case, load_fixture, main, run_eval


def test_fixture_cases_are_well_formed() -> None:
    fixture = load_fixture()
    assert len(fixture) >= 5
    names = [case["name"] for case in fixture]
    assert len(names) == len(set(names))
    for case in fixture:
        assert case["note"].strip()
        job_ids = {job["id"] for job in case["jobs"]}
        assert case["expected_order"] == [*case["expected_order"]]
        assert set(case["expected_order"]) == job_ids
        assert set(case["expected"]) == job_ids
        for expected in case["expected"].values():
            assert 0 <= expected["match_score"] <= 100
            assert isinstance(expected["matched_skills"], list)
            assert isinstance(expected["missing_skills"], list)


def test_fixture_covers_ranking_and_matching_shapes() -> None:
    fixture = load_fixture()
    job_ids = {job["id"] for case in fixture for job in case["jobs"]}
    assert {"j-backend", "j-ml", "j-r", "j-fe", "j-two", "j-dup"} <= job_ids
    assert any("required_skills" in job and not job["skill_tags_raw"] for case in fixture for job in case["jobs"])
    assert any(" %> " in job["skill_tags_raw"] for case in fixture for job in case["jobs"])


def test_run_eval_passes_all_cases() -> None:
    report = run_eval()
    assert report["ok"], report["mismatches"]
    assert report["cases"] == len(load_fixture())
    assert report["checks"] > report["cases"]
    assert report["mismatches"] == []


def test_check_case_reports_order_and_field_mismatches() -> None:
    case = load_fixture()[0]
    broken = json.loads(json.dumps(case))
    broken["expected_order"] = list(reversed(broken["expected_order"]))
    broken["expected"]["j-backend"]["match_score"] = 1
    checks, mismatches = check_case(broken)
    assert checks >= 4
    fields = {item["field"] for item in mismatches}
    assert "expected_order" in fields
    assert "j-backend.match_score" in fields


def test_main_text_and_json_exit_codes(capsys) -> None:
    assert main([]) == 0
    text = capsys.readouterr().out
    assert "Matching eval OK:" in text
    assert main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
