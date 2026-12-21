"""
The temporal index: every chunk of every section version, with its validity
interval stored as two indexed columns.

THE key design decision of this lane
------------------------------------
The date filter is a SQL WHERE clause applied BEFORE any ranking:

    WHERE valid_from <= :d AND (valid_to IS NULL OR valid_to > :d)

Ranking (BM25 + embeddings) then only ever sees chunks that were in force on
the requested date. A superseded provision cannot "win" retrieval because it is
not in the candidate pool at all. This is different from — and much stronger
than — retrieving from a merged index and filtering or mentioning the date
afterwards, which the brief explicitly says does not implement the project.

Storage: SQLite (one file, no server) with embeddings stored as float32 BLOBs.
Title 12 Chapter X with a bounded set of dates is in the order of tens of
thousands of chunks, so a brute-force dot product over the filtered pool takes
milliseconds with numpy. If the corpus grows, the same table maps one-to-one
onto PostgreSQL + pgvector (Tony's database) — see the explanation document.

ISO dates ("2024-03-01") sort lexicographically in date order, so comparing
TEXT columns is a correct date comparison.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from .bm25 import BM25, tokenize
from .chunking import chunk_section
from .embeddings import Embedder
from .models import Chunk, SectionVersion

SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id        TEXT PRIMARY KEY,
    version_id      TEXT NOT NULL,
    section_id      TEXT NOT NULL,
    part            TEXT NOT NULL,
    heading         TEXT NOT NULL,
    path_json       TEXT NOT NULL,
    paragraph_label TEXT,
    text            TEXT NOT NULL,
    valid_from      TEXT NOT NULL,
    valid_to        TEXT,
    chunk_index     INTEGER NOT NULL,
    fr_json         TEXT NOT NULL DEFAULT '[]',
    tokens_json     TEXT NOT NULL,
    embedding       BLOB NOT NULL,
    text_hash       TEXT
);
CREATE INDEX IF NOT EXISTS ix_chunks_validity ON chunks(valid_from, valid_to);
CREATE INDEX IF NOT EXISTS ix_chunks_section  ON chunks(section_id, valid_from);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vec_cache (text_hash TEXT PRIMARY KEY, embedding BLOB NOT NULL);
"""

_POST_SCHEMA = "CREATE INDEX IF NOT EXISTS ix_chunks_hash ON chunks(text_hash);"

_VALID_AT = "valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)"


@dataclass
class Pool:
    """All chunks in force on one date, ready for ranking."""
    as_of: date
    chunks: list[Chunk]
    embeddings: np.ndarray
    bm25: BM25


class TemporalIndex:
    def __init__(self, path: str | Path, embedder: Embedder, pool_cache_size: int = 32):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(chunks)").fetchall()]
        if "text_hash" not in cols:          # index made by an older version of this code
            self.db.execute("ALTER TABLE chunks ADD COLUMN text_hash TEXT")
        self.db.execute(_POST_SCHEMA)
        self.embedder = embedder
        self._check_embedder()
        self._pools: OrderedDict[str, Pool] = OrderedDict()
        self._pool_cache_size = pool_cache_size
        self.last_embedded = 0          # chunks sent to the embedder by the latest add_versions()

    # ------------------------------------------------------------------ meta
    def _get_meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    def _check_embedder(self) -> None:
        stored = self._get_meta("embedder")
        if stored is None:
            self._set_meta("embedder", self.embedder.name)
            self.db.commit()
        elif stored != self.embedder.name:
            raise RuntimeError(
                f"Index was built with embedder '{stored}' but '{self.embedder.name}' is configured. "
                "Rebuild the index (scripts/build_index.py --rebuild) or change EMBEDDER."
            )

    def set_coverage(self, start: date, end: date) -> None:
        """Earliest snapshot date we hold, and the eCFR 'up to date as of' date of the latest one."""
        self._set_meta("coverage_start", start.isoformat())
        self._set_meta("coverage_end", end.isoformat())
        self.db.commit()

    def coverage(self) -> tuple[date | None, date | None]:
        s, e = self._get_meta("coverage_start"), self._get_meta("coverage_end")
        return (date.fromisoformat(s) if s else None, date.fromisoformat(e) if e else None)

    # --------------------------------------------------------------- writing
    def _known_vectors(self, hashes: list[str]) -> dict[str, bytes]:
        """Embeddings already stored for identical chunk text (most paragraphs are unchanged between versions).
        Also reads vec_cache: vectors received from the API in an earlier run that stopped half-way."""
        found: dict[str, bytes] = {}
        for i in range(0, len(hashes), 500):
            part = hashes[i : i + 500]
            q = ",".join("?" * len(part))
            for h, blob in self.db.execute(
                f"SELECT text_hash, embedding FROM chunks WHERE text_hash IN ({q}) GROUP BY text_hash", part
            ).fetchall():
                found[h] = blob
            for h, blob in self.db.execute(
                f"SELECT text_hash, embedding FROM vec_cache WHERE text_hash IN ({q})", part
            ).fetchall():
                found.setdefault(h, blob)
        return found

    def clear_vector_cache(self) -> None:
        """Drop the safety copies once every chunk row holds its vector (saves disk)."""
        self.db.execute("DELETE FROM vec_cache")
        self.db.commit()

    def add_versions(self, versions: list[SectionVersion], max_tokens: int = 350, min_tokens: int = 40) -> int:
        """
        Chunk, embed and store section versions. Re-adding a version replaces its chunks (idempotent).
        A chunk whose text is already in the index (same paragraph in an older version, or from an
        interrupted earlier run) reuses its stored embedding instead of calling the embedder again.
        """
        chunks: list[Chunk] = []
        for sv in versions:
            chunks.extend(chunk_section(sv, max_tokens, min_tokens))
        if not chunks:
            for sv in versions:
                self.db.execute("DELETE FROM chunks WHERE version_id = ?", (sv.version_id,))
            self.db.commit()
            return 0
        hashes = [hashlib.sha256(c.text.encode("utf-8")).hexdigest() for c in chunks]
        known = self._known_vectors(sorted(set(hashes)))          # look BEFORE deleting the old rows
        fresh = [h for h in dict.fromkeys(hashes) if h not in known]
        text_of = {h: c.text for h, c in zip(hashes, chunks)}
        step = int(getattr(self.embedder, "batch_size", 32) or 32)
        done_now = 0
        try:
            for i in range(0, len(fresh), step):
                part = fresh[i : i + step]
                vecs = self.embedder.embed([text_of[h] for h in part])
                blobs = {h: vecs[j].astype(np.float32).tobytes() for j, h in enumerate(part)}
                known.update(blobs)
                # Saved at once: if the API quota ends later in this step, these vectors are not lost
                # (the provider already counted them against the daily limit).
                self.db.executemany("INSERT OR REPLACE INTO vec_cache(text_hash, embedding) VALUES (?, ?)", list(blobs.items()))
                self.db.commit()
                done_now += len(part)
        finally:
            self.last_embedded = done_now
        for sv in versions:
            self.db.execute("DELETE FROM chunks WHERE version_id = ?", (sv.version_id,))
        rows = [
            (
                c.chunk_id, c.version_id, c.section_id, c.part, c.heading, json.dumps(c.path),
                c.paragraph_label, c.text, c.valid_from.isoformat(),
                c.valid_to.isoformat() if c.valid_to else None, c.chunk_index,
                json.dumps(c.fr_citations), json.dumps(tokenize(c.text)), known[hashes[i]], hashes[i],
            )
            for i, c in enumerate(chunks)
        ]
        self.db.executemany("INSERT OR REPLACE INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        self._pools.clear()  # cached pools are now stale
        self.last_embedded = len(fresh)
        return len(chunks)

    def retire_version(self, version_id: str) -> int:
        """Called when Rami's snapshot manager retires a snapshot/version."""
        n = self.db.execute("DELETE FROM chunks WHERE version_id = ?", (version_id,)).rowcount
        self.db.commit()
        self._pools.clear()
        return n

    def close_version(self, version_id: str, valid_to: date) -> None:
        """A newer version arrived: set the end of the old one's interval."""
        self.db.execute("UPDATE chunks SET valid_to = ? WHERE version_id = ?", (valid_to.isoformat(), version_id))
        self.db.commit()
        self._pools.clear()

    # --------------------------------------------------------------- reading
    @staticmethod
    def _row_to_chunk(r: tuple) -> Chunk:
        return Chunk(
            chunk_id=r[0], version_id=r[1], section_id=r[2], part=r[3], heading=r[4],
            path=json.loads(r[5]), paragraph_label=r[6], text=r[7],
            valid_from=date.fromisoformat(r[8]), valid_to=date.fromisoformat(r[9]) if r[9] else None,
            chunk_index=r[10], fr_citations=json.loads(r[11]),
        )

    _COLS = ("chunk_id, version_id, section_id, part, heading, path_json, paragraph_label, text, "
             "valid_from, valid_to, chunk_index, fr_json")

    def pool_at(self, as_of: date) -> Pool:
        """Every chunk in force on `as_of`. This is where point-in-time correctness is enforced."""
        key = as_of.isoformat()
        if key in self._pools:
            self._pools.move_to_end(key)
            return self._pools[key]
        rows = self.db.execute(
            f"SELECT {self._COLS}, tokens_json, embedding FROM chunks WHERE {_VALID_AT} ORDER BY chunk_id",
            (key, key),
        ).fetchall()
        chunks = [self._row_to_chunk(r) for r in rows]
        tokens = [json.loads(r[12]) for r in rows]
        if rows:
            emb = np.vstack([np.frombuffer(r[13], dtype=np.float32) for r in rows])
        else:
            emb = np.zeros((0, max(self.embedder.dim, 1)), dtype=np.float32)
        pool = Pool(as_of, chunks, emb, BM25(tokens))
        self._pools[key] = pool
        if len(self._pools) > self._pool_cache_size:
            self._pools.popitem(last=False)
        return pool

    def pool_all_versions(self) -> Pool:
        """
        Every chunk of every version, IGNORING dates.
        Exists ONLY for the naive baseline in the evaluation (to measure how much
        temporal leakage a merged index produces). Never used by the pipeline.
        """
        rows = self.db.execute(f"SELECT {self._COLS}, tokens_json, embedding FROM chunks ORDER BY chunk_id").fetchall()
        chunks = [self._row_to_chunk(r) for r in rows]
        tokens = [json.loads(r[12]) for r in rows]
        emb = np.vstack([np.frombuffer(r[13], dtype=np.float32) for r in rows]) if rows else np.zeros((0, 1), np.float32)
        return Pool(date.min, chunks, emb, BM25(tokens))

    def section_chunks_at(self, section_id: str, as_of: date) -> list[Chunk]:
        rows = self.db.execute(
            f"SELECT {self._COLS} FROM chunks WHERE section_id = ? AND {_VALID_AT} ORDER BY chunk_index",
            (section_id, as_of.isoformat(), as_of.isoformat()),
        ).fetchall()
        return [self._row_to_chunk(r) for r in rows]

    def vectors_for(self, chunk_ids: list[str]) -> np.ndarray:
        """Stored vectors of these chunks (no API call): used so cross-reference hops never re-embed text."""
        q = ",".join("?" * len(chunk_ids))
        rows = {r[0]: np.frombuffer(r[1], dtype=np.float32)
                for r in self.db.execute(f"SELECT chunk_id, embedding FROM chunks WHERE chunk_id IN ({q})", chunk_ids)}
        return np.stack([rows[c] for c in chunk_ids])

    def version_boundaries(self, section_id: str, start: date, end: date) -> list[date]:
        """Dates in (start, end] on which `section_id` changed. Used for the 'changed during this period' warning."""
        rows = self.db.execute(
            "SELECT DISTINCT valid_from FROM chunks WHERE section_id = ? AND valid_from > ? AND valid_from <= ? "
            "UNION SELECT DISTINCT valid_to FROM chunks WHERE section_id = ? AND valid_to > ? AND valid_to <= ?",
            (section_id, start.isoformat(), end.isoformat(), section_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        return sorted(date.fromisoformat(r[0]) for r in rows if r[0])

    def version_state(self) -> dict[str, str | None]:
        """{version_id: valid_to} for every indexed version. Used by scripts/sync_index.py to find what changed."""
        rows = self.db.execute("SELECT DISTINCT version_id, valid_to FROM chunks").fetchall()
        return {r[0]: r[1] for r in rows}

    def stats(self) -> dict:
        n_chunks, n_versions, n_sections = self.db.execute(
            "SELECT COUNT(*), COUNT(DISTINCT version_id), COUNT(DISTINCT section_id) FROM chunks"
        ).fetchone()
        cs, ce = self.coverage()
        return {
            "chunks": n_chunks, "versions": n_versions, "sections": n_sections,
            "embedder": self.embedder.name,
            "coverage_start": cs.isoformat() if cs else None,
            "coverage_end": ce.isoformat() if ce else None,
        }
