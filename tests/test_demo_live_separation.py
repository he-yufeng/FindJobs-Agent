"""Demo and live runs keep separate databases and bundled demo data resolves.

The zero-key demo is part of the README promise and has to work from an
installed wheel too. These tests pin the two boundaries: demo mode only
reads and seeds ``jobs.demo.db`` and never touches the live ``jobs.db``;
the bundled fixtures resolve through ``findjobs.runtime`` from the package.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

import findjobs.api_server as api_server
import findjobs.storage as storage
from findjobs import runtime
from findjobs.demo_data import load_sample_jobs, seed_demo_data
from findjobs.demo_llm import DemoLLM


def _offline(*args, **kwargs):
    raise AssertionError("demo setup must not call the network")


def _client_for(tmp_path, monkeypatch, *, demo: bool, env_db: str | None = None):
    monkeypatch.setattr("requests.post", _offline)
    monkeypatch.setattr("findjobs.api_server.ROOT_DIR", tmp_path)
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(exist_ok=True)
    monkeypatch.setattr("findjobs.api_server.UPLOAD_FOLDER", upload_dir)
    monkeypatch.setattr(api_server.resume_parser, "llm", DemoLLM())
    monkeypatch.setattr(api_server.interview_agent, "llm", DemoLLM())
    if demo:
        monkeypatch.setenv("FINDJOBS_DEMO", "1")
    else:
        monkeypatch.delenv("FINDJOBS_DEMO", raising=False)
    if env_db is None:
        monkeypatch.delenv("FINDJOBS_DB", raising=False)
    else:
        monkeypatch.setenv("FINDJOBS_DB", env_db)
    api_server.jobs_store.clear()
    api_server.app.config["TESTING"] = True
    return api_server.app.test_client()


def _sentinel_row(job_id: str) -> dict:
    return {
        "job_id": job_id,
        "job_title": "Live-only sentinel",
        "company_name": "Sentinel Co",
        "job_description": "live row",
        "skill_tags": "Python,3,AI",
        "location": "Remote",
        "apply_url": "https://example.test/live",
    }


def test_bundled_data_resources_exist_in_package():
    assert runtime.data_path("sample_jobs.json").is_file()
    assert runtime.data_path("sample_resume.pdf").read_bytes().startswith(b"%PDF")
    assert runtime.data_path("all_labels.csv").is_file()
    assert runtime.data_path("tech_taxonomy.json").is_file()
    assert len(load_sample_jobs()) >= 50


def test_resume_parser_loads_bundled_labels():
    from findjobs.resume_parser import ResumeParser

    parser = ResumeParser()
    assert parser.all_tags, "bundled all_labels.csv should populate the tag set"


def test_resolve_db_path_separates_demo_and_live(tmp_path, monkeypatch):
    monkeypatch.delenv("FINDJOBS_DB", raising=False)
    assert runtime.resolve_db_path(tmp_path, demo=False) == tmp_path / "jobs.db"
    assert runtime.resolve_db_path(tmp_path, demo=True) == tmp_path / "jobs.demo.db"
    monkeypatch.setenv("FINDJOBS_DB", str(tmp_path / "custom.db"))
    assert runtime.resolve_db_path(tmp_path, demo=False) == tmp_path / "custom.db"
    assert runtime.resolve_db_path(tmp_path, demo=True) == tmp_path / "custom.db"


def test_demo_seed_never_touches_live_database(tmp_path, monkeypatch):
    live_db = tmp_path / "jobs.db"
    storage.upsert_jobs(live_db, [_sentinel_row("live-1")])
    before = live_db.read_bytes()

    with _client_for(tmp_path, monkeypatch, demo=True) as client:
        body = client.get("/api/jobs").get_json()
        assert body["total"] == len(load_sample_jobs())
        health = client.get("/api/health").get_json()
        assert health["demo"] is True and health["mode"] == "demo"
        assert health["database"] == "jobs.demo.db"

    assert storage.count_jobs(tmp_path / "jobs.demo.db") == len(load_sample_jobs())
    assert storage.count_jobs(live_db) == 1
    assert live_db.read_bytes() == before, "demo reads/writes must leave the live database byte-identical"


def test_demo_seeds_even_when_live_database_is_populated(tmp_path, monkeypatch):
    storage.upsert_jobs(tmp_path / "jobs.db", [_sentinel_row("live-1")])

    with _client_for(tmp_path, monkeypatch, demo=True) as client:
        body = client.get("/api/jobs").get_json()
        assert body["total"] == len(load_sample_jobs())
        assert all(job["id"] != "live-1" for job in body["jobs"])


def test_live_mode_never_reads_or_seeds_demo_database(tmp_path, monkeypatch):
    seed_demo_data(tmp_path / "jobs.demo.db")
    demo_before = (tmp_path / "jobs.demo.db").read_bytes()

    with _client_for(tmp_path, monkeypatch, demo=False) as client:
        body = client.get("/api/jobs").get_json()
        assert body.get("jobs") == []
        assert "data_source" not in body
        health = client.get("/api/health").get_json()
        assert health["demo"] is False and health["mode"] == "live"
        assert health["database"] == "jobs.db"

    assert not (tmp_path / "jobs.db").exists()
    assert (tmp_path / "jobs.demo.db").read_bytes() == demo_before


def test_findjobs_db_override_applies_to_demo(tmp_path, monkeypatch):
    custom = tmp_path / "custom-demo.db"
    with _client_for(tmp_path, monkeypatch, demo=True, env_db=str(custom)) as client:
        assert client.get("/api/health").get_json()["database"] == "custom-demo.db"
        body = client.get("/api/jobs").get_json()
        assert body["total"] == len(load_sample_jobs())

    assert storage.count_jobs(custom) == len(load_sample_jobs())
    assert not (tmp_path / "jobs.demo.db").exists()
    assert not (tmp_path / "jobs.db").exists()


def test_cli_demo_flag_sets_isolated_demo_and_seeds(tmp_path, monkeypatch):
    calls = {}
    monkeypatch.setattr(api_server.app, "run", lambda **kwargs: calls.update(kwargs))
    old_demo = os.environ.pop("FINDJOBS_DEMO", None)
    old_db = os.environ.pop("FINDJOBS_DB", None)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setattr("findjobs.api_server.ROOT_DIR", tmp_path)
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr("findjobs.api_server.UPLOAD_FOLDER", upload_dir)
    old_parser_llm = api_server.resume_parser.llm
    old_agent_llm = api_server.interview_agent.llm
    monkeypatch.setattr("requests.post", _offline)
    try:
        api_server.main(["--demo", "--port", "5123"])
        assert isinstance(api_server.resume_parser.llm, DemoLLM)
        assert isinstance(api_server.interview_agent.llm, DemoLLM)
    finally:
        api_server.resume_parser.llm = old_parser_llm
        api_server.interview_agent.llm = old_agent_llm
        os.environ.pop("FINDJOBS_DEMO", None)
        os.environ.pop("FINDJOBS_DB", None)
        if old_demo is not None:
            os.environ["FINDJOBS_DEMO"] = old_demo
        if old_db is not None:
            os.environ["FINDJOBS_DB"] = old_db

    assert calls == {"host": "0.0.0.0", "port": 5123, "debug": False}
    assert storage.count_jobs(tmp_path / "jobs.demo.db") == len(load_sample_jobs())
    assert not (tmp_path / "jobs.db").exists()


def test_cli_db_flag_overrides_database_before_seeding(tmp_path, monkeypatch):
    calls = {}
    monkeypatch.setattr(api_server.app, "run", lambda **kwargs: calls.update(kwargs))
    old_demo = os.environ.pop("FINDJOBS_DEMO", None)
    old_db = os.environ.pop("FINDJOBS_DB", None)
    monkeypatch.setattr("findjobs.api_server.ROOT_DIR", tmp_path)
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr("findjobs.api_server.UPLOAD_FOLDER", upload_dir)
    old_parser_llm = api_server.resume_parser.llm
    old_agent_llm = api_server.interview_agent.llm
    monkeypatch.setattr("requests.post", _offline)
    custom = tmp_path / "cli-custom.db"
    try:
        api_server.main(["--demo", "--db", str(custom)])
    finally:
        api_server.resume_parser.llm = old_parser_llm
        api_server.interview_agent.llm = old_agent_llm
        os.environ.pop("FINDJOBS_DEMO", None)
        os.environ.pop("FINDJOBS_DB", None)
        if old_demo is not None:
            os.environ["FINDJOBS_DEMO"] = old_demo
        if old_db is not None:
            os.environ["FINDJOBS_DB"] = old_db

    assert calls["port"] == 5000
    assert storage.count_jobs(custom) == len(load_sample_jobs())
    assert not (tmp_path / "jobs.demo.db").exists()
    assert not (tmp_path / "jobs.db").exists()
