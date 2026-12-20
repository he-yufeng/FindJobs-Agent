"""Structured job metadata storage, migration, API mapping and source wiring."""

import json
import sqlite3

import pandas as pd
import pytest

import findjobs.api_server as api_server
import findjobs.storage as storage
from findjobs.arbeitnow_source import ArbeitnowApiSource
from findjobs.himalayas_source import HimalayasApiSource
from findjobs.landingjobs_source import LandingJobsApiSource


def _row(i: int) -> dict:
    return {
        "job_id": f"job-{i}",
        "job_title": f"Title {i}",
        "company_name": "Acme",
        "job_description": "desc",
        "skill_tags": "Python , 4 , AI | SQL , 3 , AI",
        "location": "Remote",
        "job_level1": "tech",
        "job_level2": "backend",
        "min_degree": "bachelor",
        "degree_priority": "preferred",
        "major_requirement_text": "CS",
        "apply_url": "https://example.com/apply",
        "source_url": "https://example.com/post",
        "category": "engineering",
        "job_requirements": "3+ years",
        "salary": "USD 48000-60000 annual",
        "publication_date": "2026-12-18T01:52:49Z",
        "expiry_date": "2027-02-16T01:52:49Z",
        "remote": True,
        "workplace_type": "remote",
        "seniority": ["Mid-level", "Senior"],
    }


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(api_server, "ROOT_DIR", tmp_path)
    api_server.app.config["TESTING"] = True
    return api_server.app.test_client()


def test_load_jobs_migrates_legacy_jobs_table(tmp_path):
    db = tmp_path / "jobs.db"
    old_columns = [
        "job_id", "job_title", "company_name", "job_description", "skill_tags",
        "location", "job_level1", "job_level2", "min_degree", "degree_priority",
        "major_requirement_text", "apply_url", "source_url", "category",
        "job_requirements",
    ]
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE jobs ("
            + ", ".join(
                f"{column} TEXT" + (" PRIMARY KEY" if column == "job_id" else "")
                for column in old_columns
            )
            + ")"
        )
        values = {
            "job_id": "legacy-1",
            "job_title": "Legacy Job",
            "company_name": "OldCo",
            "skill_tags": "Python , 4 , AI",
        }
        conn.execute(
            f"INSERT INTO jobs ({', '.join(old_columns)}) "
            f"VALUES ({', '.join(['?'] * len(old_columns))})",
            [values.get(column, "") for column in old_columns],
        )

    loaded = storage.load_jobs(db)

    assert len(loaded) == 1
    assert loaded[0]["job_title"] == "Legacy Job"
    assert loaded[0]["salary"] == ""
    assert loaded[0]["publication_date"] == ""
    assert loaded[0]["remote"] == ""

    updated = _row(1)
    updated["job_id"] = "legacy-1"
    storage.upsert_jobs(db, [updated])
    assert storage.load_jobs(db)[0]["salary"] == "USD 48000-60000 annual"


def test_upsert_jobs_roundtrips_metadata_cells(tmp_path):
    db = tmp_path / "jobs.db"
    storage.upsert_jobs(db, [_row(1)])

    row = storage.load_jobs(db)[0]

    assert row["salary"] == "USD 48000-60000 annual"
    assert row["publication_date"] == "2026-12-18T01:52:49Z"
    assert row["expiry_date"] == "2027-02-16T01:52:49Z"
    assert row["remote"] == "true"
    assert row["workplace_type"] == "remote"
    assert row["seniority"] == "Mid-level, Senior"


def test_api_jobs_exposes_metadata_fields(api, tmp_path):
    storage.upsert_jobs(tmp_path / "jobs.db", [_row(1)])

    resp = api.get("/api/jobs")

    assert resp.status_code == 200
    job = resp.get_json()["jobs"][0]
    assert job["salary_range"] == "USD 48000-60000 annual"
    assert job["posted_date"] == "2026-12-18"
    assert job["publication_date"] == "2026-12-18T01:52:49Z"
    assert job["expiry_date"] == "2027-02-16T01:52:49Z"
    assert job["remote"] is True
    assert job["workplace_type"] == "remote"
    assert job["seniority"] == "Mid-level, Senior"


def test_api_jobs_falls_back_when_metadata_missing(api, tmp_path):
    legacy = _row(1)
    for key in ("salary", "publication_date", "expiry_date", "remote", "workplace_type", "seniority"):
        legacy.pop(key)
    storage.upsert_jobs(tmp_path / "jobs.db", [legacy])

    job = api.get("/api/jobs").get_json()["jobs"][0]

    assert job["salary_range"] == "面议"
    assert job["posted_date"] == ""
    assert job["remote"] is False


def test_himalayas_metadata_roundtrips_through_storage_and_api(api, tmp_path):
    raw = {
        "title": "Backend Engineer",
        "companyName": "Imagemaker",
        "employmentType": "Full Time",
        "minSalary": 48000,
        "maxSalary": 60000,
        "salaryPeriod": "annual",
        "seniority": ["Mid-level"],
        "currency": "USD",
        "locationRestrictions": ["United States"],
        "categories": ["Developer"],
        "description": "<p>Build APIs</p>",
        "pubDate": 1797558769,
        "expiryDate": 1802742769,
        "applicationLink": "https://himalayas.app/companies/imagemaker/jobs/backend",
        "guid": "https://himalayas.app/companies/imagemaker/jobs/backend",
    }
    job = HimalayasApiSource._normalize(raw)
    storage.upsert_jobs(tmp_path / "jobs.db", [job])

    payload = api.get("/api/jobs").get_json()["jobs"][0]

    assert payload["salary_range"] == "USD 48000-60000 annual"
    assert payload["posted_date"] == "2026-12-18"
    assert payload["remote"] is True
    assert payload["workplace_type"] == "remote"
    assert payload["seniority"] == "Mid-level"


def test_arbeitnow_metadata_roundtrips_through_storage_and_api(api, tmp_path):
    raw = {
        "slug": "senior-backend-123",
        "company_name": "Acme GmbH",
        "title": "Senior Backend Engineer",
        "description": "<p>Build APIs</p>",
        "remote": True,
        "url": "https://www.arbeitnow.com/jobs/companies/acme/senior-backend-123",
        "tags": ["Software Development", "Remote"],
        "job_types": ["Full Time"],
        "location": "Berlin",
        "created_at": 1797544527,
    }
    job = ArbeitnowApiSource._normalize(raw)
    storage.upsert_jobs(tmp_path / "jobs.db", [job])

    payload = api.get("/api/jobs").get_json()["jobs"][0]

    assert payload["posted_date"] == "2026-12-17"
    assert payload["remote"] is True
    assert payload["salary_range"] == "面议"


def test_landingjobs_metadata_roundtrips_through_storage_and_api(api, tmp_path):
    raw = {
        "id": 19066,
        "title": "Senior Backend Engineer",
        "role_description": "<p>Build APIs</p>",
        "main_requirements": "<p>Python and SQL</p>",
        "remote": True,
        "type": "Full-time",
        "tags": ["Python", "SQL"],
        "currency_code": "EUR",
        "gross_salary_low": 50000,
        "gross_salary_high": 67000,
        "published_at": "2026-12-18T01:00:00Z",
        "expires_at": "2027-03-02",
        "url": "https://landing.jobs/at/inscale/senior-backend-engineer",
        "locations": [{"city": "Lisbon", "country_code": "PT"}],
    }
    job = LandingJobsApiSource._normalize(raw)
    storage.upsert_jobs(tmp_path / "jobs.db", [job])

    payload = api.get("/api/jobs").get_json()["jobs"][0]

    assert payload["company"] == "inscale"
    assert payload["salary_range"] == "EUR 50000-67000 year"
    assert payload["posted_date"] == "2026-12-18"
    assert payload["remote"] is True
    assert payload["workplace_type"] == "remote"


def test_step3_json_export_preserves_metadata(tmp_path, monkeypatch):
    import findjobs.pipeline as pipeline

    monkeypatch.setattr(pipeline, "ROOT_DIR", tmp_path)
    row = _row(1)
    pd.DataFrame([row]).to_csv(tmp_path / "jobs_enriched.csv", index=False)

    result = pipeline.step3_prepare_for_website()

    assert result["success"] is True
    jobs = json.loads((tmp_path / "all_companies_jobs.json").read_text(encoding="utf-8"))
    assert jobs[0]["salary"] == "USD 48000-60000 annual"
    assert jobs[0]["publication_date"] == "2026-12-18T01:52:49Z"
    assert jobs[0]["remote"] == "true"
    assert jobs[0]["workplace_type"] == "remote"
    assert jobs[0]["seniority"] == "Mid-level, Senior"
