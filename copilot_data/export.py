"""
Export section versions in the shared-contract format Brian's lane reads.

    data/section_versions.jsonl       one SectionVersion.to_dict() per line
    data/section_versions.meta.json   {"coverage_start", "coverage_end", "exported_at",
                                       "parts", "n_versions", "licence"}

The export refuses to write if check_intervals() finds a problem: an
overlapping or empty interval would silently break point-in-time retrieval,
so it must stop here, at the source.
"""
from __future__ import annotations

import json
from pathlib import Path

from copilot_shared.contract import EXPORT_JSONL, EXPORT_META, LICENCE, check_intervals

from .store import Store, now_iso


class ExportError(RuntimeError):
    pass


def export_versions(store: Store, path: str = EXPORT_JSONL, meta_path: str = EXPORT_META,
                    parts: list[str] | None = None) -> dict:
    versions = []
    for part in parts or [None]:
        versions.extend(store.versions(part))
    problems = check_intervals(versions)
    if problems:
        raise ExportError("refusing to export invalid intervals:\n  " + "\n  ".join(problems[:20]))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for v in versions:
            f.write(json.dumps(v.to_dict(), ensure_ascii=False) + "\n")
    cs, ce = store.coverage()
    meta = {
        "coverage_start": cs.isoformat() if cs else None,
        "coverage_end": ce.isoformat() if ce else None,
        "exported_at": now_iso(),
        "parts": sorted({v.part for v in versions}),
        "n_versions": len(versions),
        "licence": LICENCE,
    }
    Path(meta_path).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta
