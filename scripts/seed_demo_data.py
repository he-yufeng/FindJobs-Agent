"""Build the demo database from the bundled sample postings.

Demo mode (FINDJOBS_DEMO=1) seeds ``jobs.demo.db`` on startup when it is
empty, keeping the sample data separate from a live ``jobs.db``. This script
stays as a standalone wrapper for source checkouts:

    python scripts/seed_demo_data.py [path/to/db]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from findjobs.demo_data import load_sample_jobs, seed_demo_data  # noqa: E402,F401
from findjobs.runtime import resolve_db_path  # noqa: E402


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else resolve_db_path(ROOT, demo=True)
    print(f"Seeded {seed_demo_data(target)} sample jobs into {target}")
