"""
Rami's hard part: validity intervals. The XML snapshots are generated from
Brian's synthetic fixture, so the expected answer is known exactly.
"""
import os
from datetime import date

import pytest

from copilot_data.db import connect
from copilot_data.snapshot_manager import SnapshotManager
from copilot_data.store import Store
from copilot_data.versioning import build_versions
from copilot_shared.contract import check_intervals
from rami_fixtures import SNAPSHOT_DATES, FakeEcfr, FakeFR, brian_versions


TABLES = ["alerts", "watches", "version_amendments", "fr_documents", "section_versions", "amendment_dates",
          "snapshot_sections", "section_texts", "snapshots", "ingest_runs", "meta"]


def make_mgr(records=None):
    """
    In-memory SQLite by default. With COPILOT_TEST_DB_URL=postgresql://... set, every test that
    uses this helper runs against that PostgreSQL database instead (tables are dropped first,
    so never point it at real data).
    """
    url = os.environ.get("COPILOT_TEST_DB_URL") or "sqlite:///:memory:"
    db = connect(url)
    if db.kind == "postgres":
        for t in TABLES:
            db.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    store = Store(db)
    store.init_schema()
    from copilot_data.config import DataSettings
    s = DataSettings()
    s.keep_raw = False
    return SnapshotManager(store, FakeEcfr(records), FakeFR(), s)


def ingest(mgr, dates=SNAPSHOT_DATES, amendment_dates=True):
    if amendment_dates:
        mgr.refresh_amendment_dates("9001")
    for d in dates:
        mgr.fetch_snapshot("9001", d)
    return mgr.rebuild("9001")


def key(v):
    return (v.version_id, v.section_id, v.valid_from, v.valid_to, v.heading, tuple(v.path), v.text)


def test_round_trip_reproduces_brians_fixture_exactly():
    """XML at 6 dates + eCFR amendment dates -> exactly the versions Brian's tests use."""
    mgr = make_mgr()
    r = ingest(mgr)
    got = sorted(key(v) for v in mgr.store.versions("9001"))
    want = sorted(key(v) for v in brian_versions())
    assert got == want
    assert r.warnings == []


def test_intervals_are_valid_and_sourced():
    mgr = make_mgr()
    ingest(mgr)
    rows = {r["version_id"]: r for r in mgr.store.version_rows("9001")}
    assert check_intervals(mgr.store.versions("9001")) == []
    assert rows["9001.4@2022-07-01"]["from_source"] == "amendment_date"
    assert rows["9001.7@2021-03-15"]["to_source"] == "amendment_date"       # removal date, not the snapshot date
    assert rows["9001.7@2021-03-15"]["valid_to"] == "2024-01-01"


def test_without_amendment_dates_intervals_fall_back_to_snapshot_dates():
    mgr = make_mgr(records=[])
    ingest(mgr, amendment_dates=True)
    rows = {r["section_id"] + "|" + r["valid_from"]: r for r in mgr.store.version_rows("9001")}
    # 9001.4 changed on 2022-07-01, but the first snapshot that shows it is 2022-09-01
    assert "9001.4|2022-09-01" in rows and rows["9001.4|2022-09-01"]["from_source"] == "snapshot"
    assert check_intervals(mgr.store.versions("9001")) == []


def test_missing_intermediate_snapshot_is_reported():
    mgr = make_mgr()
    # skip 2021-06-01 and 2022-09-01 and 2023-06-01: 9001.4 changed in 2022 and the gap hides nothing for it,
    # but use only two snapshots so 9001.4's two amendments (2022, 2024) fall in one window
    r = ingest(mgr, dates=[date(2020, 1, 1), date(2026, 9, 1)])
    assert any("9001.4" in w and "2 amendments" in w for w in r.warnings)


def test_point_in_time_query_matches_contract_rule():
    mgr = make_mgr()
    ingest(mgr)
    st = mgr.store
    assert "$50,000" in st.version_at("9001.4", date(2022, 6, 30)).text
    assert "$55,000" in st.version_at("9001.4", date(2022, 7, 1)).text     # valid_from inclusive
    assert st.version_at("9001.7", date(2024, 1, 1)) is None                 # repealed: valid_to exclusive
    assert st.version_at("9001.4", date(2019, 1, 1)) is None


def test_retire_snapshot_rebuilds_and_restore_undoes_it():
    mgr = make_mgr(records=[])                     # no amendment dates: intervals depend on snapshots
    ingest(mgr)
    before = {v.version_id for v in mgr.store.versions("9001")}
    r = mgr.retire_snapshot("12/9001/2022-09-01", "test")
    after = {v.version_id for v in mgr.store.versions("9001")}
    assert "9001.4@2022-09-01" in before and "9001.4@2022-09-01" not in after
    assert "9001.4@2023-06-01" in after and "9001.4@2022-09-01" in r.changes.removed
    mgr.restore_snapshot("12/9001/2022-09-01")
    assert {v.version_id for v in mgr.store.versions("9001")} == before


def test_reingesting_same_snapshot_is_idempotent():
    mgr = make_mgr()
    ingest(mgr)
    n = mgr.store.counts()
    mgr.fetch_snapshot("9001", SNAPSHOT_DATES[0])
    r = mgr.rebuild("9001")
    assert mgr.store.counts()["section_texts"] == n["section_texts"]
    assert not r.changes.any


def test_storage_is_deduplicated():
    mgr = make_mgr()
    ingest(mgr)
    rep = mgr.storage_report()
    assert rep["section_texts"] == len(brian_versions())      # 9 distinct texts, not 6 snapshots x 5 sections
    assert rep["dedup_ratio"] > 2


def test_build_versions_pure_function_reappearing_section():
    texts = {"h1": {"heading": "§ 1.1 A.", "path_json": '["Title 12","Chapter X","Part 1","§ 1.1"]', "text": "(a) one", "subpart": None},
             "h2": {"heading": "§ 1.1 A.", "path_json": '["Title 12","Chapter X","Part 1","§ 1.1"]', "text": "(a) two", "subpart": None}}
    presence = {date(2020, 1, 1): {"1.1": "h1"}, date(2021, 1, 1): {}, date(2022, 1, 1): {"1.1": "h2"}}
    b = build_versions("1", presence, {}, texts.__getitem__)
    got = [(v.sv.version_id, v.sv.valid_to) for v in b.versions]
    assert got == [("1.1@2020-01-01", date(2021, 1, 1)), ("1.1@2022-01-01", None)]


def test_bad_amendment_date_falls_back_safely():
    texts = {"h1": {"heading": "h", "path_json": "[]", "text": "a", "subpart": None},
             "h2": {"heading": "h", "path_json": "[]", "text": "b", "subpart": None}}
    presence = {date(2020, 1, 1): {"s": "h1"}, date(2021, 1, 1): {"s": "h2"}}
    # amendment date claims 2019-06-01 for the first version; nothing in (2020, 2021] -> snapshot fallback
    b = build_versions("1", presence, {"s": [(date(2019, 6, 1), False)]}, texts.__getitem__)
    assert [(v.sv.valid_from, v.from_source) for v in b.versions] == [(date(2019, 6, 1), "amendment_date"),
                                                                      (date(2021, 1, 1), "snapshot")]


@pytest.mark.parametrize("on", [date(2020, 6, 1), date(2022, 8, 1), date(2025, 1, 1)])
def test_versions_at_returns_one_version_per_section(on):
    mgr = make_mgr()
    ingest(mgr)
    vs = mgr.store.versions_at("9001", on)
    assert len({v.section_id for v in vs}) == len(vs)
