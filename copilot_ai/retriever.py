"""
Date-filtered hybrid retrieval with cross-reference hops.

Pipeline for one (sub-)question and one date D:

  1. pool   = index.pool_at(D)                 <- only chunks in force on D
  2. dense  = cosine(query_vec, pool vectors)
  3. sparse = BM25(query tokens) over the pool
  4. fuse   = Reciprocal Rank Fusion of the two rankings
  5. boost  = sections the question names explicitly ("§ 1026.18") are pinned
  6. diversify: at most N chunks per section in the top-k
  7. hop    = follow "§ 1026.2(a)(17)"-style cross-references found in the
              retrieved text, resolved AT THE SAME DATE D (multi-hop)
  8. guard  = assert every returned chunk is in force on D

Why hybrid: regulation questions mix exact identifiers ("1026.18", "APR",
"Regulation Z") that BM25 handles well, with paraphrases ("how late can the
lender send the form?") that embeddings handle well. RRF combines the two
rankings without having to calibrate their very different score scales.
RRF(d) = Σ_r 1 / (k + rank_r(d)),  k = 60 (the value from the original RRF paper).
"""
from __future__ import annotations

import re
import time
from datetime import date

import numpy as np

from .bm25 import tokenize
from .config import Settings
from .index import Pool, TemporalIndex
from .models import Chunk, RetrievalResult, RetrievedChunk

# "§ 1026.18", "§§ 1026.18 and 1026.19", "section 1026.2(a)(17)", "12 CFR 1026.4"
_SECTION_REF = re.compile(r"(?:§+\s*|section\s+|CFR\s+)(\d{3,4}\.\d+[a-z]?)", re.I)
_BARE_SECTION = re.compile(r"\b(\d{3,4}\.\d+[a-z]?)\b")


class TemporalLeakError(AssertionError):
    """Raised if a chunk not in force on the requested date ever reaches the caller."""


def referenced_sections(text: str) -> list[str]:
    found = _SECTION_REF.findall(text)
    # "§§ 1026.18 and 1026.19": pick up the bare numbers that follow a § as well
    if "§" in text:
        found += _BARE_SECTION.findall(text)
    seen: dict[str, None] = {}
    for s in found:
        seen.setdefault(s, None)
    return list(seen)


def _ranks(scores: np.ndarray) -> np.ndarray:
    """rank[i] = 1-based position of item i when sorted by score descending."""
    order = np.argsort(-scores, kind="stable")
    ranks = np.empty_like(order)
    ranks[order] = np.arange(1, len(scores) + 1)
    return ranks


class TemporalRetriever:
    def __init__(self, index: TemporalIndex, settings: Settings | None = None):
        self.index = index
        self.s = settings or Settings()
        self._qv: tuple[str, np.ndarray] | None = None

    def _query_vec(self, query: str) -> np.ndarray:
        """One embedding per question, reused by every step (the free API tier counts each text)."""
        if self._qv is None or self._qv[0] != query:
            self._qv = (query, self.index.embedder.embed([query])[0])
        return self._qv[1]

    # ------------------------------------------------------------------ core
    def _rank_pool(self, pool: Pool, query: str, mode: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        n = len(pool.chunks)
        dense = np.zeros(n, dtype=np.float32)
        sparse = np.zeros(n, dtype=np.float32)
        if n == 0:
            return dense, sparse, dense
        if mode in ("hybrid", "dense"):
            q = self._query_vec(query)
            dense = pool.embeddings @ q
        if mode in ("hybrid", "bm25"):
            sparse = np.asarray(pool.bm25.scores(tokenize(query)), dtype=np.float32)
        if mode == "dense":
            fused = 1.0 / (self.s.rrf_k + _ranks(dense))
        elif mode == "bm25":
            fused = 1.0 / (self.s.rrf_k + _ranks(sparse))
        else:
            fused = 1.0 / (self.s.rrf_k + _ranks(dense)) + 1.0 / (self.s.rrf_k + _ranks(sparse))
            # A chunk with zero keyword overlap must not get a BM25 rank bonus by tie order.
            fused = np.where(sparse > 0, fused, 1.0 / (self.s.rrf_k + _ranks(dense)))
        return dense, sparse, fused.astype(np.float32)

    def _select(self, pool: Pool, fused: np.ndarray, dense: np.ndarray, sparse: np.ndarray,
                pinned: set[str], k: int) -> list[RetrievedChunk]:
        order = list(np.argsort(-fused, kind="stable"))
        # Pinned sections (named in the question) go first, in fused order.
        order.sort(key=lambda i: 0 if pool.chunks[i].section_id in pinned else 1)
        per_section: dict[str, int] = {}
        out: list[RetrievedChunk] = []
        for i in order:
            c = pool.chunks[i]
            # Relevance floor: no keyword overlap AND weak semantic match => noise, don't pad the context with it.
            if c.section_id not in pinned and sparse[i] <= 0 and dense[i] < self.s.min_dense_score:
                continue
            if per_section.get(c.section_id, 0) >= self.s.max_chunks_per_section:
                continue
            per_section[c.section_id] = per_section.get(c.section_id, 0) + 1
            out.append(RetrievedChunk(c, float(fused[i]), float(dense[i]), float(sparse[i])))
            if len(out) >= k:
                break
        return out

    def _follow_xrefs(self, as_of: date, results: list[RetrievedChunk], query: str) -> list[RetrievedChunk]:
        """Multi-hop: pull in sections that retrieved text points to, at the same date."""
        have = {r.chunk.section_id for r in results}
        frontier = list(results)
        added: list[RetrievedChunk] = []
        for hop in range(2, self.s.max_xref_hops + 2):
            next_frontier: list[RetrievedChunk] = []
            for r in frontier:
                for sec in referenced_sections(r.chunk.text):
                    if sec in have:
                        continue
                    chunks = self.index.section_chunks_at(sec, as_of)
                    if not chunks:
                        continue  # referenced section not in our slice or not in force on as_of
                    best = self._best_chunk_for(chunks, query, r.chunk.text)
                    have.add(sec)
                    rc = RetrievedChunk(best, score=r.score * 0.5, hop=hop, via=r.chunk.chunk_id)
                    added.append(rc)
                    next_frontier.append(rc)
            frontier = next_frontier
            if not frontier:
                break
        return added

    def _best_chunk_for(self, chunks: list[Chunk], query: str, referring_text: str) -> Chunk:
        if len(chunks) == 1:
            return chunks[0]
        # Prefer the paragraph that was referenced, e.g. "(a)(17)" in "§ 1026.2(a)(17)".
        m = re.search(re.escape(chunks[0].section_id) + r"(\([a-z]\))", referring_text)
        if m:
            for c in chunks:
                if c.paragraph_label and c.paragraph_label.startswith(m.group(1)):
                    return c
        try:        # stored vectors + the question vector already computed: no new API requests
            q = self._query_vec(query)
            vecs = self.index.vectors_for([c.chunk_id for c in chunks])
            return chunks[int(np.argmax(vecs @ q))]
        except Exception:  # noqa: BLE001  e.g. quota ended: the first paragraph is a safe default
            return chunks[0]

    # ---------------------------------------------------------------- public
    def retrieve(self, query: str, as_of: date, k: int | None = None, mode: str | None = None,
                 follow_xrefs: bool | None = None) -> RetrievalResult:
        t0 = time.perf_counter()
        k = k or self.s.top_k
        mode = mode or self.s.retrieval_mode
        follow = self.s.follow_cross_references if follow_xrefs is None else follow_xrefs

        pool = self.index.pool_at(as_of)
        dense, sparse, fused = self._rank_pool(pool, query, mode)
        pinned = set(referenced_sections(query))
        results = self._select(pool, fused, dense, sparse, pinned, k)
        if follow and results:
            results += self._follow_xrefs(as_of, results, query)

        # Defence in depth: this can only fire if someone breaks the SQL filter.
        for r in results:
            if not r.chunk.in_force_on(as_of):
                raise TemporalLeakError(
                    f"{r.chunk.chunk_id} valid {r.chunk.valid_from}..{r.chunk.valid_to} returned for {as_of}"
                )

        return RetrievalResult(
            as_of=as_of,
            chunks=results,
            candidates_considered=len(pool.chunks),
            top_dense=float(dense.max()) if len(dense) else 0.0,
            top_bm25=float(sparse.max()) if len(sparse) else 0.0,
            elapsed_ms=(time.perf_counter() - t0) * 1000,
        )


class NaiveMergedRetriever(TemporalRetriever):
    """
    BASELINE FOR THE EVALUATION ONLY.
    Ranks over every version of every section (a 'single current index' that
    also contains history) and ignores the date. Used to measure how often a
    merged index lets a superseded provision win — i.e. to show what the
    temporal design buys. Never wire this into the application.
    """

    def retrieve(self, query: str, as_of: date, k: int | None = None, mode: str | None = None,
                 follow_xrefs: bool | None = None) -> RetrievalResult:
        t0 = time.perf_counter()
        k = k or self.s.top_k
        mode = mode or self.s.retrieval_mode
        pool = self.index.pool_all_versions()
        dense, sparse, fused = self._rank_pool(pool, query, mode)
        results = self._select(pool, fused, dense, sparse, set(referenced_sections(query)), k)
        return RetrievalResult(as_of, results, len(pool.chunks),
                               float(dense.max()) if len(dense) else 0.0,
                               float(sparse.max()) if len(sparse) else 0.0,
                               (time.perf_counter() - t0) * 1000)
