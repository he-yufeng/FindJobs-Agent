"""SQLite-backed job store.

The API used to re-read a multi-MB CSV on every request. Enriched jobs now
live in a single SQLite file (``jobs.db``): the pipeline upserts into it after
each enrichment run, and the API reads from it directly. The CSV stays as a
human-readable export; on first run an existing ``jobs_enriched.csv`` is
migrated into the DB automatically.

The same file also backs the application board: each tracked job_id carries a
status (bookmarked / applied / replied / interview / offer / rejected), a free
note, and the last update time.

Uploaded resumes and mock-interview sessions live here too, so an API
restart no longer wipes them. Resume rows keep the parser output as JSON;
each interview session has its messages in a separate table, ordered by a
sequence number.
"""

from __future__ import annotations

import ast
import csv
import io
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JOB_COLUMNS = [
    "job_id",
    "job_title",
    "company_name",
    "job_description",
    "skill_tags",
    "location",
    "job_level1",
    "job_level2",
    "min_degree",
    "degree_priority",
    "major_requirement_text",
    "apply_url",
    "source_url",
    "category",
    "job_requirements",
    "salary",
    "publication_date",
    "expiry_date",
    "remote",
    "workplace_type",
    "seniority",
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    job_title TEXT,
    company_name TEXT,
    job_description TEXT,
    skill_tags TEXT,
    location TEXT,
    job_level1 TEXT,
    job_level2 TEXT,
    min_degree TEXT,
    degree_priority TEXT,
    major_requirement_text TEXT,
    apply_url TEXT,
    source_url TEXT,
    category TEXT,
    job_requirements TEXT,
    salary TEXT DEFAULT '',
    publication_date TEXT DEFAULT '',
    expiry_date TEXT DEFAULT '',
    remote TEXT DEFAULT '',
    workplace_type TEXT DEFAULT '',
    seniority TEXT DEFAULT ''
)
"""

_APPLICATIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    follow_up_at TEXT
)
"""

_APPLICATION_EVENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS application_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    follow_up_at TEXT,
    recorded_at TEXT NOT NULL
)
"""

_APPLICATION_EVENTS_INDEX = """
CREATE INDEX IF NOT EXISTS idx_application_events_job
ON application_events (job_id, recorded_at DESC, id DESC)
"""

APPLICATION_STATUSES = (
    "bookmarked",
    "applied",
    "replied",
    "interview",
    "offer",
    "rejected",
)

_RESUMES_SCHEMA = """
CREATE TABLE IF NOT EXISTS resumes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    file_url TEXT NOT NULL DEFAULT '',
    upload_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    extracted_info TEXT NOT NULL DEFAULT '{}',
    skills TEXT NOT NULL DEFAULT '[]'
)
"""

_INTERVIEW_SESSIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS interview_sessions (
    id TEXT PRIMARY KEY,
    resume_id TEXT,
    job_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    stage TEXT NOT NULL DEFAULT 'greeting',
    phase TEXT NOT NULL DEFAULT 'greeting',
    qa_count INTEGER NOT NULL DEFAULT 0,
    max_qa INTEGER NOT NULL DEFAULT 5,
    average_score REAL,
    final_feedback TEXT
)
"""

_INTERVIEW_MESSAGES_SCHEMA = """
CREATE TABLE IF NOT EXISTS interview_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES interview_sessions(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    question TEXT,
    evaluation TEXT,
    stage TEXT
)
"""

_INTERVIEW_MESSAGES_INDEX = """
CREATE INDEX IF NOT EXISTS idx_interview_messages_session
ON interview_messages (session_id, seq)
"""

_CRAWL_SEEN_SCHEMA = """
CREATE TABLE IF NOT EXISTS crawl_seen (
    source TEXT NOT NULL,
    job_key TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (source, job_key)
)
"""

_INSERT = (
    f"INSERT OR REPLACE INTO jobs ({', '.join(JOB_COLUMNS)}) "
    f"VALUES ({', '.join(['?'] * len(JOB_COLUMNS))})"
)


def _connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | Path) -> None:
    with _connect(db_path) as conn:
        conn.execute(_SCHEMA)
        job_columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
        for column in JOB_COLUMNS:
            if column not in job_columns:
                conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT DEFAULT ''")
        conn.execute(_APPLICATIONS_SCHEMA)
        application_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(applications)")
        }
        if "follow_up_at" not in application_columns:
            conn.execute("ALTER TABLE applications ADD COLUMN follow_up_at TEXT")
        conn.execute(_APPLICATION_EVENTS_SCHEMA)
        conn.execute(_APPLICATION_EVENTS_INDEX)
        conn.execute(
            "INSERT INTO application_events"
            " (job_id, status, note, follow_up_at, recorded_at)"
            " SELECT a.job_id, a.status, a.note, a.follow_up_at, a.updated_at"
            " FROM applications a"
            " WHERE NOT EXISTS ("
            "   SELECT 1 FROM application_events e WHERE e.job_id = a.job_id"
            " )"
        )
        conn.execute(_RESUMES_SCHEMA)
        conn.execute(_INTERVIEW_SESSIONS_SCHEMA)
        interview_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(interview_sessions)")
        }
        if "average_score" not in interview_columns:
            conn.execute("ALTER TABLE interview_sessions ADD COLUMN average_score REAL")
        if "final_feedback" not in interview_columns:
            conn.execute("ALTER TABLE interview_sessions ADD COLUMN final_feedback TEXT")
        conn.execute(_INTERVIEW_MESSAGES_SCHEMA)
        conn.execute(_INTERVIEW_MESSAGES_INDEX)
        conn.execute(_CRAWL_SEEN_SCHEMA)


def count_jobs(db_path: str | Path) -> int:
    if not Path(db_path).exists():
        return 0
    try:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()
            return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item) for item in value)
    text = str(value)
    stripped = text.strip()
    if stripped.lower() in ("nan", "none"):
        return ""
    if stripped.startswith("[") and stripped.endswith("]"):
        try:
            parsed = ast.literal_eval(stripped)
        except (SyntaxError, ValueError):
            pass
        else:
            if isinstance(parsed, (list, tuple)):
                return ", ".join(str(item) for item in parsed)
    return text


def upsert_jobs(db_path: str | Path, rows: list[dict]) -> int:
    """Insert or replace jobs keyed by job_id. Returns rows written."""
    if not rows:
        return 0
    init_db(db_path)
    values = [
        tuple(cell_text(row.get(col)) for col in JOB_COLUMNS)
        for row in rows
    ]
    with _connect(db_path) as conn:
        conn.executemany(_INSERT, values)
    return len(values)


def load_jobs(db_path: str | Path) -> list[dict]:
    """Load all jobs as dicts keyed by the CSV column names."""
    if count_jobs(db_path) == 0:
        return []
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {', '.join(JOB_COLUMNS)} FROM jobs"
        ).fetchall()
    return [dict(row) for row in rows]


def load_job_ids(db_path: str | Path) -> set[str]:
    """Return the set of job_ids already stored (for incremental analysis)."""
    if not Path(db_path).exists():
        return set()
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT job_id FROM jobs").fetchall()
    return {str(row[0]) for row in rows}


def load_seen_keys(db_path: str | Path, source: str) -> set[str]:
    """Job keys a previous crawl already fetched from ``source``."""
    if not Path(db_path).exists():
        return set()
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT job_key FROM crawl_seen WHERE source = ?", (source,)
        ).fetchall()
    return {str(row[0]) for row in rows}


def mark_seen(db_path: str | Path, source: str, job_keys: list[str]) -> int:
    """Record freshly fetched keys for ``source``; refresh last_seen on repeats."""
    if not job_keys:
        return 0
    init_db(db_path)
    now = datetime.now().isoformat(timespec="seconds")
    with _connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO crawl_seen (source, job_key, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(source, job_key) DO UPDATE SET last_seen = excluded.last_seen",
            [(source, key, now, now) for key in job_keys],
        )
    return len(job_keys)


def import_csv(db_path: str | Path, csv_path: str | Path) -> int:
    """Migrate an enriched CSV into the DB. Returns imported row count."""
    import pandas as pd

    df = pd.read_csv(csv_path).fillna("")
    rows = [row.to_dict() for _, row in df.iterrows()]
    return upsert_jobs(db_path, rows)


_FOLLOW_UP_UNSET = object()


def _normalize_follow_up_at(value) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("follow_up_at must be YYYY-MM-DD")
    value = value.strip()
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("follow_up_at must be YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError("follow_up_at must be YYYY-MM-DD")
    return value


def set_application_status(
    db_path: str | Path,
    job_id: str,
    status: str,
    note: str = "",
    follow_up_at=_FOLLOW_UP_UNSET,
) -> None:
    if status not in APPLICATION_STATUSES:
        raise ValueError(f"unknown application status: {status}")
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT status, note, follow_up_at FROM applications WHERE job_id = ?", (job_id,)
        ).fetchone()
        if follow_up_at is _FOLLOW_UP_UNSET:
            follow_up_at = row["follow_up_at"] if row else None
        else:
            follow_up_at = _normalize_follow_up_at(follow_up_at)
        if row and row["status"] == status and row["note"] == note and row["follow_up_at"] == follow_up_at:
            return
        recorded_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT OR REPLACE INTO applications"
            " (job_id, status, note, updated_at, follow_up_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (job_id, status, note, recorded_at, follow_up_at),
        )
        conn.execute(
            "INSERT INTO application_events"
            " (job_id, status, note, follow_up_at, recorded_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (job_id, status, note, follow_up_at, recorded_at),
        )


def load_applications(
    db_path: str | Path, *, due: str | None = None, today: str | None = None
) -> list[dict]:
    """All tracked applications, newest update first, optionally filtered by follow-up date."""
    if due == "":
        due = None
    if due not in (None, "overdue", "today"):
        raise ValueError(f"unknown due filter: {due}")
    if not Path(db_path).exists():
        return []
    init_db(db_path)
    query = "SELECT job_id, status, note, updated_at, follow_up_at FROM applications"
    params: list[str] = []
    if due is not None:
        today = today or date.today().isoformat()
        if due == "overdue":
            query += " WHERE follow_up_at IS NOT NULL AND follow_up_at < ?"
        else:
            query += " WHERE follow_up_at = ?"
        params.append(today)
    query += " ORDER BY updated_at DESC"
    with _connect(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


APPLICATION_CSV_COLUMNS = [
    "job_id",
    "job_title",
    "company_name",
    "status",
    "note",
    "follow_up_at",
    "updated_at",
]


def applications_csv(db_path: str | Path) -> str:
    """Export the application board as CSV, including job title and company."""
    items = load_applications(db_path)
    jobs_by_id = {}
    if items:
        jobs_by_id = {str(job.get("job_id")): job for job in load_jobs(db_path)}
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(APPLICATION_CSV_COLUMNS)
    for item in items:
        job = jobs_by_id.get(item["job_id"], {})
        writer.writerow(
            [
                item["job_id"],
                job.get("job_title", ""),
                job.get("company_name", ""),
                item["status"],
                item.get("note") or "",
                item.get("follow_up_at") or "",
                item.get("updated_at") or "",
            ]
        )
    return output.getvalue()


class ApplicationCsvError(ValueError):
    """One or more CSV rows failed validation; no rows were written."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        summary = "; ".join(f"row {item['row']}: {item['error']}" for item in errors[:5])
        if len(errors) > 5:
            summary += f"; and {len(errors) - 5} more"
        super().__init__(f"invalid applications CSV ({summary})")


def import_applications_csv(db_path: str | Path, text: str) -> dict:
    """Create or update tracked applications from exported CSV text.

    Every row is validated before anything is written, so one bad status or
    date rejects the whole file. Rows whose status, note and follow-up date
    already match are left untouched and do not append history events.
    """
    if text.startswith("﻿"):
        text = text[1:]
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ApplicationCsvError([{"row": 1, "error": "CSV must include a header row"}])
    columns = {}
    for name in reader.fieldnames:
        key = (name or "").strip().lower()
        if key and key not in columns:
            columns[key] = name
    missing = [column for column in ("job_id", "status") if column not in columns]
    if missing:
        raise ApplicationCsvError(
            [{"row": 1, "error": f"missing required column: {column}"} for column in missing]
        )

    rows = []
    errors = []
    first_rows: dict[str, int] = {}
    for row_num, raw in enumerate(reader, start=2):
        values = {key: raw.get(source) for key, source in columns.items()}
        job_id = (values.get("job_id") or "").strip()
        status = (values.get("status") or "").strip()
        note = (values.get("note") or "").strip()
        follow_up_raw = (values.get("follow_up_at") or "").strip()
        row_errors = []
        if not job_id:
            row_errors.append("job_id is required")
        elif job_id in first_rows:
            row_errors.append(
                f"duplicate job_id '{job_id}' (first on row {first_rows[job_id]})"
            )
        if status not in APPLICATION_STATUSES:
            row_errors.append(f"unknown status '{status}'")
        try:
            follow_up_at = _normalize_follow_up_at(follow_up_raw)
        except ValueError:
            follow_up_at = None
            row_errors.append("follow_up_at must be YYYY-MM-DD")
        if row_errors:
            errors.extend({"row": row_num, "error": message} for message in row_errors)
            continue
        first_rows[job_id] = row_num
        rows.append({
            "job_id": job_id,
            "status": status,
            "note": note,
            "follow_up_at": follow_up_at,
            "job_title": (values.get("job_title") or "").strip(),
            "company_name": (values.get("company_name") or "").strip(),
        })
    if errors:
        raise ApplicationCsvError(errors)

    init_db(db_path)
    now = datetime.now(timezone.utc).isoformat()
    created = updated = unchanged = 0
    with _connect(db_path) as conn:
        existing = {
            row["job_id"]: dict(row)
            for row in conn.execute(
                "SELECT job_id, status, note, follow_up_at FROM applications"
            )
        }
        job_ids = {str(row[0]) for row in conn.execute("SELECT job_id FROM jobs")}
        for row in rows:
            job_id = row["job_id"]
            if job_id not in job_ids and (row["job_title"] or row["company_name"]):
                job_row = {column: "" for column in JOB_COLUMNS}
                job_row.update({
                    "job_id": job_id,
                    "job_title": row["job_title"],
                    "company_name": row["company_name"],
                })
                conn.execute(
                    _INSERT, tuple(cell_text(job_row.get(col)) for col in JOB_COLUMNS)
                )
                job_ids.add(job_id)
            current = existing.get(job_id)
            if (
                current is not None
                and current["status"] == row["status"]
                and current["note"] == row["note"]
                and current["follow_up_at"] == row["follow_up_at"]
            ):
                unchanged += 1
                continue
            if current is None:
                created += 1
            else:
                updated += 1
            conn.execute(
                "INSERT OR REPLACE INTO applications"
                " (job_id, status, note, updated_at, follow_up_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (job_id, row["status"], row["note"], now, row["follow_up_at"]),
            )
            conn.execute(
                "INSERT INTO application_events"
                " (job_id, status, note, follow_up_at, recorded_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (job_id, row["status"], row["note"], row["follow_up_at"], now),
            )
            existing[job_id] = {
                "status": row["status"],
                "note": row["note"],
                "follow_up_at": row["follow_up_at"],
            }
    return {
        "rows": len(rows),
        "imported": created + updated,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
    }


def _ics_escape(text: str) -> str:
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _fold_ics_line(line: str) -> str:
    """Fold one content line to at most 75 UTF-8 octets without splitting characters."""
    parts: list[str] = []
    current = ""
    size = 0
    limit = 75
    for char in line:
        encoded = len(char.encode("utf-8"))
        if size + encoded > limit:
            parts.append(current)
            current = " "
            size = 1
            limit = 75
        current += char
        size += encoded
    parts.append(current)
    return "\r\n".join(parts)


def applications_ics(db_path: str | Path, *, now: datetime | None = None) -> str:
    """Export follow-up dates as an all-day iCalendar feed."""
    items = [item for item in load_applications(db_path) if item.get("follow_up_at")]
    jobs_by_id = {}
    if items:
        jobs_by_id = {str(job.get("job_id")): job for job in load_jobs(db_path)}
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    dtstamp = stamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//FindJobs-Agent//Application Follow-ups//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:FindJobs 投递跟进",
    ]
    events = []
    for item in items:
        try:
            day = date.fromisoformat(item["follow_up_at"])
        except (TypeError, ValueError):
            continue
        events.append((day, item["job_id"], item))
    for day, job_id, item in sorted(events, key=lambda entry: (entry[0], entry[1])):
        job = jobs_by_id.get(job_id, {})
        title = job.get("job_title") or job_id
        company = job.get("company_name") or ""
        summary = f"{title} @ {company}" if company else str(title)
        description = f"状态: {item['status']}"
        if item.get("note"):
            description += f"\n备注: {item['note']}"
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{_ics_escape(f'findjobs-{job_id}@applications.local')}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
            f"SUMMARY:{_ics_escape(summary)}",
            f"DESCRIPTION:{_ics_escape(description)}",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold_ics_line(line) for line in lines) + "\r\n"


def application_summary(db_path: str | Path, *, today: str | None = None) -> dict:
    """Pipeline totals, follow-up buckets and recent status-change volume."""
    today = today or date.today().isoformat()
    today_date = date.fromisoformat(today)
    horizon = (today_date + timedelta(days=7)).isoformat()
    window_start = (today_date - timedelta(days=7)).isoformat()
    items = load_applications(db_path)
    by_status = {status: 0 for status in APPLICATION_STATUSES}
    follow_ups = {"overdue": 0, "today": 0, "next_7_days": 0, "unscheduled": 0}
    for item in items:
        status = item["status"]
        by_status[status] = by_status.get(status, 0) + 1
        follow_up = item.get("follow_up_at")
        if not follow_up:
            follow_ups["unscheduled"] += 1
        elif follow_up < today:
            follow_ups["overdue"] += 1
        elif follow_up == today:
            follow_ups["today"] += 1
        elif follow_up <= horizon:
            follow_ups["next_7_days"] += 1
    events = 0
    if Path(db_path).exists():
        init_db(db_path)
        with _connect(db_path) as conn:
            events = conn.execute(
                "SELECT COUNT(*) FROM application_events WHERE recorded_at >= ?",
                (window_start,),
            ).fetchone()[0]
    return {
        "today": today,
        "total": len(items),
        "by_status": by_status,
        "follow_ups": follow_ups,
        "events_last_7_days": events,
    }


def load_application_history(db_path: str | Path, job_id: str) -> list[dict]:
    """Recorded status snapshots for one application, newest first."""
    if not Path(db_path).exists():
        return []
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, job_id, status, note, follow_up_at, recorded_at"
            " FROM application_events WHERE job_id = ?"
            " ORDER BY recorded_at DESC, id DESC",
            (job_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def delete_application(db_path: str | Path, job_id: str) -> bool:
    if not Path(db_path).exists():
        return False
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM applications WHERE job_id = ?", (job_id,))
        conn.execute("DELETE FROM application_events WHERE job_id = ?", (job_id,))
    return cur.rowcount > 0


def _dumps(value) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False)


def save_resume(db_path: str | Path, resume: dict) -> None:
    """Insert or replace a parsed resume keyed by its id."""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO resumes"
            " (id, user_id, file_name, file_url, upload_date, status,"
            "  extracted_info, skills)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                resume["id"],
                resume.get("user_id", ""),
                resume.get("file_name", ""),
                resume.get("file_url", ""),
                resume.get("upload_date", ""),
                resume.get("status", ""),
                _dumps(resume.get("extracted_info")),
                json.dumps(resume.get("skills") or [], ensure_ascii=False),
            ),
        )


def _resume_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "file_name": row["file_name"],
        "file_url": row["file_url"],
        "extracted_info": json.loads(row["extracted_info"] or "{}"),
        "upload_date": row["upload_date"],
        "status": row["status"],
        "skills": json.loads(row["skills"] or "[]"),
    }


def load_resume(db_path: str | Path, resume_id: str) -> dict | None:
    if not Path(db_path).exists():
        return None
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE id = ?", (resume_id,)
        ).fetchone()
    return _resume_from_row(row) if row else None


def save_interview_session(db_path: str | Path, session: dict) -> None:
    """Insert or replace a session's metadata row (messages go separately)."""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO interview_sessions"
            " (id, resume_id, job_id, started_at, finished_at, status,"
            "  stage, phase, qa_count, max_qa, average_score, final_feedback)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session["id"],
                session.get("resume_id"),
                session.get("job_id"),
                session.get("started_at", ""),
                session.get("finished_at"),
                session.get("status", "active"),
                session.get("stage", "greeting"),
                session.get("phase", "greeting"),
                int(session.get("qa_count", 0)),
                int(session.get("max_qa", 5)),
                session.get("average_score"),
                session.get("final_feedback"),
            ),
        )


def append_interview_message(db_path: str | Path, session_id: str, message: dict) -> None:
    """Append a message to a session; seq keeps the transcript order stable."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(seq) + 1, 0) FROM interview_messages"
            " WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        conn.execute(
            "INSERT INTO interview_messages"
            " (id, session_id, seq, role, content, created_at, question,"
            "  evaluation, stage)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message["id"],
                session_id,
                int(row[0]),
                message.get("role", ""),
                message.get("content", ""),
                message.get("created_at", ""),
                message.get("question"),
                json.dumps(message["evaluation"], ensure_ascii=False)
                if message.get("evaluation") is not None
                else None,
                message.get("stage"),
            ),
        )


def _message_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "role": row["role"],
        "content": row["content"],
        "created_at": row["created_at"],
        "question": row["question"],
        "evaluation": json.loads(row["evaluation"]) if row["evaluation"] else None,
        "stage": row["stage"],
    }


def load_interview_session(db_path: str | Path, session_id: str) -> dict | None:
    """Session metadata plus its full transcript, in order. None if unknown."""
    if not Path(db_path).exists():
        return None
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM interview_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not row:
            return None
        messages = conn.execute(
            "SELECT * FROM interview_messages WHERE session_id = ? ORDER BY seq",
            (session_id,),
        ).fetchall()
    session = {
        "id": row["id"],
        "resume_id": row["resume_id"],
        "job_id": row["job_id"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "status": row["status"],
        "stage": row["stage"],
        "phase": row["phase"],
        "qa_count": row["qa_count"],
        "max_qa": row["max_qa"],
        "average_score": row["average_score"],
        "final_feedback": row["final_feedback"],
    }
    session["messages"] = [_message_from_row(m) for m in messages]
    return session


def list_interview_sessions(db_path: str | Path) -> list[dict]:
    """All sessions, newest first, with a message count instead of the transcript."""
    if not Path(db_path).exists():
        return []
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT s.*, COUNT(m.id) AS message_count"
            " FROM interview_sessions s"
            " LEFT JOIN interview_messages m ON m.session_id = s.id"
            " GROUP BY s.id"
            " ORDER BY s.started_at DESC"
        ).fetchall()
    return [
        {
            "id": row["id"],
            "resume_id": row["resume_id"],
            "job_id": row["job_id"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "status": row["status"],
            "stage": row["stage"],
            "qa_count": row["qa_count"],
            "message_count": row["message_count"],
            "average_score": row["average_score"],
            "final_feedback": row["final_feedback"],
        }
        for row in rows
    ]
