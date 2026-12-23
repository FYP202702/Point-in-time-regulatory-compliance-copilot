"""
THE HARD PART: a superseded provision must never win retrieval for a date on
which it was not in force. These tests attack the boundaries of the intervals.
"""
from datetime import date, timedelta

import pytest

from copilot_ai.retriever import NaiveMergedRetriever, TemporalRetriever

THRESHOLD_Q = "What is the maximum principal amount of a consumer loan covered by this part?"


@pytest.mark.parametrize("as_of, expected, forbidden", [
    (date(2021, 6, 1), "$50,000", ["$55,000", "$60,000"]),
    (date(2023, 6, 1), "$55,000", ["$50,000", "$60,000"]),
    (date(2025, 6, 1), "$60,000", ["$50,000", "$55,000"]),
])
def test_three_dates_three_texts(index, settings, as_of, expected, forbidden):
    res = TemporalRetriever(index, settings).retrieve(THRESHOLD_Q, as_of)
    texts = " ".join(r.chunk.text for r in res.chunks)
    assert expected in texts
    for f in forbidden:
        assert f not in texts, f"superseded text {f} leaked into retrieval for {as_of}"


def test_valid_from_is_inclusive_and_valid_to_exclusive(index, settings):
    r = TemporalRetriever(index, settings)
    change = date(2022, 7, 1)
    before = " ".join(c.chunk.text for c in r.retrieve(THRESHOLD_Q, change - timedelta(days=1)).chunks)
    on = " ".join(c.chunk.text for c in r.retrieve(THRESHOLD_Q, change).chunks)
    assert "$50,000" in before and "$55,000" not in before
    assert "$55,000" in on and "$50,000" not in on


def test_repealed_section_is_not_retrieved_after_repeal(index, settings):
    q = "How many business days does the creditor have to deliver the cost disclosure?"
    r = TemporalRetriever(index, settings)
    assert any(c.chunk.section_id == "9001.7" for c in r.retrieve(q, date(2022, 1, 1)).chunks)
    assert all(c.chunk.section_id != "9001.7" for c in r.retrieve(q, date(2024, 1, 1)).chunks)


def test_adversarial_wording_cannot_pull_old_text(index, settings):
    """The question quotes the OLD amount word for word; the old version must still not appear."""
    q = "Is the late payment fee limit still $25 for any single late payment?"
    res = TemporalRetriever(index, settings).retrieve(q, date(2025, 1, 1))
    assert all("$25" not in c.chunk.text for c in res.chunks)
    assert any("$30" in c.chunk.text for c in res.chunks)


def test_every_result_in_force_across_many_dates(index, settings):
    r = TemporalRetriever(index, settings)
    d = date(2020, 1, 1)
    while d < date(2026, 9, 1):
        for rc in r.retrieve("late fee threshold disclosure records", d, k=10).chunks:
            assert rc.chunk.in_force_on(d)
        d += timedelta(days=45)


def test_cross_reference_hop_uses_same_date(index, settings):
    """§ 9001.5 (2023 version) points to § 9001.2(b), which points to § 9001.4 — all at the same date."""
    # k=1 so that 9001.2 / 9001.4 can only arrive through cross-references, not by direct ranking
    res = TemporalRetriever(index, settings).retrieve("late payment fee limit", date(2023, 6, 1), k=1)
    hops = {rc.chunk.section_id: rc for rc in res.chunks}
    assert "9001.5" in hops
    assert "9001.2" in hops and hops["9001.2"].hop >= 2
    if "9001.4" in hops:
        assert "$55,000" in hops["9001.4"].chunk.text  # the 2023 threshold, not 2021's or 2025's


def test_naive_baseline_does_leak(index, settings):
    """Sanity check of the measurement: a merged index DOES return superseded text. Our retriever does not."""
    naive = NaiveMergedRetriever(index, settings).retrieve(THRESHOLD_Q, date(2025, 6, 1), k=6)
    leaked = [rc for rc in naive.chunks if not rc.chunk.in_force_on(date(2025, 6, 1))]
    assert leaked, "if the baseline never leaks, the leakage metric cannot show anything"
