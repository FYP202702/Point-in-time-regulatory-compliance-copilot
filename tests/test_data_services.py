"""Rami: amendment linking, diffs, alerts, export, the eCFR client's gzip header, the week-1 gate."""
import json
from datetime import date

import pytest
import requests

from copilot_data.alerts import add_watch, list_alerts, mark_seen
from copilot_data.cli import gate_week1
from copilot_data.config import DataSettings
from copilot_data.diff import diff_part, diff_section
from copilot_data.ecfr_client import EcfrClient, EcfrError, normalise_version_records
from copilot_data.export import ExportError, export_versions
from copilot_shared.contract import SectionVersion, check_intervals
from rami_fixtures import SNAPSHOT_DATES, brian_versions
from test_data_versioning import ingest, make_mgr


@pytest.fixture()
def mgr():
    m = make_mgr()
    m.fetch_federal_register("9001")
    ingest(m)
    return m


# ------------------------------------------------------------------ amendments
def test_amendment_links_fill_fr_citations(mgr):
    st = mgr.store
    assert st.version("9001.4@2022-07-01").fr_citations == ["87 FR 200"]
    assert st.version("9001.5@2023-01-01").fr_citations == ["87 FR 900"]
    links = st.amendments_for_version("9001.4@2024-07-01")
    assert [(l["document_number"], l["match_method"]) for l in links] == [("2024-22222", "cita+effective")]
    # the first version starts on a real amendment date, so it is linked to the rule that created it
    assert st.version("9001.2@2020-01-01").fr_citations == ["85 FR 100"]


def test_proposed_rules_are_never_linked(mgr):
    rows = mgr.store.db.query("SELECT document_number FROM version_amendments")
    assert "2024-99999" not in {r["document_number"] for r in rows}


# ------------------------------------------------------------------------ diff
def test_section_diff_modified_with_word_counts_and_amendment(mgr):
    d = diff_section(mgr.store, "9001.4", date(2021, 1, 1), date(2025, 1, 1))
    assert d.status == "modified" and d.version_from == "9001.4@2020-01-01" and d.version_to == "9001.4@2024-07-01"
    deleted = " ".join(o["text"] for o in d.ops if o["op"] == "delete")
    inserted = " ".join(o["text"] for o in d.ops if o["op"] == "insert")
    assert "$50,000" in deleted and "$60,000" in inserted
    assert {a["citation"] for a in d.amendments} == {"87 FR 200", "89 FR 500"}
    assert "-(a) Threshold. This part applies to a consumer loan whose principal amount is $50,000 or less." in d.unified


def test_section_diff_removed_added_unchanged(mgr):
    st = mgr.store
    assert diff_section(st, "9001.7", date(2023, 1, 1), date(2025, 1, 1)).status == "removed"
    assert diff_section(st, "9001.7", date(2025, 1, 1), date(2023, 1, 1)).status == "added"
    assert diff_section(st, "9001.9", date(2020, 1, 1), date(2026, 1, 1)).status == "unchanged"
    assert diff_section(st, "9001.7", date(2025, 1, 1), date(2026, 1, 1)).status == "absent"


def test_part_diff_counts(mgr):
    pd = diff_part(mgr.store, "9001", date(2020, 1, 1), date(2026, 9, 1))
    assert pd.counts == {"added": 0, "removed": 1, "modified": 2, "unchanged": 2}
    assert json.loads(json.dumps(pd.to_dict()))["counts"]["modified"] == 2


# ---------------------------------------------------------------------- alerts
def test_alert_raised_only_for_watched_sections_and_only_once():
    m = make_mgr()
    m.fetch_federal_register("9001")
    m.refresh_amendment_dates("9001")
    for d in SNAPSHOT_DATES[:-1]:                 # everything up to 2024-09-01
        m.fetch_snapshot("9001", d)
    m.rebuild("9001")
    wid = add_watch(m.store, "9001.4", "threshold", "admin")
    assert add_watch(m.store, "9001.4") == wid            # no duplicate watch
    assert list_alerts(m.store) == []                     # history before the watch raises nothing
    # a later rule changes 9001.4 again: simulate by changing the fixture text for the newest snapshot
    import rami_fixtures as rf
    orig = rf.xml_at
    rf.xml_at = lambda on: orig(on).replace(b"$60,000", b"$65,000") if on >= date(2026, 9, 1) else orig(on)
    try:
        m.fetch_snapshot("9001", date(2026, 9, 1))
    finally:
        rf.xml_at = orig
    r = m.rebuild("9001")
    alerts = list_alerts(m.store, unseen_only=True)
    assert len(alerts) == 1 and alerts[0]["section_id"] == "9001.4" and alerts[0]["new_version_id"] == "9001.4@2026-09-01"
    assert "changed on 2026-09-01" in alerts[0]["summary"] and r.alerts_created == [alerts[0]["alert_id"]]
    mark_seen(m.store, alerts[0]["alert_id"])
    assert list_alerts(m.store, unseen_only=True) == []
    m.rebuild("9001")
    assert len(list_alerts(m.store)) == 1                 # rebuild again: no duplicate alert


# ---------------------------------------------------------------------- export
def test_export_is_the_shared_contract(mgr, tmp_path):
    meta = export_versions(mgr.store, str(tmp_path / "v.jsonl"), str(tmp_path / "v.meta.json"))
    lines = (tmp_path / "v.jsonl").read_text().splitlines()
    vs = [SectionVersion.from_dict(json.loads(l)) for l in lines]
    assert check_intervals(vs) == [] and len(vs) == len(brian_versions())
    assert set(json.loads(lines[0])) == {"version_id", "section_id", "part", "heading", "path", "text",
                                         "valid_from", "valid_to", "fr_citations"}
    assert meta["coverage_start"] == "2020-01-01" and meta["coverage_end"] == "2026-09-01"
    assert "public domain" in meta["licence"]


def test_export_refuses_bad_intervals(mgr, tmp_path):
    mgr.store.db.execute("UPDATE section_versions SET valid_to = NULL WHERE version_id = '9001.4@2020-01-01'")
    with pytest.raises(ExportError):
        export_versions(mgr.store, str(tmp_path / "v.jsonl"), str(tmp_path / "m.json"))


def test_licence_recorded_per_snapshot(mgr):
    assert all("public domain" in s["licence"] for s in mgr.store.list_snapshots("9001"))


# ------------------------------------------------------------------- eCFR client
class _Resp:
    def __init__(self, status, body=b"", url="u", headers=None):
        self.status_code, self.content, self.url, self.headers = status, body, url, headers or {}
        self.text = body.decode() if isinstance(body, bytes) else body

    def json(self):
        return json.loads(self.content)


class _Session(requests.Session):
    def __init__(self, responses):
        super().__init__()
        self.responses, self.seen_headers = list(responses), []

    def get(self, url, params=None, timeout=None):
        self.seen_headers.append(dict(self.headers))
        return self.responses.pop(0)


def test_client_always_asks_for_gzip_and_explains_406():
    sess = _Session([_Resp(406, b"requires compression")])
    c = EcfrClient(DataSettings(), sess)
    with pytest.raises(EcfrError, match="Accept-Encoding: gzip"):
        c.full_xml(date(2024, 3, 1), 12, "1026")
    assert "gzip" in sess.seen_headers[0]["Accept-Encoding"]


def test_client_retries_rate_limits(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    sess = _Session([_Resp(429, b"slow down"), _Resp(200, b"<DIV5/>", "https://x")])
    xml, url = EcfrClient(DataSettings(), sess).full_xml(date(2024, 3, 1), 12, "1026")
    assert xml == b"<DIV5/>" and url == "https://x"


def test_normalise_version_records_filters_and_accepts_date_fallback():
    recs = [{"identifier": "1026.18", "amendment_date": "2023-03-20", "part": "1026", "type": "section", "removed": False},
            {"identifier": "1026.19", "date": "2024-01-01", "part": "1026", "type": "section"},
            {"identifier": "1002.1", "amendment_date": "2023-01-01", "part": "1002", "type": "section"},
            {"identifier": "Subpart C", "amendment_date": "2023-01-01", "part": "1026", "type": "subpart"}]
    rows = normalise_version_records(recs, "1026")
    assert [(r["section_id"], r["amendment_date"]) for r in rows] == [("1026.18", "2023-03-20"), ("1026.19", "2024-01-01")]


# --------------------------------------------------------------- week-1 gate
def test_week1_gate_report():
    m = make_mgr()
    rep = gate_week1(m, "9001", [date(2020, 1, 1), date(2022, 9, 1), date(2024, 9, 1), date(2026, 9, 1)])
    assert len(rep["snapshots"]) == 4
    assert rep["diff_earliest_vs_latest"]["modified"] == 2 and rep["diff_earliest_vs_latest"]["removed"] == 1


def test_week1_gate_rejects_too_few_dates_or_short_span():
    m = make_mgr()
    with pytest.raises(SystemExit):
        gate_week1(m, "9001", [date(2024, 1, 1), date(2024, 6, 1), date(2025, 1, 1), date(2025, 6, 1)])


def test_plan_dates_bounded_keeps_ends():
    m = make_mgr()
    m.refresh_amendment_dates("9001")
    full = m.plan_dates("9001", date(2020, 1, 1), date(2026, 9, 1), max_dates=20)
    assert full[0] == date(2020, 1, 1) and full[-1] == date(2026, 9, 1) and date(2022, 7, 1) in full
    small = m.plan_dates("9001", date(2020, 1, 1), date(2026, 9, 1), max_dates=4)
    assert len(small) <= 4 and small[0] == date(2020, 1, 1) and small[-1] == date(2026, 9, 1)


# ------------------------------------------------------------------ CLI helpers
def test_readonly_sql_and_reset_amendment_dates(mgr):
    from copilot_data.cli import run_readonly_sql
    rows = run_readonly_sql(mgr.store, "select from_source, count(*) as n from section_versions group by from_source")
    assert rows == [{"from_source": "amendment_date", "n": 9}]
    with pytest.raises(SystemExit):
        run_readonly_sql(mgr.store, "delete from snapshots")
    with pytest.raises(SystemExit):
        run_readonly_sql(mgr.store, "select 1; drop table snapshots")
    mgr.store.db.execute("DELETE FROM amendment_dates WHERE part = ?", ("9001",))
    r = mgr.rebuild("9001")
    assert {row["from_source"] for row in mgr.store.version_rows("9001")} >= {"snapshot"} and r.changes.any
