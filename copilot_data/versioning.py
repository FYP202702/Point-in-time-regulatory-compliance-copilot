"""
From dated snapshots to section versions with validity intervals.

THE hard part of this lane: getting valid_from / valid_to right, because Brian's
retriever trusts them completely.

Inputs
------
* the active snapshots of a part: for each snapshot date S, which text (hash)
  each section had
* optionally, the eCFR amendment dates of each section (from /versions)

Rule
----
Walk each section through the snapshots in date order. A new version starts
whenever its text differs from the previous snapshot (or it appears). Its
valid_from is:
  * the latest eCFR amendment date for that section in (previous snapshot, S]
      -> exact, from_source = "amendment_date"
  * otherwise the snapshot date S itself
      -> an upper bound, from_source = "snapshot" (the change happened at or
         before S; fetch more dates to tighten it)
  * for the very first snapshot: the latest amendment date <= S, else S
      (from_source = "coverage_start")
The previous version ends exactly where the next begins (valid_to = next
valid_from), so intervals never overlap and never leave a gap. A section that
disappears ends at its removal amendment date, or at the snapshot where it is
first missing.

If several amendment dates fall between two snapshots, we only saw the final
text, so an intermediate version is missing. That is reported as a warning
naming the dates to fetch, never silently papered over.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from copilot_shared.contract import SectionVersion, check_intervals, to_date, version_id_for

from .store import StoredVersion, Store

TextLookup = Callable[[str], dict]


@dataclass
class VersionBuild:
    versions: list[StoredVersion]
    warnings: list[str] = field(default_factory=list)


@dataclass
class VersionChanges:
    added: list[str]            # version_ids that did not exist before
    removed: list[str]          # version_ids that no longer exist
    changed: list[str]          # same id, but valid_to or text changed

    @property
    def any(self) -> bool:
        return bool(self.added or self.removed or self.changed)


def _latest(dates: list[tuple[date, bool]], lo: date | None, hi: date, removed: bool | None = None) -> tuple[date | None, int]:
    """Latest amendment date in (lo, hi] (lo=None: <= hi), and how many fell in that window."""
    hits = [d for d, rem in dates if (lo is None or d > lo) and d <= hi and (removed is None or rem == removed)]
    return (max(hits) if hits else None), len(hits)


def build_versions(part: str,
                   presence: dict[date, dict[str, str]],
                   amendments: dict[str, list[tuple[date, bool]]],
                   text_lookup: TextLookup) -> VersionBuild:
    """
    presence:   {snapshot_date: {section_id: text_sha256}} for ACTIVE snapshots
    amendments: {section_id: [(amendment_date, removed), ...]}
    text_lookup(text_sha256) -> section_texts row (heading, path_json, text, subpart)
    """
    snaps = sorted(presence)
    warnings: list[str] = []
    out: list[StoredVersion] = []
    if not snaps:
        return VersionBuild([], ["no active snapshots"])

    all_sections = sorted({sid for m in presence.values() for sid in m})
    for sid in all_sections:
        am = amendments.get(sid, [])
        open_v: dict | None = None      # {"from", "from_source", "sha"}
        closed: list[tuple[dict, date | None, str | None]] = []
        prev_s: date | None = None
        prev_sha: str | None = None
        for s in snaps:
            sha = presence[s].get(sid)
            if sha != prev_sha:
                # 1) close the open version, if any
                boundary: date | None = None
                b_source: str | None = None
                if sha is not None:
                    # a new text appears at s
                    if prev_s is None:
                        d, _ = _latest(am, None, s, removed=False)
                        boundary, b_source = (d, "amendment_date") if d else (s, "coverage_start")
                    else:
                        d, n = _latest(am, prev_s, s, removed=False)
                        if n > 1:
                            hits = sorted(x for x, rem in am if prev_s < x <= s and not rem)
                            warnings.append(f"{sid}: {n} amendments between snapshots {prev_s} and {s} "
                                            f"({', '.join(h.isoformat() for h in hits)}); intermediate text not "
                                            f"fetched - add snapshots at those dates")
                        boundary, b_source = (d, "amendment_date") if d else (s, "snapshot")
                else:
                    # the section disappeared at s
                    d, _ = _latest(am, prev_s, s, removed=True)
                    if d is None:
                        d, _ = _latest(am, prev_s, s)
                    boundary, b_source = (d, "amendment_date") if d else (s, "snapshot")

                if open_v is not None and boundary is not None and boundary <= open_v["from"]:
                    warnings.append(f"{sid}: amendment date {boundary} is not after {open_v['from']}; "
                                    f"using snapshot date {s} instead")
                    boundary, b_source = s, "snapshot"
                if open_v is not None:
                    closed.append((open_v, boundary, b_source))
                    open_v = None
                if sha is not None:
                    open_v = {"from": boundary, "from_source": b_source, "sha": sha}
            prev_s, prev_sha = s, sha
        if open_v is not None:
            closed.append((open_v, None, None))

        for v, until, to_source in closed:
            row = text_lookup(v["sha"])
            valid_from = v["from"]
            out.append(StoredVersion(
                sv=SectionVersion(
                    version_id=version_id_for(sid, valid_from), section_id=sid, part=part,
                    heading=row["heading"], path=json.loads(row["path_json"]), text=row["text"],
                    valid_from=valid_from, valid_to=until, fr_citations=[]),
                subpart=row.get("subpart"), text_sha256=v["sha"],
                from_source=v["from_source"], to_source=to_source))

    problems = check_intervals([v.sv for v in out])
    if problems:  # should be impossible by construction; fail loudly rather than export bad intervals
        raise ValueError("version build produced invalid intervals: " + "; ".join(problems[:10]))
    return VersionBuild(out, warnings)


def build_from_store(store: Store, part: str) -> VersionBuild:
    presence: dict[date, dict[str, str]] = {}
    for r in store.snapshot_section_rows(part):
        presence.setdefault(to_date(r["snapshot_date"]), {})[r["section_id"]] = r["text_sha256"]
    return build_versions(part, presence, store.amendment_dates(part), store.section_text)


def compare(old_rows: list[dict], new: list[StoredVersion]) -> VersionChanges:
    old = {r["version_id"]: (r["valid_to"], r["text_sha256"]) for r in old_rows}
    new_map = {v.sv.version_id: (v.sv.valid_to.isoformat() if v.sv.valid_to else None, v.text_sha256) for v in new}
    return VersionChanges(
        added=sorted(set(new_map) - set(old)),
        removed=sorted(set(old) - set(new_map)),
        changed=sorted(k for k in set(old) & set(new_map) if old[k] != new_map[k]),
    )
