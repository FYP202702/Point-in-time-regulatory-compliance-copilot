"""
The flagship regression test (brief, section 7): the same question at three
dates must give three different, correct answers — end to end through the
pipeline, not just retrieval.

Two versions:
  * test_three_dates_pipeline_synthetic  — always runs (fake LLM + synthetic data)
  * test_three_dates_live                 — runs against the REAL index and a REAL model
                                            when COPILOT_LIVE=1. Its expected answers come
                                            from eval/golden_set.jsonl rows with a "triple"
                                            group, written and hand-verified by Rami.
"""
import json
import os
from datetime import date
from pathlib import Path

import pytest

from copilot_ai.pipeline import CopilotPipeline

Q = "What is the maximum principal amount of a consumer loan covered by this part?"


@pytest.mark.parametrize("as_of, expected", [
    (date(2021, 6, 1), "$50,000"),
    (date(2023, 6, 1), "$55,000"),
    (date(2025, 6, 1), "$60,000"),
])
def test_three_dates_pipeline_synthetic(index, settings, extractive_llm, as_of, expected):
    p = CopilotPipeline(index, extractive_llm, settings, today=date(2026, 11, 5))
    ans = p.ask(Q, as_of)
    assert ans.status == "answered", ans.sub_answers[0].abstain_reason
    sub = ans.sub_answers[0]
    assert expected in sub.answer
    assert sub.snapshot_date == as_of.isoformat()                          # states the snapshot date
    assert all(c.path.startswith("Title 12 > Chapter X") for c in sub.citations)  # full section path
    for c in sub.citations:                                                # no out-of-interval citation
        assert c.valid_from <= as_of.isoformat() and (c.valid_to is None or as_of.isoformat() < c.valid_to)


def test_answers_actually_differ(index, settings, extractive_llm):
    p = CopilotPipeline(index, extractive_llm, settings, today=date(2026, 11, 5))
    answers = {p.ask(Q, d).sub_answers[0].answer for d in (date(2021, 6, 1), date(2023, 6, 1), date(2025, 6, 1))}
    assert len(answers) == 3


def test_multi_date_question_is_split_and_each_part_uses_its_date(index, settings, extractive_llm):
    p = CopilotPipeline(index, extractive_llm, settings, today=date(2026, 11, 5))
    ans = p.ask("What was the maximum late payment fee in 2021, and what is it today?", date(2026, 9, 1))
    assert [s.snapshot_date for s in ans.sub_answers] == ["2021-01-01", "2026-09-01"]  # today clamped to coverage end
    assert "$25" in ans.sub_answers[0].answer and "$30" in ans.sub_answers[1].answer
    assert any("latest snapshot" in w for w in ans.sub_answers[1].warnings)


def test_before_coverage_abstains(index, settings, extractive_llm):
    ans = CopilotPipeline(index, extractive_llm, settings).ask(Q, date(2015, 1, 1))
    assert ans.status == "abstained" and ans.sub_answers[0].abstain_reason == "BEFORE_COVERAGE"


def test_period_with_change_inside_warns(index, settings, extractive_llm):
    ans = CopilotPipeline(index, extractive_llm, settings).ask(f"{Q[:-1]} in July 2022?", date(2026, 9, 1))
    sub = ans.sub_answers[0]
    assert sub.snapshot_date == "2022-07-01"
    # 9001.4 changed ON 2022-07-01 (the start), so no change strictly inside — no warning expected:
    assert not any("changed on" in w for w in sub.warnings)
    ans2 = CopilotPipeline(index, extractive_llm, settings).ask(f"{Q[:-1]} in 2022?", date(2026, 9, 1))
    assert any("changed on 2022-07-01" in w for w in ans2.sub_answers[0].warnings)


# ---------------------------------------------------------------------- live
GOLDEN = Path(__file__).resolve().parents[1] / "eval" / "golden_set.jsonl"


def _triples():
    if not GOLDEN.exists():
        return []
    rows = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("group", "").startswith("triple"):
            groups.setdefault(r["group"], []).append(r)
    return [g for g in groups.values() if len(g) >= 3]


@pytest.mark.skipif(os.environ.get("COPILOT_LIVE") != "1", reason="set COPILOT_LIVE=1 with a real index and LLM")
@pytest.mark.parametrize("triple", _triples(), ids=lambda g: g[0]["group"])
def test_three_dates_live(triple):
    from copilot_ai.config import Settings
    from copilot_ai.embeddings import make_embedder
    from copilot_ai.index import TemporalIndex
    from copilot_ai.llm import make_chat_model

    s = Settings()
    p = CopilotPipeline(TemporalIndex(s.index_path, make_embedder(s)), make_chat_model(s), s)
    answers = []
    for row in triple:
        ans = p.ask(row["question"], date.fromisoformat(row["as_of"]))
        sub = ans.sub_answers[0]
        assert sub.status == "answered", f"{row['id']}: {sub.abstain_reason}"
        for needle in row["expected_answer_contains"]:
            assert needle.lower() in sub.answer.lower(), f"{row['id']}: expected {needle!r} in {sub.answer!r}"
        assert {c.section_id for c in sub.citations} & set(row["expected_sections"])
        answers.append(sub.answer)
    assert len(set(answers)) == len(answers)
