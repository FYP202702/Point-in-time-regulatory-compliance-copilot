r"""
Runs the core of Rami's pipeline against a REAL PostgreSQL database.
Skipped unless COPILOT_TEST_DB_URL is set, e.g.

    docker compose -f docker-compose.db.yml up -d
    Windows PowerShell:
      $env:COPILOT_TEST_DB_URL="postgresql://copilot:copilot@localhost:5432/copilot_test"
      .\.venv\Scripts\python.exe -m pytest -q tests/test_data_postgres.py
    macOS/Linux:
      COPILOT_TEST_DB_URL=postgresql://copilot:copilot@localhost:5432/copilot_test pytest -q tests/test_data_postgres.py

WARNING: drops and recreates the copilot tables in that database. Never point it at production.
"""
import os
from datetime import date

import pytest

from copilot_data.config import DataSettings
from copilot_data.db import connect
from copilot_data.diff import diff_part
from copilot_data.snapshot_manager import SnapshotManager
from copilot_data.store import Store
from copilot_shared.contract import check_intervals
from rami_fixtures import SNAPSHOT_DATES, FakeEcfr, FakeFR, brian_versions

URL = os.environ.get("COPILOT_TEST_DB_URL")
pytestmark = pytest.mark.skipif(not URL or not URL.startswith("postgres"), reason="set COPILOT_TEST_DB_URL=postgresql://...")

TABLES = ["alerts", "watches", "version_amendments", "fr_documents", "section_versions", "amendment_dates",
          "snapshot_sections", "section_texts", "snapshots", "ingest_runs", "meta"]


def test_full_pipeline_on_postgres():
    db = connect(URL)
    for t in TABLES:
        db.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    store = Store(db)
    store.init_schema()
    s = DataSettings()
    s.keep_raw = False
    mgr = SnapshotManager(store, FakeEcfr(), FakeFR(), s)
    mgr.refresh_amendment_dates("9001")
    mgr.fetch_federal_register("9001")
    for d in SNAPSHOT_DATES:
        mgr.fetch_snapshot("9001", d)
    mgr.rebuild("9001")
    got = sorted((v.version_id, v.valid_from, v.valid_to) for v in store.versions("9001"))
    want = sorted((v.version_id, v.valid_from, v.valid_to) for v in brian_versions())
    assert got == want and check_intervals(store.versions()) == []
    assert "$55,000" in store.version_at("9001.4", date(2023, 6, 1)).text
    assert diff_part(store, "9001", date(2020, 1, 1), date(2026, 9, 1)).counts["modified"] == 2
