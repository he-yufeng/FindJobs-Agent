"""Runtime paths and demo/live mode helpers.

Demo mode keeps its own SQLite file (``jobs.demo.db``) so sample postings,
mock interviews and tracked applications never mix with a real ``jobs.db``.
``FINDJOBS_DB`` overrides the path for both modes when a caller wants an
explicit location. Bundled fixtures live under the repository's ``data/``
directory in a checkout and inside ``findjobs/data/`` in an installed wheel.
"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
BUNDLED_DATA_DIR = PACKAGE_DIR / "data"
CHECKOUT_DATA_DIR = PACKAGE_DIR.parent / "data"

DEMO_ENV = "FINDJOBS_DEMO"
DB_ENV = "FINDJOBS_DB"
LIVE_DB_NAME = "jobs.db"
DEMO_DB_NAME = "jobs.demo.db"


def demo_mode_on() -> bool:
    return os.environ.get(DEMO_ENV, "").strip().lower() in ("1", "true", "yes")


def data_path(name: str) -> Path:
    """Return a bundled data file, preferring the installed-wheel copy.

    A source checkout only has the top-level ``data/`` directory; wheel builds
    copy the same files into ``findjobs/data/``. If neither exists the wheel
    path is returned so callers keep their own missing-file diagnostics.
    """
    bundled = BUNDLED_DATA_DIR / name
    if bundled.exists():
        return bundled
    checkout = CHECKOUT_DATA_DIR / name
    if checkout.exists():
        return checkout
    return bundled


def resolve_db_path(root: str | Path, *, demo: bool | None = None) -> Path:
    """Resolve the SQLite path for the current mode.

    ``FINDJOBS_DB`` always wins (relative values are resolved against
    ``root``); otherwise demo mode uses ``jobs.demo.db`` and live mode uses
    ``jobs.db``.
    """
    if demo is None:
        demo = demo_mode_on()
    override = os.environ.get(DB_ENV, "").strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_absolute() else Path(root) / path
    return Path(root) / (DEMO_DB_NAME if demo else LIVE_DB_NAME)
