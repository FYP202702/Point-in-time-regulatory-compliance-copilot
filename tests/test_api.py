"""API tests. Uses Rami's fictitious Part 9001 (never show it to users). Needs: pip install httpx fastapi."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

import backend.main as m
from backend.engine import StubEngine
from test_data_versioning import ingest, make_mgr

# Worded so the keyword-matching StubEngine can answer it; swap in Brian's question once his pipeline is wired.
Q = "Threshold: this part applies to a consumer loan whose principal amount is how much?"


class _Settings:
    parts = ("9001",)


@pytest.fixture
def client(monkeypatch):
    mgr = make_mgr()
    mgr.fetch_federal_register("9001")
    ingest(mgr)
    st = mgr.store
    monkeypatch.setattr(m, "store", lambda: st)
    monkeypatch.setattr(m, "settings", lambda: _Settings())
    monkeypatch.setattr(m, "engine", lambda: StubEngine(st, ("9001",)))
    return TestClient(m.app)


def ask(client, on):
    r = client.post("/api/v1/ask", json={"question": Q, "as_of": on})
    assert r.status_code == 200, r.text
    return r.json()["sub_answers"][0]


def test_same_question_three_dates_three_answers(client):
    for on, amount in [("2021-06-01", "$50,000"), ("2023-06-01", "$55,000"), ("2025-06-01", "$60,000")]:
        s = ask(client, on)
        assert s["status"] == "answered" and amount in s["answer"]
        assert s["snapshot_date"] == on and s["section_path"]
        c = s["citations"][0]
        assert c["valid_from"] <= on and (c["valid_to"] is None or on < c["valid_to"])


def test_date_before_coverage_is_rejected(client):
    assert client.post("/api/v1/ask", json={"question": Q, "as_of": "2001-01-01"}).status_code == 422


def test_superseded_citation_is_blocked(client, monkeypatch):
    class Leaky:
        name = "leaky"
        def ask(self, q, on):   # always cites the 2022 version, even for 2025
            return [dict(question=q, as_of=on, status="answered", answer="old text",
                         version_ids=["9001.4@2022-07-01"])]
    monkeypatch.setattr(m, "engine", lambda: Leaky())
    s = ask(client, "2025-06-01")
    assert s["status"] == "abstained" and s["citations"] == []


def test_diff_and_history(client):
    d = client.get("/api/v1/diff", params={"section_id": "9001.4", "date_a": "2021-06-01", "date_b": "2025-06-01"}).json()
    assert d["status"] == "modified" and d["ops"]
    assert len(client.get("/api/v1/sections/9001.4/history").json()) >= 2
    assert client.get("/api/v1/sections/9001.7", params={"as_of": "2025-06-01"}).status_code == 404  # removed 2024
