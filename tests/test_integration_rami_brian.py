"""
SHARED TEST (Rami + Brian): the full chain on the synthetic part.

eCFR-style XML at 6 dates -> Rami's parser and versioning -> database ->
scripts/sync_index.py -> Brian's index -> Brian's retriever and pipeline.
The same question at three dates must return three different, correct texts,
and a retired snapshot must disappear from Brian's index after a sync.
"""
import sys
from datetime import date
from pathlib import Path

import pytest

# Needs BOTH lanes. In Brian's or Rami's package alone it is skipped;
# once the two folders are merged into one repository it runs.
pytest.importorskip("copilot_ai")
pytest.importorskip("copilot_data")

from copilot_ai.embeddings import HashingEmbedder
from copilot_ai.index import TemporalIndex
from copilot_ai.pipeline import CopilotPipeline
from copilot_ai.retriever import TemporalRetriever
from test_data_versioning import ingest, make_mgr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sync_index import sync  # noqa: E402

Q = "What is the maximum principal amount of a consumer loan covered by this part?"


def build():
    mgr = make_mgr()
    mgr.fetch_federal_register("9001")
    ingest(mgr)
    index = TemporalIndex(":memory:", HashingEmbedder())
    report = sync(mgr.store, index)
    return mgr, index, report


def test_sync_then_three_dates_three_answers(settings, extractive_llm):
    mgr, index, report = build()
    assert report["added_or_updated"] == 9 and report["removed"] == 0
    assert index.coverage() == (date(2020, 1, 1), date(2026, 9, 1))
    p = CopilotPipeline(index, extractive_llm, settings, today=date(2026, 11, 12))
    for on, amount in [(date(2021, 6, 1), "$50,000"), (date(2023, 6, 1), "$55,000"), (date(2025, 6, 1), "$60,000")]:
        sub = p.ask(Q, on).sub_answers[0]
        assert sub.status == "answered" and amount in sub.answer
        # the citation's interval comes straight from Rami's database
        v = mgr.store.version(sub.citations[0].version_id)
        assert v.in_force_on(on)


def test_fr_citations_reach_brians_chunks(settings):
    _, index, _ = build()
    res = TemporalRetriever(index, settings).retrieve(Q, date(2023, 6, 1))
    top = next(r for r in res.chunks if r.chunk.section_id == "9001.4")
    assert top.chunk.fr_citations == ["87 FR 200"]


def test_second_sync_is_a_no_op_and_retire_propagates(settings):
    mgr, index, _ = build()
    assert sync(mgr.store, index)["added_or_updated"] == 0
    # retire a snapshot when amendment dates are unavailable -> intervals change -> index follows
    mgr.store.db.execute("DELETE FROM amendment_dates")
    mgr.rebuild("9001")
    rep = sync(mgr.store, index)
    assert rep["removed"] > 0 and rep["added_or_updated"] > 0
    assert set(index.version_state()) == {v.version_id for v in mgr.store.versions()}
    res = TemporalRetriever(index, settings).retrieve(Q, date(2022, 8, 1))
    assert all(r.chunk.in_force_on(date(2022, 8, 1)) for r in res.chunks)
