"""
The section-version database: schema and every read/write the lane needs.

Storage design (answers the brief's "principal risk": full snapshots are 39 MB each)
------------------------------------------------------------------------------------
We never store a snapshot's text as a whole. Instead:

  snapshots           one row per fetched (part, date): metadata only, plus the
                      licence recorded at ingestion time (brief requirement)
  section_texts       each DISTINCT section text stored ONCE, keyed by its
                      SHA-256 (content-addressed). A section unchanged across
                      ten snapshots costs one row.
  snapshot_sections   (snapshot, section) -> text hash. Tiny rows.
  section_versions    derived from the two tables above by versioning.py:
                      one row per (section, interval) — what Brian indexes.

So "the snapshot for date D" is a query on section_versions, not a stored copy.
Retiring a snapshot just marks it retired and re-derives the versions.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable

from copilot_shared.contract import LICENCE, SQL_VALID_AT, SectionVersion, iso, to_date

from .db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id      TEXT PRIMARY KEY,
    title            INTEGER NOT NULL,
    part             TEXT NOT NULL,
    snapshot_date    TEXT NOT NULL,
    fetched_at       TEXT NOT NULL,
    source_url       TEXT NOT NULL,
    up_to_date_as_of TEXT,
    xml_sha256       TEXT NOT NULL,
    xml_bytes        INTEGER NOT NULL,
    raw_path         TEXT,
    n_sections       INTEGER NOT NULL,
    licence          TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'active',
    retired_at       TEXT,
    retired_reason   TEXT
);
CREATE INDEX IF NOT EXISTS ix_snapshots_part_date ON snapshots(part, snapshot_date);
CREATE TABLE IF NOT EXISTS section_texts (
    text_sha256 TEXT PRIMARY KEY,
    section_id  TEXT NOT NULL,
    part        TEXT NOT NULL,
    subpart     TEXT,
    kind        TEXT NOT NULL,
    heading     TEXT NOT NULL,
    path_json   TEXT NOT NULL,
    text        TEXT NOT NULL,
    cita_json   TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS snapshot_sections (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    section_id  TEXT NOT NULL,
    text_sha256 TEXT NOT NULL REFERENCES section_texts(text_sha256),
    PRIMARY KEY (snapshot_id, section_id)
);
CREATE TABLE IF NOT EXISTS amendment_dates (
    title          INTEGER NOT NULL,
    part           TEXT NOT NULL,
    section_id     TEXT NOT NULL,
    amendment_date TEXT NOT NULL,
    issue_date     TEXT,
    removed        INTEGER NOT NULL DEFAULT 0,
    substantive    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (part, section_id, amendment_date)
);
CREATE TABLE IF NOT EXISTS section_versions (
    version_id        TEXT PRIMARY KEY,
    section_id        TEXT NOT NULL,
    part              TEXT NOT NULL,
    subpart           TEXT,
    heading           TEXT NOT NULL,
    path_json         TEXT NOT NULL,
    text              TEXT NOT NULL,
    text_sha256       TEXT NOT NULL,
    valid_from        TEXT NOT NULL,
    valid_to          TEXT,
    from_source       TEXT NOT NULL,
    to_source         TEXT,
    fr_citations_json TEXT NOT NULL DEFAULT '[]',
    built_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_versions_validity ON section_versions(valid_from, valid_to);
CREATE INDEX IF NOT EXISTS ix_versions_section ON section_versions(section_id, valid_from);
CREATE TABLE IF NOT EXISTS fr_documents (
    document_number  TEXT PRIMARY KEY,
    citation         TEXT,
    title            TEXT,
    type             TEXT,
    action           TEXT,
    publication_date TEXT,
    effective_on     TEXT,
    html_url         TEXT,
    cfr_parts_json   TEXT NOT NULL DEFAULT '[]',
    abstract         TEXT,
    fetched_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS version_amendments (
    version_id      TEXT NOT NULL,
    document_number TEXT NOT NULL,
    match_method    TEXT NOT NULL,
    PRIMARY KEY (version_id, document_number)
);
CREATE TABLE IF NOT EXISTS watches (
    watch_id   TEXT PRIMARY KEY,
    section_id TEXT NOT NULL,
    label      TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id          TEXT PRIMARY KEY,
    watch_id          TEXT NOT NULL,
    section_id        TEXT NOT NULL,
    old_version_id    TEXT,
    new_version_id    TEXT NOT NULL,
    change_date       TEXT NOT NULL,
    summary           TEXT NOT NULL,
    fr_citations_json TEXT NOT NULL DEFAULT '[]',
    created_at        TEXT NOT NULL,
    seen_at           TEXT
);
CREATE TABLE IF NOT EXISTS watch_delivery_targets (
    watch_id  TEXT NOT NULL,
    channel   TEXT NOT NULL,
    destination TEXT NOT NULL,
    active    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (watch_id, channel, destination)
);
CREATE TABLE IF NOT EXISTS alert_deliveries (
    delivery_id    TEXT PRIMARY KEY,
    alert_id       TEXT NOT NULL,
    channel        TEXT NOT NULL,
    destination    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    attempts       INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    delivered_at   TEXT,
    error          TEXT,
    created_at     TEXT NOT NULL,
    UNIQUE (alert_id, channel, destination)
);
CREATE TABLE IF NOT EXISTS users (
    username   TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role       TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ingest_runs (
    run_id      TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL,
    detail      TEXT
)
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()


def snapshot_id_for(title: int, part: str, snapshot_date: date) -> str:
    return f"{title}/{part}/{snapshot_date.isoformat()}"


@dataclass
class StoredVersion:
    """A section version as stored, with the provenance fields the export drops."""
    sv: SectionVersion
    subpart: str | None
    text_sha256: str
    from_source: str        # "amendment_date" | "snapshot" | "coverage_start"
    to_source: str | None   # "amendment_date" | "snapshot" | None (still in force)


class Store:
    def __init__(self, db: Database):
        self.db = db

    def init_schema(self) -> None:
        self.db.executescript(SCHEMA)

    # ------------------------------------------------------------------ meta
    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                        (key, value))

    def get_meta(self, key: str) -> str | None:
        return self.db.scalar("SELECT value FROM meta WHERE key = ?", (key,))

    # ------------------------------------------------------------- snapshots
    def save_snapshot(self, *, title: int, part: str, snapshot_date: date, source_url: str,
                      up_to_date_as_of: date | None, xml_sha256: str, xml_bytes: int, raw_path: str | None,
                      sections: list[dict[str, Any]]) -> str:
        """Store one parsed snapshot. `sections` = parser.ParsedSection.as_row() dicts. Idempotent."""
        sid = snapshot_id_for(title, part, snapshot_date)
        with self.db.transaction():
            self.db.execute("DELETE FROM snapshot_sections WHERE snapshot_id = ?", (sid,))
            self.db.execute(
                "INSERT INTO snapshots(snapshot_id, title, part, snapshot_date, fetched_at, source_url, up_to_date_as_of,"
                " xml_sha256, xml_bytes, raw_path, n_sections, licence, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'active')"
                " ON CONFLICT (snapshot_id) DO UPDATE SET fetched_at = excluded.fetched_at, source_url = excluded.source_url,"
                " up_to_date_as_of = excluded.up_to_date_as_of, xml_sha256 = excluded.xml_sha256,"
                " xml_bytes = excluded.xml_bytes, raw_path = excluded.raw_path, n_sections = excluded.n_sections,"
                " licence = excluded.licence, status = 'active', retired_at = NULL, retired_reason = NULL",
                (sid, title, part, snapshot_date.isoformat(), now_iso(), source_url, iso(up_to_date_as_of),
                 xml_sha256, xml_bytes, raw_path, len(sections), LICENCE))
            self.db.executemany(
                "INSERT INTO section_texts(text_sha256, section_id, part, subpart, kind, heading, path_json, text, cita_json)"
                " VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT (text_sha256) DO NOTHING",
                [(s["text_sha256"], s["section_id"], part, s.get("subpart"), s["kind"], s["heading"],
                  json.dumps(s["path"]), s["text"], json.dumps(s.get("cita", []))) for s in sections])
            self.db.executemany(
                "INSERT INTO snapshot_sections(snapshot_id, section_id, text_sha256) VALUES (?,?,?)",
                [(sid, s["section_id"], s["text_sha256"]) for s in sections])
        return sid

    def list_snapshots(self, part: str | None = None, active_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM snapshots WHERE 1 = 1"
        params: list[Any] = []
        if part:
            sql += " AND part = ?"
            params.append(part)
        if active_only:
            sql += " AND status = 'active'"
        return self.db.query(sql + " ORDER BY part, snapshot_date", params)

    def set_snapshot_status(self, snapshot_id: str, status: str, reason: str | None = None) -> int:
        return self.db.execute(
            "UPDATE snapshots SET status = ?, retired_at = ?, retired_reason = ? WHERE snapshot_id = ?",
            (status, now_iso() if status == "retired" else None, reason if status == "retired" else None, snapshot_id))

    def snapshot_section_rows(self, part: str) -> list[dict[str, Any]]:
        """Every (active snapshot, section, text) for a part, oldest snapshot first."""
        return self.db.query(
            "SELECT s.snapshot_date, ss.section_id, ss.text_sha256 FROM snapshot_sections ss"
            " JOIN snapshots s ON s.snapshot_id = ss.snapshot_id"
            " WHERE s.part = ? AND s.status = 'active' ORDER BY s.snapshot_date, ss.section_id", (part,))

    def section_text(self, text_sha256: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM section_texts WHERE text_sha256 = ?", (text_sha256,))
        if row is None:
            raise KeyError(text_sha256)
        return row

    def coverage(self, part: str | None = None) -> tuple[date | None, date | None]:
        sql = "SELECT MIN(snapshot_date) AS lo, MAX(snapshot_date) AS hi FROM snapshots WHERE status = 'active'"
        row = self.db.one(sql + (" AND part = ?" if part else ""), (part,) if part else ())
        return (to_date(row["lo"]), to_date(row["hi"])) if row else (None, None)

    # ------------------------------------------------------- amendment dates
    def save_amendment_dates(self, title: int, part: str, rows: list[dict[str, Any]]) -> int:
        self.db.executemany(
            "INSERT INTO amendment_dates(title, part, section_id, amendment_date, issue_date, removed, substantive)"
            " VALUES (?,?,?,?,?,?,?) ON CONFLICT (part, section_id, amendment_date) DO UPDATE SET"
            " issue_date = excluded.issue_date, removed = excluded.removed, substantive = excluded.substantive",
            [(title, part, r["section_id"], r["amendment_date"], r.get("issue_date"), int(bool(r.get("removed"))),
              int(bool(r.get("substantive", True)))) for r in rows])
        return len(rows)

    def amendment_dates(self, part: str) -> dict[str, list[tuple[date, bool]]]:
        """{section_id: [(amendment_date, removed), ...]} sorted by date."""
        out: dict[str, list[tuple[date, bool]]] = {}
        for r in self.db.query("SELECT section_id, amendment_date, removed FROM amendment_dates WHERE part = ?"
                               " ORDER BY amendment_date", (part,)):
            out.setdefault(r["section_id"], []).append((to_date(r["amendment_date"]), bool(r["removed"])))
        return out

    def distinct_amendment_dates(self, part: str) -> list[date]:
        return [to_date(r["amendment_date"]) for r in self.db.query(
            "SELECT DISTINCT amendment_date FROM amendment_dates WHERE part = ? ORDER BY amendment_date", (part,))]

    # ------------------------------------------------------ section versions
    def replace_versions(self, part: str, versions: list[StoredVersion]) -> None:
        built = now_iso()
        with self.db.transaction():
            self.db.execute("DELETE FROM section_versions WHERE part = ?", (part,))
            self.db.executemany(
                "INSERT INTO section_versions(version_id, section_id, part, subpart, heading, path_json, text, text_sha256,"
                " valid_from, valid_to, from_source, to_source, fr_citations_json, built_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(v.sv.version_id, v.sv.section_id, v.sv.part, v.subpart, v.sv.heading, json.dumps(v.sv.path), v.sv.text,
                  v.text_sha256, iso(v.sv.valid_from), iso(v.sv.valid_to), v.from_source, v.to_source,
                  json.dumps(v.sv.fr_citations), built) for v in versions])

    @staticmethod
    def _row_to_sv(r: dict[str, Any]) -> SectionVersion:
        return SectionVersion(
            version_id=r["version_id"], section_id=r["section_id"], part=r["part"], heading=r["heading"],
            path=json.loads(r["path_json"]), text=r["text"], valid_from=to_date(r["valid_from"]),
            valid_to=to_date(r["valid_to"]), fr_citations=json.loads(r["fr_citations_json"]))

    def versions(self, part: str | None = None) -> list[SectionVersion]:
        sql = "SELECT * FROM section_versions" + (" WHERE part = ?" if part else "") + " ORDER BY section_id, valid_from"
        return [self._row_to_sv(r) for r in self.db.query(sql, (part,) if part else ())]

    def version_rows(self, part: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM section_versions" + (" WHERE part = ?" if part else "") + " ORDER BY section_id, valid_from"
        return self.db.query(sql, (part,) if part else ())

    def version(self, version_id: str) -> SectionVersion | None:
        r = self.db.one("SELECT * FROM section_versions WHERE version_id = ?", (version_id,))
        return self._row_to_sv(r) if r else None

    def version_at(self, section_id: str, on: date) -> SectionVersion | None:
        """The version of one section in force on a date — the point-in-time query."""
        r = self.db.one(f"SELECT * FROM section_versions WHERE section_id = ? AND {SQL_VALID_AT}",
                        (section_id, on.isoformat(), on.isoformat()))
        return self._row_to_sv(r) if r else None

    def versions_at(self, part: str, on: date) -> list[SectionVersion]:
        rows = self.db.query(f"SELECT * FROM section_versions WHERE part = ? AND {SQL_VALID_AT} ORDER BY section_id",
                             (part, on.isoformat(), on.isoformat()))
        return [self._row_to_sv(r) for r in rows]

    def section_history(self, section_id: str) -> list[SectionVersion]:
        return [self._row_to_sv(r) for r in self.db.query(
            "SELECT * FROM section_versions WHERE section_id = ? ORDER BY valid_from", (section_id,))]

    def section_ids(self, part: str) -> list[str]:
        return [r["section_id"] for r in self.db.query(
            "SELECT DISTINCT section_id FROM section_versions WHERE part = ? ORDER BY section_id", (part,))]

    def set_version_citations(self, version_id: str, citations: list[str]) -> None:
        self.db.execute("UPDATE section_versions SET fr_citations_json = ? WHERE version_id = ?",
                        (json.dumps(citations), version_id))

    # ------------------------------------------------------ Federal Register
    def save_fr_documents(self, docs: Iterable[dict[str, Any]]) -> int:
        rows = [(d["document_number"], d.get("citation"), d.get("title"), d.get("type"), d.get("action"),
                 d.get("publication_date"), d.get("effective_on"), d.get("html_url"),
                 json.dumps(sorted({str(r.get("part")) for r in (d.get("cfr_references") or []) if r.get("part")})),
                 d.get("abstract"), now_iso()) for d in docs]
        self.db.executemany(
            "INSERT INTO fr_documents(document_number, citation, title, type, action, publication_date, effective_on,"
            " html_url, cfr_parts_json, abstract, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT (document_number) DO UPDATE SET citation = excluded.citation, title = excluded.title,"
            " type = excluded.type, action = excluded.action, publication_date = excluded.publication_date,"
            " effective_on = excluded.effective_on, html_url = excluded.html_url, cfr_parts_json = excluded.cfr_parts_json,"
            " abstract = excluded.abstract, fetched_at = excluded.fetched_at", rows)
        return len(rows)

    def fr_documents_for_part(self, part: str) -> list[dict[str, Any]]:
        docs = self.db.query("SELECT * FROM fr_documents ORDER BY effective_on")
        return [d for d in docs if part in json.loads(d["cfr_parts_json"])]

    def link_amendment(self, version_id: str, document_number: str, method: str) -> None:
        self.db.execute("INSERT INTO version_amendments(version_id, document_number, match_method) VALUES (?,?,?)"
                        " ON CONFLICT (version_id, document_number) DO UPDATE SET match_method = excluded.match_method",
                        (version_id, document_number, method))

    def clear_links(self, part: str) -> None:
        self.db.execute("DELETE FROM version_amendments WHERE version_id IN"
                        " (SELECT version_id FROM section_versions WHERE part = ?)", (part,))

    def amendments_for_version(self, version_id: str) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT d.document_number, d.citation, d.title, d.effective_on, d.publication_date, d.html_url, va.match_method"
            " FROM version_amendments va JOIN fr_documents d ON d.document_number = va.document_number"
            " WHERE va.version_id = ? ORDER BY d.effective_on", (version_id,))

    # --------------------------------------------------------- ingest runs
    def start_run(self, run_id: str, kind: str, detail: str = "") -> None:
        self.db.execute("INSERT INTO ingest_runs(run_id, kind, started_at, status, detail) VALUES (?,?,?,?,?)",
                        (run_id, kind, now_iso(), "running", detail))

    def finish_run(self, run_id: str, status: str, detail: str = "") -> None:
        self.db.execute("UPDATE ingest_runs SET finished_at = ?, status = ?, detail = ? WHERE run_id = ?",
                        (now_iso(), status, detail, run_id))

    def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM ingest_runs ORDER BY started_at DESC LIMIT ?", (limit,))

    # --------------------------------------------------------------- stats
    def counts(self) -> dict[str, int]:
        out = {}
        for t in ("snapshots", "section_texts", "snapshot_sections", "section_versions", "amendment_dates",
                  "fr_documents", "version_amendments", "watches", "watch_delivery_targets",
                  "alerts", "alert_deliveries", "users"):
            out[t] = int(self.db.scalar(f"SELECT COUNT(*) AS n FROM {t}") or 0)
        return out
