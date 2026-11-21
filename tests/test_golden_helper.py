"""SHARED: the golden-set helper finds triple candidates and catches bad golden rows."""
import json
import sys
from datetime import date
from pathlib import Path

from test_data_versioning import ingest, make_mgr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from golden_helper import candidates, show, validate  # noqa: E402


def test_candidates_and_show():
    m = make_mgr()
    ingest(m)
    c = {r["section_id"]: r for r in candidates(m.store, "9001")}
    assert c["9001.4"]["changed_on"] == ["2022-07-01", "2024-07-01"]
    assert "9001.9" not in c
    rows = show(m.store, "9001.4", [date(2021, 6, 1), date(2023, 6, 1), date(2025, 6, 1)])
    assert ["$50,000" in rows[0]["text"], "$55,000" in rows[1]["text"], "$60,000" in rows[2]["text"]] == [True] * 3


def test_validate_catches_problems(tmp_path):
    m = make_mgr()
    ingest(m)
    good = {"question": "q", "type": "date_sensitive", "group": "t1", "expected_sections": ["9001.4"], "verified_by": "Rami"}
    rows = [
        {**good, "id": "a", "as_of": "2021-06-01", "expected_answer_contains": ["$50,000"]},
        {**good, "id": "b", "as_of": "2023-06-01", "expected_answer_contains": ["$50,000"]},   # same answer: suspicious
        {**good, "id": "c", "as_of": "2025-06-01", "expected_sections": ["9001.7"], "expected_answer_contains": ["x"]},
        {"id": "d", "question": "q", "type": "single", "as_of": "<date>", "expected_sections": []},
    ]
    p = tmp_path / "g.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows))
    out = validate(m.store, str(p))
    text = " ".join(out["problems"])
    assert "9001.7 was not in force on 2025-06-01" in text
    assert "same expected answer" in text
    assert "d: still contains a <placeholder>" in text
    assert out["meets_50"] is False
