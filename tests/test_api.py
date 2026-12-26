"""API tests. Uses Rami's fictitious Part 9001 (never show it to users).
Needs: pip install -r requirements.txt -r backend/requirements.txt"""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import backend.main as m
from backend.engine import BrianEngine, StubEngine, build_engine
from test_data_versioning import ingest, make_mgr

# Worded so the keyword-matching StubEngine can answer it too.
Q = "Threshold: this part applies to a consumer loan whose principal amount is how much?"
DATES = [("2021-06-01", "$50,000"), ("2023-06-01", "$55,000"), ("2025-06-01", "$60,000")]


class _Settings:
    parts = ("9001",)


@pytest.fixture
def store(monkeypatch):
    mgr = make_mgr()
    mgr.fetch_federal_register("9001")
    ingest(mgr)
    monkeypatch.setattr(m, "store", lambda: mgr.store)
    monkeypatch.setattr(m, "settings", lambda: _Settings())
    return mgr.store


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setattr(m, "engine", lambda: StubEngine(store, ("9001",)))
    return TestClient(m.app)


def ask(client, on, question=Q):
    r = client.post("/api/v1/ask", json={"question": question, "as_of": on})
    assert r.status_code == 200, r.text
    return r.json()


def test_same_question_three_dates_three_answers(client):
    for on, amount in DATES:
        body = ask(client, on)
        s = body["sub_answers"][0]
        assert body["status"] == "answered" and amount in s["answer"]
        assert s["snapshot_date"] == on and s["section_path"]
        c = s["citations"][0]
        assert c["valid_from"] <= on and (c["valid_to"] is None or on < c["valid_to"])


def test_date_before_coverage_is_rejected(client):
    assert client.post("/api/v1/ask", json={"question": Q, "as_of": "2001-01-01"}).status_code == 422


def test_future_date_is_rejected(client):
    assert client.post("/api/v1/ask", json={"question": Q, "as_of": "2999-01-01"}).status_code == 422


def test_superseded_citation_is_blocked(client, store, monkeypatch):
    old = store.version("9001.4@2022-07-01")        # in force 2022-07-01 .. 2024-07-01, not on 2025-06-01

    class Leaky(StubEngine):
        def ask(self, q, on):
            cite = dict(label="S1", version_id=old.version_id, section_id=old.section_id, heading=old.heading,
                        path=list(old.path), valid_from=old.valid_from, valid_to=old.valid_to, quote="old text")
            sub = dict(question=q, as_of=on, snapshot_date=on, status="answered", answer="old text",
                       abstain_reason=None, warnings=[], citations=[cite])
            return dict(query_id=None, status="answered", summary="old text", disclaimer=None, sub_answers=[sub])

    monkeypatch.setattr(m, "engine", lambda: Leaky(store, ("9001",)))
    body = ask(client, "2025-06-01")
    s = body["sub_answers"][0]
    assert s["status"] == "abstained" and s["abstain_reason"] == "GUARD_BLOCKED" and s["citations"] == []
    assert body["status"] == "abstained"


def test_coverage_reports_answer_range_and_diff_range(client):
    c = client.get("/api/v1/coverage").json()
    assert c["start"] == "2020-01-01" and c["parts"] == ["9001"]
    assert c["diff_start"] == c["start"] and c["diff_end"] == c["end"]


def test_diff_and_history(client):
    d = client.get("/api/v1/diff", params={"section_id": "9001.4", "date_a": "2021-06-01", "date_b": "2025-06-01"}).json()
    assert d["status"] == "modified" and d["ops"]
    assert len(client.get("/api/v1/sections/9001.4/history").json()) >= 2
    assert client.get("/api/v1/sections/9001.7", params={"as_of": "2025-06-01"}).status_code == 404  # removed 2024


def test_admin_overview_snapshots_sections_and_storage(client):
    overview = client.get("/api/v1/admin/overview")
    assert overview.status_code == 200
    body = overview.json()
    assert body["parts"] == ["9001"]
    assert body["counts"]["snapshots"] > 0
    assert body["storage"]["raw_gzip_bytes_on_disk"] >= 0
    snapshots = client.get("/api/v1/admin/snapshots", params={"part": "9001"}).json()["snapshots"]
    assert snapshots
    section_ids = client.get("/api/v1/admin/sections", params={"part": "9001"}).json()["section_ids"]
    assert "9001.4" in section_ids


def test_admin_watch_and_alert_workflow(client):
    created = client.post("/api/v1/admin/watches", json={
        "section_id": "9001.4",
        "label": "Threshold",
        "created_by": "admin",
        "email_recipients": ["ops@example.com"],
    })
    assert created.status_code == 200
    watch_id = created.json()["watch_id"]
    watches = client.get("/api/v1/admin/watches").json()["watches"]
    assert any(w["watch_id"] == watch_id for w in watches)
    assert watches[0]["delivery_targets"] == [
        {"channel": "email", "destination": "ops@example.com"}
    ]
    assert client.post("/api/v1/admin/watches/remove", json={"watch_id": watch_id}).json()["removed"] == 1
    assert client.get("/api/v1/admin/watches").json()["watches"] == []

    alerts = client.get("/api/v1/admin/alerts").json()["alerts"]
    assert isinstance(alerts, list)
    status = client.get("/api/v1/admin/alerts/delivery-status").json()
    assert "pending" in status and "sent" in status


def test_admin_snapshot_retire_and_restore(client):
    snapshots = client.get("/api/v1/admin/snapshots", params={"part": "9001"}).json()["snapshots"]
    snapshot_id = snapshots[0]["snapshot_id"]
    retired = client.post("/api/v1/admin/snapshots/retire", json={
        "snapshot_id": snapshot_id,
        "reason": "Testing the admin workflow",
    })
    assert retired.status_code == 200
    row = client.get("/api/v1/admin/snapshots", params={"part": "9001"}).json()["snapshots"][0]
    assert row["status"] == "retired"
    restored = client.post("/api/v1/admin/snapshots/restore", json={"snapshot_id": snapshot_id})
    assert restored.status_code == 200


def test_admin_snapshot_controls_validate_configured_part_and_dates(client):
    snapshots = client.get("/api/v1/admin/snapshots", params={"part": "9001", "active_only": "true"}).json()["snapshots"]
    assert snapshots and all(snapshot["status"] == "active" for snapshot in snapshots)

    planned = client.post("/api/v1/admin/snapshots/plan", json={
        "part": "9001", "start": "2020-01-01", "end": "2026-09-01", "max_dates": 5,
    })
    assert planned.status_code == 200
    planned_dates = planned.json()["dates"]
    assert planned_dates[0] == "2020-01-01" and planned_dates[-1] == "2026-09-01"
    assert len(planned_dates) <= 5 and planned_dates == sorted(set(planned_dates))

    bad_part = client.post("/api/v1/admin/snapshots/plan", json={
        "part": "1005", "start": "2021-01-01", "end": "2025-01-01",
    })
    assert bad_part.status_code == 422

    reversed_range = client.post("/api/v1/admin/snapshots/plan", json={
        "part": "9001", "start": "2025-01-01", "end": "2021-01-01",
    })
    assert reversed_range.status_code == 422

    future = (date.today() + timedelta(days=1)).isoformat()
    future_date = client.post("/api/v1/admin/snapshots/fetch", json={
        "part": "9001", "dates": [future],
    })
    assert future_date.status_code == 422


# ---------------------------------------------------------------- Brian's real pipeline
def _scripted_llm():
    """Answers like a careful model: quotes the line of the first excerpt that states an amount, cites [S1]."""
    from copilot_ai.llm import ScriptedChat
    from copilot_ai.prompts import ANSWER_SYSTEM

    def responder(system, user):
        if system != ANSWER_SYSTEM:
            return {}                                  # decomposition / summary: rules take over
        block = re.search(r"\[S1\][^\n]*\nIn force[^\n]*\n(.*?)(?:\n\n\[S2\]|\n\nQuestion:)", user, re.S).group(1)
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        quote = next((ln for ln in lines if "$" in ln), lines[-1])   # the line that states an amount
        return {"answer": f"{quote} [S1]", "citations": ["S1"], "quotes": [{"source": "S1", "text": quote}],
                "insufficient": False}
    return ScriptedChat(responder)


@pytest.fixture
def pipeline_client(store, monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("copilot_ai")
    from copilot_ai.config import Settings
    from copilot_ai.embeddings import HashingEmbedder
    from copilot_ai.index import TemporalIndex
    from copilot_ai.pipeline import CopilotPipeline
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from sync_index import sync

    index = TemporalIndex(":memory:", HashingEmbedder())
    sync(store, index)
    pipe = CopilotPipeline(index, _scripted_llm(), Settings(use_llm_decomposition=False), today=date(2026, 11, 12))
    monkeypatch.setattr(m, "engine", lambda: BrianEngine(pipe))
    return TestClient(m.app)


def test_pipeline_three_dates_through_the_api(pipeline_client):
    assert pipeline_client.get("/api/v1/health").json()["engine"] == "pipeline"
    for on, amount in DATES:
        body = ask(pipeline_client, on)
        s = body["sub_answers"][0]
        assert body["engine"] == "pipeline" and body["status"] == "answered", body
        assert amount in s["answer"], s
        c = s["citations"][0]
        assert c["label"] == "S1" and c["quote"] and c["path"][0].startswith("Title")
        assert c["valid_from"] <= on and (c["valid_to"] is None or on < c["valid_to"])


def test_pipeline_abstains_instead_of_guessing(pipeline_client):
    body = ask(pipeline_client, "2023-06-01", "What colour is the sky on Mars?")
    assert body["status"] == "abstained"
    s = body["sub_answers"][0]
    assert s["abstain_reason"] in {"LOW_RETRIEVAL_CONFIDENCE", "NO_VALID_TEXT", "MODEL_INSUFFICIENT"}
    assert s["citations"] == []


def test_pipeline_coverage_endpoint(pipeline_client):
    c = pipeline_client.get("/api/v1/coverage").json()
    assert c["start"] == "2020-01-01" and c["end"] == "2026-09-01" and c["parts"] == ["9001"]


# ---------------------------------------------------------------- fallback
def test_engine_falls_back_to_stub_when_index_is_missing(store, monkeypatch, tmp_path):
    monkeypatch.setenv("COPILOT_INDEX_PATH", str(tmp_path / "nope.sqlite"))
    eng = build_engine(store, ("9001",))
    assert eng.name == "stub"
    assert not (tmp_path / "nope.sqlite").exists()      # and it did not create an empty index file