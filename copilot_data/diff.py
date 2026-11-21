"""
Diff engine: what changed in a section (or a whole part) between two dates.

Because versions carry intervals, "the text on date D" is the version in force
on D (same rule as Brian's retriever, via the shared SQL_VALID_AT). A diff
between two dates is therefore a diff between two stored versions — nothing
is fetched or recomputed from snapshots.

Word-level ops (for the UI's coloured view) and a line-level unified diff (for
plain text) are both produced with Python's difflib. Federal Register rules
that took effect between the two dates are attached as the "why".
"""
from __future__ import annotations

import difflib
from datetime import date

from copilot_shared.contract import PartDiff, SectionDiff, SectionVersion

from .store import Store


def word_ops(a: str, b: str) -> tuple[list[dict[str, str]], int, int]:
    # paragraph breaks become their own "\n" token so they stay visible in the ops
    aw = " \n ".join(a.split("\n")).split(" ") if a else []
    bw = " \n ".join(b.split("\n")).split(" ") if b else []
    ops: list[dict[str, str]] = []
    added = removed = 0
    sm = difflib.SequenceMatcher(a=aw, b=bw, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            ops.append({"op": "equal", "text": " ".join(aw[i1:i2])})
        else:
            if i2 > i1:
                ops.append({"op": "delete", "text": " ".join(aw[i1:i2])})
                removed += sum(1 for w in aw[i1:i2] if w.strip())
            if j2 > j1:
                ops.append({"op": "insert", "text": " ".join(bw[j1:j2])})
                added += sum(1 for w in bw[j1:j2] if w.strip())
    return ops, added, removed


def _amendments_between(store: Store, section_id: str, d1: date, d2: date) -> list[dict]:
    lo, hi = min(d1, d2), max(d1, d2)
    out = []
    for v in store.section_history(section_id):
        if lo < v.valid_from <= hi:
            for a in store.amendments_for_version(v.version_id):
                out.append({**a, "version_id": v.version_id})
    return out


def diff_section(store: Store, section_id: str, d1: date, d2: date) -> SectionDiff:
    a: SectionVersion | None = store.version_at(section_id, d1)
    b: SectionVersion | None = store.version_at(section_id, d2)
    ref = b or a
    base = dict(section_id=section_id, date_from=d1.isoformat(), date_to=d2.isoformat(),
                heading=ref.heading if ref else None, path=ref.path if ref else [],
                version_from=a.version_id if a else None, version_to=b.version_id if b else None)
    if a is None and b is None:
        return SectionDiff(status="absent", **base)
    if a is None:
        ops, add, _ = word_ops("", b.text)
        return SectionDiff(status="added", words_added=add, ops=[o for o in ops if o["op"] == "insert"],
                           unified=b.text, amendments=_amendments_between(store, section_id, d1, d2), **base)
    if b is None:
        _, _, rem = word_ops(a.text, "")
        return SectionDiff(status="removed", words_removed=rem, ops=[{"op": "delete", "text": a.text}],
                           unified=a.text, amendments=_amendments_between(store, section_id, d1, d2), **base)
    if a.version_id == b.version_id or (a.text == b.text and a.heading == b.heading):
        return SectionDiff(status="unchanged", ops=[{"op": "equal", "text": b.text}], **base)
    ops, add, rem = word_ops(a.text, b.text)
    unified = "\n".join(difflib.unified_diff(a.text.split("\n"), b.text.split("\n"),
                                             fromfile=f"{section_id} @ {d1}", tofile=f"{section_id} @ {d2}", lineterm=""))
    return SectionDiff(status="modified", words_added=add, words_removed=rem, ops=ops, unified=unified,
                       amendments=_amendments_between(store, section_id, d1, d2), **base)


def diff_part(store: Store, part: str, d1: date, d2: date, include_unchanged: bool = False) -> PartDiff:
    ids = sorted({v.section_id for v in store.versions_at(part, d1)} | {v.section_id for v in store.versions_at(part, d2)})
    counts = {"added": 0, "removed": 0, "modified": 0, "unchanged": 0}
    sections = []
    for sid in ids:
        sd = diff_section(store, sid, d1, d2)
        counts[sd.status] = counts.get(sd.status, 0) + 1
        if include_unchanged or sd.status != "unchanged":
            sections.append(sd)
    return PartDiff(part, d1.isoformat(), d2.isoformat(), counts, sections)
