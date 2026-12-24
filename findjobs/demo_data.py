"""Bundled sample postings and demo database seeding.

Kept inside the package so demo mode works from an installed wheel, where
the repository's ``scripts/`` directory does not exist. ``scripts/seed_demo_data.py``
stays as a thin command-line wrapper for source checkouts.
"""

from __future__ import annotations

from pathlib import Path

from . import storage
from .job_source import JsonFileSource
from .runtime import data_path


def load_sample_jobs() -> list[dict]:
    return JsonFileSource(data_path("sample_jobs.json")).fetch()


def seed_demo_data(db_path: str | Path) -> int:
    """Upsert the bundled sample postings into db_path. Returns rows written."""
    return storage.upsert_jobs(db_path, load_sample_jobs())
