"""
Snapshot manager: the operations behind the admin "Snapshot manager" screen
(brief section 6: fetch, store and retire dated snapshots).

    mgr = SnapshotManager(store, ecfr)
    mgr.refresh_amendment_dates("1026")                  # eCFR /versions -> amendment_dates
    dates = mgr.plan_dates("1026", start, end, 12)       # a bounded set of dates worth fetching
    for d in dates: mgr.fetch_snapshot("1026", d)        # download, parse, store (deduplicated)
    result = mgr.rebuild("1026")                         # versions + FR links + alerts
    mgr.retire_snapshot("12/1026/2024-03-01", "bad parse") # then rebuild runs automatically

Choosing dates: fetching on every amendment date gives exact intervals; the
brief's risk is disk use, so plan_dates keeps the set bounded and always
keeps the first and last dates. Thanks to content-addressed storage, extra
snapshots of unchanged sections cost almost nothing.
"""
from __future__ import annotations

import gzip
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .alerts import raise_alerts
from .amendments import link_part
from .config import DataSettings
from .delivery import queue_alert_deliveries, deliver_pending_alerts
from .ecfr_client import EcfrClient, normalise_version_records
from .federal_register import FederalRegisterClient
from .parser import parse_part_xml
from .store import Store, snapshot_id_for
from .versioning import VersionChanges, build_from_store, compare


@dataclass
class RebuildResult:
    part: str
    n_versions: int
    changes: VersionChanges
    warnings: list[str] = field(default_factory=list)
    link_stats: dict[str, int] = field(default_factory=dict)
    alerts_created: list[str] = field(default_factory=list)
    delivery: dict[str, int] = field(default_factory=dict)


class SnapshotManager:
    def __init__(self, store: Store, ecfr: EcfrClient | None = None, fr: FederalRegisterClient | None = None,
                 settings: DataSettings | None = None):
        self.store = store
        self.s = settings or DataSettings()
        self.ecfr = ecfr or EcfrClient(self.s)
        self.fr = fr or FederalRegisterClient(self.s)

    # ----------------------------------------------------------- planning
    def refresh_amendment_dates(self, part: str) -> int:
        rows = normalise_version_records(self.ecfr.versions(self.s.title, part), part)
        return self.store.save_amendment_dates(self.s.title, part, rows)

    def plan_dates(self, part: str, start: date, end: date, max_dates: int = 12) -> list[date]:
        """
        Dates worth fetching: `start`, every distinct amendment date in (start, end], and `end`.
        If that is more than max_dates, keep start and end and sample the rest evenly
        (versioning then reports which intervals are approximate).
        """
        amend = [d for d in self.store.distinct_amendment_dates(part) if start < d <= end]
        dates = sorted({start, *amend, end})
        if len(dates) <= max_dates:
            return dates
        inner = dates[1:-1]
        k = max_dates - 2
        step = len(inner) / k
        picked = [inner[int(i * step)] for i in range(k)]
        return sorted({dates[0], *picked, dates[-1]})

    # -------------------------------------------------------------- fetch
    def fetch_snapshot(self, part: str, on: date, up_to_date_as_of: date | None = None) -> dict[str, Any]:
        run = uuid.uuid4().hex[:12]
        self.store.start_run(run, "fetch_snapshot", f"part {part} @ {on}")
        try:
            xml, url = self.ecfr.full_xml(on, self.s.title, part)
            sha = hashlib.sha256(xml).hexdigest()
            raw_path = None
            if self.s.keep_raw:
                p = Path(self.s.raw_dir) / f"title-{self.s.title}" / f"part-{part}" / f"{on.isoformat()}.xml.gz"
                p.parent.mkdir(parents=True, exist_ok=True)
                with gzip.open(p, "wb") as f:
                    f.write(xml)
                raw_path = str(p)
            sections = parse_part_xml(xml, self.s.title, self.s.chapter, part)
            if not sections:
                raise ValueError(f"no sections parsed from {url}")
            sid = self.store.save_snapshot(
                title=self.s.title, part=part, snapshot_date=on, source_url=url, up_to_date_as_of=up_to_date_as_of,
                xml_sha256=sha, xml_bytes=len(xml), raw_path=raw_path, sections=[s.as_row() for s in sections])
            self.store.finish_run(run, "ok", f"{len(sections)} sections, {len(xml)} bytes")
            return {"snapshot_id": sid, "sections": len(sections), "bytes": len(xml), "url": url}
        except Exception as exc:
            self.store.finish_run(run, "error", f"{type(exc).__name__}: {exc}")
            raise

    def fetch_planned(self, part: str, start: date, end: date, max_dates: int = 12) -> list[dict[str, Any]]:
        self.refresh_amendment_dates(part)
        up_to = None
        try:
            up_to = self.ecfr.up_to_date_as_of(self.s.title)
        except Exception:
            pass
        end = min(end, up_to) if up_to else end
        return [self.fetch_snapshot(part, d, up_to) for d in self.plan_dates(part, start, end, max_dates)]

    def fetch_federal_register(self, part: str) -> int:
        return self.store.save_fr_documents(self.fr.rules_for_part(self.s.title, part))

    # ------------------------------------------------------------ rebuild
    def rebuild(self, part: str) -> RebuildResult:
        """Re-derive versions from active snapshots, then link amendments and raise alerts."""
        run = uuid.uuid4().hex[:12]
        self.store.start_run(run, "rebuild", f"part {part}")
        try:
            old = self.store.version_rows(part)
            build = build_from_store(self.store, part)
            changes = compare(old, build.versions)
            self.store.replace_versions(part, build.versions)
            links = link_part(self.store, part, self.s.link_window_days)
            alerts = raise_alerts(self.store, changes.added)
            queue_alert_deliveries(self.store, alerts, self.s)
            delivery = deliver_pending_alerts(self.store, self.s)
            cs, ce = self.store.coverage()
            if cs and ce:
                self.store.set_meta("coverage_start", cs.isoformat())
                self.store.set_meta("coverage_end", ce.isoformat())
            self.store.finish_run(run, "ok", f"{len(build.versions)} versions, +{len(changes.added)} "
                                             f"-{len(changes.removed)} ~{len(changes.changed)}, {len(build.warnings)} warnings")
            return RebuildResult(part, len(build.versions), changes, build.warnings, links, alerts, delivery)
        except Exception as exc:
            self.store.finish_run(run, "error", f"{type(exc).__name__}: {exc}")
            raise

    # ------------------------------------------------------------- retire
    def retire_snapshot(self, snapshot_id: str, reason: str) -> RebuildResult:
        snap = self.store.db.one("SELECT part FROM snapshots WHERE snapshot_id = ?", (snapshot_id,))
        if snap is None:
            raise KeyError(f"unknown snapshot {snapshot_id}")
        self.store.set_snapshot_status(snapshot_id, "retired", reason)
        return self.rebuild(snap["part"])

    def restore_snapshot(self, snapshot_id: str) -> RebuildResult:
        snap = self.store.db.one("SELECT part FROM snapshots WHERE snapshot_id = ?", (snapshot_id,))
        if snap is None:
            raise KeyError(f"unknown snapshot {snapshot_id}")
        self.store.set_snapshot_status(snapshot_id, "active")
        return self.rebuild(snap["part"])

    # ------------------------------------------------------------ storage
    def storage_report(self) -> dict[str, Any]:
        c = self.store.counts()
        raw = sum(p.stat().st_size for p in Path(self.s.raw_dir).rglob("*.xml.gz")) if Path(self.s.raw_dir).exists() else 0
        xml_total = int(self.store.db.scalar("SELECT COALESCE(SUM(xml_bytes), 0) AS n FROM snapshots") or 0)
        text_total = int(self.store.db.scalar("SELECT COALESCE(SUM(LENGTH(text)), 0) AS n FROM section_texts") or 0)
        return {
            **c,
            "xml_bytes_fetched_total": xml_total,
            "raw_gzip_bytes_on_disk": raw,
            "distinct_text_bytes": text_total,
            "dedup_ratio": round(c["snapshot_sections"] / c["section_texts"], 2) if c["section_texts"] else None,
        }


def snapshot_id(title: int, part: str, on: date) -> str:
    return snapshot_id_for(title, part, on)
