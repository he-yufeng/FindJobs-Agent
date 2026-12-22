import csv
import io
import json
import sqlite3
from datetime import date, datetime, timezone

import pytest

import findjobs.storage as storage
from findjobs.api_server import app


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "jobs.db"


def test_set_and_load_applications_orders_newest_first(db_path):
    storage.set_application_status(db_path, "j1", "bookmarked")
    storage.set_application_status(db_path, "j2", "applied", note="referral")
    storage.set_application_status(db_path, "j1", "interview")

    items = storage.load_applications(db_path)

    assert [i["job_id"] for i in items] == ["j1", "j2"]
    assert items[0]["status"] == "interview"
    assert items[1]["note"] == "referral"


def test_unknown_status_rejected_without_writing(db_path):
    with pytest.raises(ValueError, match="unknown application status"):
        storage.set_application_status(db_path, "j1", "ghosted")
    assert storage.load_applications(db_path) == []


def test_delete_application_reports_whether_it_existed(db_path):
    assert storage.delete_application(db_path, "ghost") is False
    storage.set_application_status(db_path, "j1", "applied")
    assert storage.delete_application(db_path, "j1") is True
    assert storage.delete_application(db_path, "j1") is False


def test_load_applications_missing_db_is_empty(tmp_path):
    assert storage.load_applications(tmp_path / "nope.db") == []


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("findjobs.api_server.ROOT_DIR", tmp_path)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _seed_job(db_file, job_id="j1", title="编译器工程师", company="Moonshot"):
    row = {col: "" for col in storage.JOB_COLUMNS}
    row.update({"job_id": job_id, "job_title": title, "company_name": company})
    storage.upsert_jobs(db_file, [row])


def test_put_then_get_roundtrips_with_job_title(client, tmp_path):
    _seed_job(tmp_path / "jobs.db")

    resp = client.put("/api/applications/j1", json={"status": "applied", "note": "官网投的"})
    assert resp.status_code == 200

    resp = client.get("/api/applications")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    assert len(body["applications"]) == 1
    item = body["applications"][0]
    assert item["status"] == "applied"
    assert item["job_title"] == "编译器工程师"
    assert item["company_name"] == "Moonshot"
    assert set(body["statuses"]) == set(storage.APPLICATION_STATUSES)


def test_put_unknown_status_is_400_with_allowed_list(client):
    resp = client.put("/api/applications/j1", json={"status": "ghosted"})
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["success"] is False
    assert set(body["statuses"]) == set(storage.APPLICATION_STATUSES)


def test_delete_roundtrip(client, tmp_path):
    client.put("/api/applications/j1", json={"status": "bookmarked"})
    resp = client.delete("/api/applications/j1")
    assert resp.get_json()["removed"] is True
    resp = client.delete("/api/applications/j1")
    assert resp.get_json()["removed"] is False


def test_legacy_schema_migrates_without_losing_application(db_path):
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE applications ("
            "job_id TEXT PRIMARY KEY, status TEXT NOT NULL, "
            "note TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO applications VALUES (?, ?, ?, ?)",
            ("legacy", "applied", "keep me", "2026-12-01T00:00:00+00:00"),
        )

    storage.init_db(db_path)

    items = storage.load_applications(db_path)
    assert len(items) == 1
    assert items[0]["job_id"] == "legacy"
    assert items[0]["note"] == "keep me"
    assert items[0]["follow_up_at"] is None


def test_follow_up_roundtrip_preserves_old_clients_and_clears_explicitly(client):
    resp = client.put(
        "/api/applications/j1",
        json={"status": "applied", "note": "HR", "follow_up_at": "2026-12-10"},
    )
    assert resp.status_code == 200

    resp = client.put("/api/applications/j1", json={"status": "replied", "note": "called"})
    assert resp.status_code == 200
    item = client.get("/api/applications").get_json()["applications"][0]
    assert item["follow_up_at"] == "2026-12-10"

    resp = client.put(
        "/api/applications/j1",
        json={"status": "replied", "note": "called", "follow_up_at": None},
    )
    assert resp.status_code == 200
    item = client.get("/api/applications").get_json()["applications"][0]
    assert item["follow_up_at"] is None


@pytest.mark.parametrize("invalid", ["2026-02-30", "12-08-2026", "2026-12-08T10:00:00Z"])
def test_invalid_follow_up_date_does_not_overwrite_existing(client, invalid):
    client.put(
        "/api/applications/j1",
        json={"status": "applied", "note": "keep", "follow_up_at": "2026-12-10"},
    )

    resp = client.put(
        "/api/applications/j1",
        json={"status": "applied", "note": "changed", "follow_up_at": invalid},
    )

    assert resp.status_code == 400
    item = client.get("/api/applications").get_json()["applications"][0]
    assert item["follow_up_at"] == "2026-12-10"
    assert item["note"] == "keep"


def test_due_filters_use_validated_calendar_dates(db_path):
    for job_id, follow_up_at in (
        ("overdue", "2026-12-07"),
        ("today", "2026-12-08"),
        ("future", "2026-12-09"),
        ("unscheduled", None),
    ):
        storage.set_application_status(db_path, job_id, "applied", follow_up_at=follow_up_at)

    overdue = storage.load_applications(db_path, due="overdue", today="2026-12-08")
    today = storage.load_applications(db_path, due="today", today="2026-12-08")

    assert [item["job_id"] for item in overdue] == ["overdue"]
    assert [item["job_id"] for item in today] == ["today"]
    with pytest.raises(ValueError, match="unknown due filter"):
        storage.load_applications(db_path, due="next-week", today="2026-12-08")


def test_api_due_today_filter_and_invalid_filter(client):
    today = date.today().isoformat()
    client.put(
        "/api/applications/today",
        json={"status": "applied", "follow_up_at": today},
    )
    client.put(
        "/api/applications/later",
        json={"status": "applied", "follow_up_at": "2999-01-01"},
    )
    client.put("/api/applications/unscheduled", json={"status": "applied"})

    resp = client.get("/api/applications?due=today")
    assert resp.status_code == 200
    assert [item["job_id"] for item in resp.get_json()["applications"]] == ["today"]

    resp = client.get("/api/applications?due=invalid")
    assert resp.status_code == 400
    assert resp.get_json()["success"] is False


def test_application_history_records_changes_and_skips_noop_saves(db_path):
    storage.set_application_status(db_path, "j1", "bookmarked", note="saved")
    storage.set_application_status(
        db_path, "j1", "applied", note="sent resume", follow_up_at="2026-12-10"
    )
    unchanged = storage.load_applications(db_path)[0]
    storage.set_application_status(
        db_path, "j1", "applied", note="sent resume", follow_up_at="2026-12-10"
    )
    assert unchanged["updated_at"] == storage.load_applications(db_path)[0]["updated_at"]
    storage.set_application_status(db_path, "j1", "applied", note="recruiter replied")

    history = storage.load_application_history(db_path, "j1")

    assert [event["status"] for event in history] == ["applied", "applied", "bookmarked"]
    assert history[0]["note"] == "recruiter replied"
    assert history[1]["follow_up_at"] == "2026-12-10"
    assert history[2]["note"] == "saved"
    assert all(event["recorded_at"] for event in history)


def test_legacy_application_gets_one_history_baseline(db_path):
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE applications ("
            "job_id TEXT PRIMARY KEY, status TEXT NOT NULL, "
            "note TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO applications VALUES (?, ?, ?, ?)",
            ("legacy", "applied", "keep me", "2026-12-01T00:00:00+00:00"),
        )

    storage.init_db(db_path)
    storage.init_db(db_path)

    history = storage.load_application_history(db_path, "legacy")
    assert history == [{
        "id": history[0]["id"],
        "job_id": "legacy",
        "status": "applied",
        "note": "keep me",
        "follow_up_at": None,
        "recorded_at": "2026-12-01T00:00:00+00:00",
    }]


def test_delete_application_clears_history_and_readd_starts_fresh(db_path):
    storage.set_application_status(db_path, "j1", "applied", note="first")
    assert len(storage.load_application_history(db_path, "j1")) == 1
    assert storage.delete_application(db_path, "j1") is True
    assert storage.load_application_history(db_path, "j1") == []

    storage.set_application_status(db_path, "j1", "bookmarked")
    history = storage.load_application_history(db_path, "j1")
    assert [(event["status"], event["note"]) for event in history] == [("bookmarked", "")]


def test_application_history_route_roundtrip_and_unknown(client):
    client.put("/api/applications/j1", json={"status": "applied", "note": "官网投的"})
    client.put("/api/applications/j1", json={"status": "interview", "note": "约面"})

    resp = client.get("/api/applications/j1/history")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    assert [item["status"] for item in body["history"]] == ["interview", "applied"]
    assert body["history"][0]["note"] == "约面"

    missing = client.get("/api/applications/ghost/history")
    assert missing.status_code == 404
    assert missing.get_json()["success"] is False


def test_application_summary_counts_statuses_follow_ups_and_recent_events(db_path):
    storage.set_application_status(db_path, "j1", "applied", follow_up_at="2026-12-20")
    storage.set_application_status(db_path, "j2", "interview", follow_up_at="2026-12-21")
    storage.set_application_status(db_path, "j3", "offer", follow_up_at="2026-12-25")
    storage.set_application_status(db_path, "j4", "rejected")
    storage.set_application_status(db_path, "j5", "bookmarked", follow_up_at="2026-12-29")

    summary = storage.application_summary(db_path, today="2026-12-21")

    assert summary["total"] == 5
    assert summary["by_status"] == {
        "bookmarked": 1, "applied": 1, "replied": 0,
        "interview": 1, "offer": 1, "rejected": 1,
    }
    assert summary["follow_ups"] == {
        "overdue": 1, "today": 1, "next_7_days": 1, "unscheduled": 1,
    }
    assert summary["events_last_7_days"] == 5
    assert summary["today"] == "2026-12-21"


def test_application_summary_missing_db_is_zeroed(tmp_path):
    summary = storage.application_summary(tmp_path / "nope.db", today="2026-12-21")
    assert summary["total"] == 0
    assert summary["events_last_7_days"] == 0
    assert summary["follow_ups"] == {
        "overdue": 0, "today": 0, "next_7_days": 0, "unscheduled": 0,
    }


def test_application_summary_route(client, tmp_path):
    storage.set_application_status(tmp_path / "jobs.db", "j1", "applied", follow_up_at="2000-01-01")

    resp = client.get("/api/applications/summary")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    assert body["total"] == 1
    assert body["by_status"]["applied"] == 1
    assert body["follow_ups"]["overdue"] == 1
    assert body["events_last_7_days"] == 1


def _read_csv_rows(text):
    return list(csv.reader(io.StringIO(text.lstrip("﻿"))))


def test_export_applications_csv_escapes_notes_and_keeps_job_fields(client, tmp_path):
    db_file = tmp_path / "jobs.db"
    _seed_job(db_file, job_id="j1", title="编译器工程师", company="Moonshot")
    storage.set_application_status(
        db_file, "j1", "applied", note='内推, "优先级"\n下周', follow_up_at="2026-12-25"
    )

    resp = client.get("/api/applications/export.csv")

    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    assert "attachment" in resp.headers["Content-Disposition"]
    text = resp.get_data(as_text=True)
    assert text.startswith("﻿")
    rows = _read_csv_rows(text)
    assert rows[0] == [
        "job_id", "job_title", "company_name", "status", "note", "follow_up_at", "updated_at",
    ]
    assert len(rows) == 2
    row = rows[1]
    assert row[0] == "j1"
    assert row[1] == "编译器工程师"
    assert row[2] == "Moonshot"
    assert row[3] == "applied"
    assert row[4] == '内推, "优先级"\n下周'
    assert row[5] == "2026-12-25"
    assert row[6]


def test_export_applications_csv_empty_db_has_only_header(client):
    resp = client.get("/api/applications/export.csv")

    assert resp.status_code == 200
    rows = _read_csv_rows(resp.get_data(as_text=True))
    assert len(rows) == 1
    assert rows[0][0] == "job_id"


def _unfold_ics(text):
    return text.replace("\r\n ", "").split("\r\n")


def test_applications_ics_exports_all_day_follow_up_events(db_path):
    _seed_job(db_path, job_id="j1", title="编译器, 工程师; 资深", company="Moon\\shot")
    _seed_job(db_path, job_id="j2", title="无跟进岗位", company="Other")
    storage.set_application_status(
        db_path, "j1", "applied", note="内推\n第二行; 优先, 高", follow_up_at="2026-12-25"
    )
    storage.set_application_status(db_path, "j2", "bookmarked")

    text = storage.applications_ics(db_path, now=datetime(2026, 12, 22, 9, 30, 5, tzinfo=timezone.utc))

    assert text.endswith("\r\n")
    assert all(len(line.encode("utf-8")) <= 75 for line in text.split("\r\n"))
    lines = _unfold_ics(text)
    assert lines[0] == "BEGIN:VCALENDAR"
    assert "VERSION:2.0" in lines
    assert "DTSTAMP:20261222T093005Z" in lines
    assert lines.count("BEGIN:VEVENT") == 1
    assert "UID:findjobs-j1@applications.local" in lines
    assert "DTSTART;VALUE=DATE:20261225" in lines
    assert "DTEND;VALUE=DATE:20261226" in lines
    assert "SUMMARY:编译器\\, 工程师\\; 资深 @ Moon\\\\shot" in lines
    assert "DESCRIPTION:状态: applied\\n备注: 内推\\n第二行\\; 优先\\, 高" in lines
    assert not any("j2" in line for line in lines)
    assert lines[-2:] == ["END:VCALENDAR", ""]


def test_applications_ics_folds_long_lines_and_empty_db_is_valid(tmp_path):
    db_file = tmp_path / "jobs.db"
    _seed_job(db_file, job_id="j1", title="长标题" * 20, company="公司")
    storage.set_application_status(
        db_file, "j1", "interview", note="长备注" * 40, follow_up_at="2026-12-31"
    )

    text = storage.applications_ics(db_file, now=datetime(2026, 12, 22, tzinfo=timezone.utc))
    raw_lines = text.split("\r\n")
    assert all(len(line.encode("utf-8")) <= 75 for line in raw_lines)
    assert any(line.startswith(" ") for line in raw_lines)
    assert "SUMMARY:" + "长标题" * 20 + " @ 公司" in _unfold_ics(text)

    empty = storage.applications_ics(tmp_path / "missing.db", now=datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert "BEGIN:VEVENT" not in empty
    assert empty.startswith("BEGIN:VCALENDAR\r\n") and empty.endswith("END:VCALENDAR\r\n")


def test_export_applications_ics_route(client, tmp_path):
    db_file = tmp_path / "jobs.db"
    _seed_job(db_file, job_id="j1", title="编译器工程师", company="Moonshot")
    storage.set_application_status(db_file, "j1", "applied", note="内推", follow_up_at="2026-12-25")

    resp = client.get("/api/applications/calendar.ics")

    assert resp.status_code == 200
    assert resp.mimetype == "text/calendar"
    assert "attachment" in resp.headers["Content-Disposition"]
    text = resp.get_data(as_text=True)
    assert "BEGIN:VCALENDAR" in text and "BEGIN:VEVENT" in text
    assert "DTSTART;VALUE=DATE:20261225" in _unfold_ics(text)
    assert "SUMMARY:编译器工程师 @ Moonshot" in _unfold_ics(text)


def test_export_applications_ics_empty_db_route(client):
    resp = client.get("/api/applications/calendar.ics")

    assert resp.status_code == 200
    assert resp.mimetype == "text/calendar"
    text = resp.get_data(as_text=True)
    assert "BEGIN:VCALENDAR" in text and "BEGIN:VEVENT" not in text


def test_import_applications_csv_roundtrips_export_and_restores_jobs(db_path, tmp_path):
    _seed_job(db_path, job_id="j1", title="编译器工程师", company="Moonshot")
    _seed_job(db_path, job_id="j2", title="推理工程师", company="DeepSeek")
    storage.set_application_status(
        db_path, "j1", "applied", note='内推, "优先级"\n下周', follow_up_at="2026-12-25"
    )
    storage.set_application_status(db_path, "j2", "bookmarked")
    exported = storage.applications_csv(db_path)
    restored = tmp_path / "restored.db"

    result = storage.import_applications_csv(restored, "﻿" + exported)

    assert result == {"rows": 2, "imported": 2, "created": 2, "updated": 0, "unchanged": 0}
    items = {item["job_id"]: item for item in storage.load_applications(restored)}
    assert items["j1"]["status"] == "applied"
    assert items["j1"]["note"] == '内推, "优先级"\n下周'
    assert items["j1"]["follow_up_at"] == "2026-12-25"
    assert items["j2"]["follow_up_at"] is None
    jobs = {job["job_id"]: job for job in storage.load_jobs(restored)}
    assert jobs["j1"]["job_title"] == "编译器工程师"
    assert jobs["j1"]["company_name"] == "Moonshot"
    assert jobs["j2"]["job_title"] == "推理工程师"
    assert jobs["j2"]["company_name"] == "DeepSeek"
    history = storage.load_application_history(restored, "j1")
    assert [(event["status"], event["note"]) for event in history] == [
        ("applied", '内推, "优先级"\n下周')
    ]


def test_import_applications_csv_updates_changed_rows_only(db_path):
    storage.set_application_status(db_path, "j1", "bookmarked", note="old")
    storage.set_application_status(
        db_path, "j2", "applied", note="same", follow_up_at="2026-12-20"
    )
    csv_text = (
        "job_id,job_title,company_name,status,note,follow_up_at,updated_at\n"
        "j1,,,interview,new,2026-12-24,ignored\n"
        "j2,,,applied,same,2026-12-20,ignored\n"
        "j3,,,offer,new offer,,ignored\n"
    )

    result = storage.import_applications_csv(db_path, csv_text)

    assert result == {"rows": 3, "imported": 2, "created": 1, "updated": 1, "unchanged": 1}
    items = {item["job_id"]: item for item in storage.load_applications(db_path)}
    assert items["j1"]["status"] == "interview"
    assert items["j1"]["note"] == "new"
    assert items["j1"]["follow_up_at"] == "2026-12-24"
    assert items["j3"]["status"] == "offer" and items["j3"]["follow_up_at"] is None
    assert [event["status"] for event in storage.load_application_history(db_path, "j1")] == [
        "interview", "bookmarked"
    ]
    assert [event["status"] for event in storage.load_application_history(db_path, "j2")] == [
        "applied"
    ]
    assert [event["status"] for event in storage.load_application_history(db_path, "j3")] == [
        "offer"
    ]


def test_import_applications_csv_rejects_invalid_rows_without_writing(db_path):
    storage.set_application_status(db_path, "keep", "applied", note="existing")
    bad = (
        "job_id,status,note,follow_up_at\n"
        "new,applied,ok,2026-12-24\n"
        ",applied,missing id,\n"
        "bad-status,ghosted,,\n"
        "bad-date,applied,,2026-02-30\n"
        "new,interview,dup,\n"
    )

    with pytest.raises(storage.ApplicationCsvError) as excinfo:
        storage.import_applications_csv(db_path, bad)

    errors = excinfo.value.errors
    assert {"row": 3, "error": "job_id is required"} in errors
    assert {"row": 4, "error": "unknown status 'ghosted'"} in errors
    assert {"row": 5, "error": "follow_up_at must be YYYY-MM-DD"} in errors
    assert {"row": 6, "error": "duplicate job_id 'new' (first on row 2)"} in errors
    assert [item["job_id"] for item in storage.load_applications(db_path)] == ["keep"]


def test_import_applications_csv_requires_header_columns(tmp_path):
    with pytest.raises(storage.ApplicationCsvError) as missing:
        storage.import_applications_csv(tmp_path / "x.db", "job_id,note\nj1,hi\n")
    assert missing.value.errors == [{"row": 1, "error": "missing required column: status"}]

    with pytest.raises(storage.ApplicationCsvError) as empty:
        storage.import_applications_csv(tmp_path / "x.db", "")
    assert empty.value.errors == [{"row": 1, "error": "CSV must include a header row"}]


def test_import_applications_csv_accepts_bom_crlf_and_reordered_columns(db_path):
    _seed_job(db_path, job_id="j1")
    text = "﻿ Note , follow_up_at ,JOB_ID,Status\r\n内推,2026-12-25,j1,applied\r\n"

    result = storage.import_applications_csv(db_path, text)

    assert result == {"rows": 1, "imported": 1, "created": 1, "updated": 0, "unchanged": 0}
    item = storage.load_applications(db_path)[0]
    assert item["job_id"] == "j1"
    assert item["note"] == "内推"
    assert item["follow_up_at"] == "2026-12-25"


def test_import_applications_csv_header_only_is_noop(db_path):
    result = storage.import_applications_csv(db_path, "job_id,status\r\n")

    assert result == {"rows": 0, "imported": 0, "created": 0, "updated": 0, "unchanged": 0}
    assert storage.load_applications(db_path) == []


def test_import_applications_csv_route_roundtrip(client, tmp_path):
    db_file = tmp_path / "jobs.db"
    _seed_job(db_file, job_id="j1", title="编译器工程师", company="Moonshot")
    storage.set_application_status(
        db_file, "j1", "applied", note="内推", follow_up_at="2026-12-25"
    )
    exported = storage.applications_csv(db_file)
    storage.delete_application(db_file, "j1")

    resp = client.post(
        "/api/applications/import.csv",
        data={"file": (io.BytesIO(("﻿" + exported).encode("utf-8")), "applications.csv")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 200
    assert resp.get_json() == {
        "success": True, "rows": 1, "imported": 1, "created": 1, "updated": 0, "unchanged": 0,
    }
    items = client.get("/api/applications").get_json()["applications"]
    assert len(items) == 1
    assert items[0]["job_id"] == "j1"
    assert items[0]["status"] == "applied"
    assert items[0]["note"] == "内推"
    assert items[0]["follow_up_at"] == "2026-12-25"
    assert items[0]["job_title"] == "编译器工程师"

    raw = client.post(
        "/api/applications/import.csv",
        data="job_id,status\nj2,bookmarked\n",
        content_type="text/csv",
    )
    assert raw.status_code == 200
    assert raw.get_json()["created"] == 1


def test_import_applications_csv_route_returns_row_errors(client):
    resp = client.post(
        "/api/applications/import.csv",
        data="job_id,status\nj1,ghosted\n",
        content_type="text/csv",
    )

    assert resp.status_code == 400
    body = resp.get_json()
    assert body["success"] is False
    assert "unknown status 'ghosted'" in body["error"]
    assert body["errors"] == [{"row": 2, "error": "unknown status 'ghosted'"}]
    assert client.get("/api/applications").get_json()["applications"] == []

    empty = client.post("/api/applications/import.csv", data=b"", content_type="text/csv")
    assert empty.status_code == 400
    assert "empty" in empty.get_json()["error"]

    invalid_utf8 = client.post(
        "/api/applications/import.csv",
        data=b"\xff\xfejob_id,status\nj1,applied\n",
        content_type="text/csv",
    )
    assert invalid_utf8.status_code == 400
    assert "UTF-8" in invalid_utf8.get_json()["error"]
