"""Embedding reuse in the index, and the API embedder's retry / dimensions behaviour (offline)."""
from datetime import date

import numpy as np
import pytest

from copilot_ai import embeddings as emb_mod
from copilot_ai.embeddings import HashingEmbedder, OpenAICompatibleEmbedder
from copilot_ai.index import TemporalIndex
from copilot_shared.contract import SectionVersion


class CountingEmbedder(HashingEmbedder):
    def __init__(self):
        super().__init__(64)
        self.texts_embedded = 0

    def embed(self, texts):
        self.texts_embedded += len(texts)
        return super().embed(texts)


def sv(vid, text, vfrom, vto=None):
    return SectionVersion(version_id=vid, section_id="9.1", part="9", heading="§ 9.1 Fees.",
                          path=["Title 12", "Part 9", "§ 9.1"], text=text,
                          valid_from=vfrom, valid_to=vto, fr_citations=[])


A = "(a) A creditor shall disclose the annual percentage rate before consummation."
B = "(b) A creditor shall disclose the finance charge before consummation."
B2 = "(b) A creditor shall disclose the finance charge and the amount financed before consummation."


def test_unchanged_paragraphs_are_not_embedded_again():
    e = CountingEmbedder()
    idx = TemporalIndex(":memory:", e)
    idx.add_versions([sv("9.1@2020-01-01", A + "\n" + B, date(2020, 1, 1), date(2022, 1, 1))], max_tokens=15, min_tokens=1)
    first = e.texts_embedded
    assert first >= 2
    idx.add_versions([sv("9.1@2022-01-01", A + "\n" + B2, date(2022, 1, 1))], max_tokens=15, min_tokens=1)
    assert e.texts_embedded - first < first          # paragraph (a) reused, only the changed one embedded
    assert idx.last_embedded >= 1


def test_rerunning_the_same_versions_embeds_nothing():
    e = CountingEmbedder()
    idx = TemporalIndex(":memory:", e)
    v = [sv("9.1@2020-01-01", A + "\n" + B, date(2020, 1, 1))]
    n1 = idx.add_versions(v, max_tokens=15, min_tokens=1)
    done = e.texts_embedded
    n2 = idx.add_versions(v, max_tokens=15, min_tokens=1)
    assert n1 == n2 and e.texts_embedded == done and idx.last_embedded == 0
    assert idx.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == n1      # replaced, not duplicated


def test_reused_vectors_are_identical_to_fresh_ones():
    e = CountingEmbedder()
    idx = TemporalIndex(":memory:", e)
    idx.add_versions([sv("9.1@2020-01-01", A, date(2020, 1, 1), date(2022, 1, 1)),
                      sv("9.1@2022-01-01", A, date(2022, 1, 1))], max_tokens=50, min_tokens=1)
    blobs = [r[0] for r in idx.db.execute("SELECT embedding FROM chunks ORDER BY version_id").fetchall()]
    assert blobs[0] == blobs[1] and np.frombuffer(blobs[0], dtype=np.float32).shape == (64,)


# ------------------------------------------------------------------ API embedder
class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._p, self.headers, self.text = status, payload or {}, headers or {}, str(payload)

    def json(self):
        return self._p


def _ok(n, dim=4):
    return _Resp(200, {"data": [{"index": i, "embedding": [1.0] + [0.0] * (dim - 1)} for i in range(n)]})


def test_api_embedder_retries_rate_limits_and_sends_dimensions(monkeypatch):
    sent, replies = [], [_Resp(429, headers={"Retry-After": "0"}), _ok(2)]
    monkeypatch.setattr(emb_mod.requests, "post", lambda url, json, headers, timeout: (sent.append(json), replies.pop(0))[1])
    monkeypatch.setattr(emb_mod.time, "sleep", lambda s: None)
    e = OpenAICompatibleEmbedder("https://x/v1", "key", "gemini-embedding-2", dimensions=4)
    out = e.embed(["a", "b"])
    assert out.shape == (2, 4) and len(sent) == 2 and sent[0]["dimensions"] == 4
    assert e.name == "api:gemini-embedding-2:4"


def test_api_embedder_gives_a_clear_error_for_bad_key(monkeypatch):
    monkeypatch.setattr(emb_mod.requests, "post", lambda url, json, headers, timeout: _Resp(400, {"error": "API key not valid"}))
    with pytest.raises(RuntimeError, match="HTTP 400"):
        OpenAICompatibleEmbedder("https://x/v1", "bad", "m").embed(["a"])


def test_api_embedder_batches(monkeypatch):
    calls = []
    monkeypatch.setattr(emb_mod.requests, "post",
                        lambda url, json, headers, timeout: (calls.append(len(json["input"])), _ok(len(json["input"])))[1])
    OpenAICompatibleEmbedder("https://x/v1", None, "m", batch_size=2).embed(["a", "b", "c", "d", "e"])
    assert calls == [2, 2, 1]


# ------------------------------------------------------------------ quota ends half-way
class FailsOnSecondCall(HashingEmbedder):
    batch_size = 2

    def __init__(self):
        super().__init__(64)
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        if self.calls == 2:
            raise emb_mod.QuotaExhausted("daily limit")
        return super().embed(texts)


def test_vectors_received_before_the_quota_ended_are_kept(tmp_path):
    texts = [f"(a) Paragraph number {i} about disclosures and fees for consumers." for i in range(6)]
    versions = [sv(f"9.1@{2020 + i}-01-01", t, date(2020 + i, 1, 1), date(2021 + i, 1, 1)) for i, t in enumerate(texts)]
    path = str(tmp_path / "idx.sqlite")
    e1 = FailsOnSecondCall()
    idx = TemporalIndex(path, e1)
    with pytest.raises(emb_mod.QuotaExhausted):
        idx.add_versions(versions, max_tokens=50, min_tokens=1)
    assert idx.last_embedded == 2            # the first batch of 2 was received and saved
    idx.db.close()
    e2 = CountingEmbedder()
    e2.name = e1.name                         # same embedder identity so the index accepts it
    idx2 = TemporalIndex(path, e2)
    idx2.add_versions(versions, max_tokens=50, min_tokens=1)
    assert e2.texts_embedded == 4            # 6 distinct paragraphs, 2 came from the safety copy


def test_daily_quota_stops_at_once_without_retries(monkeypatch):
    body = {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "58933s"}]}}
    calls = []
    monkeypatch.setattr(emb_mod.requests, "post", lambda url, json, headers, timeout: (calls.append(1), _Resp(429, body))[1])
    monkeypatch.setattr(emb_mod.time, "sleep", lambda s: None)
    with pytest.raises(emb_mod.QuotaExhausted, match="16.4 hours"):
        OpenAICompatibleEmbedder("https://x/v1", "k", "m").embed(["a"])
    assert len(calls) == 1


def test_short_rate_limit_is_still_retried(monkeypatch):
    body = {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "20s"}]}}
    replies = [_Resp(429, body), _ok(1)]
    monkeypatch.setattr(emb_mod.requests, "post", lambda url, json, headers, timeout: replies.pop(0))
    monkeypatch.setattr(emb_mod.time, "sleep", lambda s: None)
    assert OpenAICompatibleEmbedder("https://x/v1", "k", "m").embed(["a"]).shape[0] == 1


def test_cross_reference_hop_makes_no_extra_embedding_requests():
    # Free-tier quotas count every text sent: one question must cost ONE request, even when it
    # follows a cross-reference into a section that has several chunks.
    from copilot_ai.config import Settings
    from copilot_ai.retriever import TemporalRetriever

    def sec(sid, text):
        return SectionVersion(version_id=f"{sid}@2020-01-01", section_id=sid, part="9", heading=f"§ {sid} Heading.",
                              path=["Title 12", "Part 9", f"§ {sid}"], text=text, valid_from=date(2020, 1, 1),
                              valid_to=None, fr_citations=[])

    long = "\n".join(f"({c}) Rescission notice {i}: the obligor may cancel the transaction within three business days "
                     f"after receiving the material disclosures and the forms described here."
                     for i, c in enumerate("abcdef"))
    e = CountingEmbedder()
    idx = TemporalIndex(":memory:", e)
    idx.add_versions([sec("9001.1", "(a) The late fee rules are set out in § 9001.2 and must be followed."), sec("9001.2", long)],
                     max_tokens=30, min_tokens=1)
    assert len(idx.section_chunks_at("9001.2", date(2024, 1, 1))) > 1          # the hop target really has several chunks
    s = Settings()
    s.embedder, s.retrieval_mode = "hashing", "hybrid"
    before = e.texts_embedded
    res = TemporalRetriever(idx, s).retrieve("What are the late fee rules?", date(2024, 1, 1))
    assert any(r.hop >= 2 for r in res.chunks)                              # a hop happened
    assert e.texts_embedded - before == 1                                   # ...and cost only the question
