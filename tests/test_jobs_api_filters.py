"""Server-side filters and pagination for GET /api/jobs."""

import pytest

import findjobs.api_server as api_server
import findjobs.storage as storage
from findjobs.api_server import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("findjobs.api_server.ROOT_DIR", tmp_path)
    app.config["TESTING"] = True
    api_server.jobs_store.clear()
    with app.test_client() as client:
        yield client


def _job(job_id, title, company, location, skills, description="", remote=""):
    row = {column: "" for column in storage.JOB_COLUMNS}
    row.update(
        {
            "job_id": job_id,
            "job_title": title,
            "company_name": company,
            "location": location,
            "skill_tags": skills,
            "job_description": description,
            "remote": remote,
        }
    )
    return row


@pytest.fixture()
def seeded(tmp_path):
    storage.upsert_jobs(
        tmp_path / "jobs.db",
        [
            _job(
                "j1",
                "Senior Python Engineer",
                "Acme",
                "Shanghai",
                "Python %> 5, AI | SQL %> 4, AI",
                "Build backend services",
                "true",
            ),
            _job(
                "j2",
                "Compiler Engineer",
                "Moonshot",
                "Beijing",
                "C++ %> 5, AI | Python %> 3, AI",
                "Work on the compiler",
                "false",
            ),
            _job(
                "j3",
                "前端工程师",
                "Acme",
                "Remote",
                "React %> 4, AI | TypeScript %> 4, AI",
                "负责前端开发",
                "yes",
            ),
        ],
    )
    return tmp_path


def test_jobs_without_filters_keep_all_results(client, seeded):
    resp = client.get("/api/jobs")

    assert resp.status_code == 200
    payload = resp.get_json()
    assert [job["id"] for job in payload["jobs"]] == ["j1", "j2", "j3"]
    assert payload["total"] == 3
    assert payload["unfiltered_total"] == 3
    assert payload["returned"] == 3


def test_q_requires_every_term_across_fields_and_skills(client, seeded):
    resp = client.get("/api/jobs?q=python+acme")

    assert resp.status_code == 200
    payload = resp.get_json()
    assert [job["id"] for job in payload["jobs"]] == ["j1"]
    assert payload["total"] == 1
    assert payload["unfiltered_total"] == 3
    assert payload["returned"] == 1

    # The second term can match a skill name rather than free text.
    resp = client.get("/api/jobs?q=COMPILER+c%2B%2B")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j2"]


def test_company_location_remote_and_skill_filters(client, seeded):
    resp = client.get("/api/jobs?company=acme")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j1", "j3"]

    resp = client.get("/api/jobs?location=bei")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j2"]

    resp = client.get("/api/jobs?remote=true")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j1", "j3"]

    resp = client.get("/api/jobs?remote=0")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j2"]

    resp = client.get("/api/jobs?skill=python")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j1", "j2"]

    resp = client.get("/api/jobs?skill=python&company=acme")
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j1"]


def test_filtered_get_does_not_shrink_jobs_store(client, seeded):
    resp = client.get("/api/jobs?company=acme")

    assert resp.status_code == 200
    assert [job["id"] for job in resp.get_json()["jobs"]] == ["j1", "j3"]
    assert len(api_server.jobs_store) == 3


def test_limit_and_offset_paginate_without_changing_total(client, seeded):
    resp = client.get("/api/jobs?limit=2&offset=1")

    assert resp.status_code == 200
    payload = resp.get_json()
    assert [job["id"] for job in payload["jobs"]] == ["j2", "j3"]
    assert payload["total"] == 3
    assert payload["returned"] == 2

    resp = client.get("/api/jobs?company=acme&limit=1")
    payload = resp.get_json()
    assert [job["id"] for job in payload["jobs"]] == ["j1"]
    assert payload["total"] == 2
    assert payload["returned"] == 1

    resp = client.get("/api/jobs?offset=10")
    payload = resp.get_json()
    assert payload["jobs"] == []
    assert payload["total"] == 3
    assert payload["returned"] == 0


@pytest.mark.parametrize(
    "query",
    [
        "remote=maybe",
        "limit=0",
        "limit=-1",
        "limit=abc",
        "offset=-1",
        "offset=abc",
    ],
)
def test_invalid_filter_values_return_400(client, seeded, query):
    resp = client.get(f"/api/jobs?{query}")

    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_empty_filter_values_are_ignored(client, seeded):
    resp = client.get("/api/jobs?q=&company=&location=&skill=&remote=&limit=&offset=")

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["total"] == 3
    assert payload["returned"] == 3
