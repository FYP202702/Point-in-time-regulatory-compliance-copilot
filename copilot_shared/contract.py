"""
The shared contract. Change this file only with all three team members agreeing:
every lane depends on these names and formats.

Conventions
-----------
* Dates are ISO strings "YYYY-MM-DD" on the wire and in the database, and
  datetime.date objects in Python.
* Interval rule (used by the database query, the retriever, the diff engine
  and the evaluation):
        a version is IN FORCE on date D  <=>  valid_from <= D < valid_to
  valid_from inclusive, valid_to exclusive, valid_to = None means "still in
  force at the end of our coverage".
* version_id = "<section_id>@<valid_from ISO>", e.g. "1026.18@2023-03-20".
* path = ["Title 12", "Chapter X", "Part 1026", "Subpart C", "§ 1026.18"].
* text = the section body, ONE PARAGRAPH PER LINE ("\\n" between paragraphs),
  each paragraph starting with its own label "(a) ...". Brian's chunker
  splits on these lines, Rami's parser produces them.
* coverage_start = earliest active snapshot date; coverage_end = latest
  active snapshot date.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

# ---------------------------------------------------------------------------
# Constants shared by both lanes
# ---------------------------------------------------------------------------
ECFR_TITLE = 12
ECFR_CHAPTER = "X"
DEFAULT_PARTS = ("1026",)                       # start with Reg Z, widen later
CHAPTER_X_NAMED_PARTS = ("1002", "1005", "1024", "1026")
LICENCE = "United States Government work (17 U.S.C. 105) - public domain"

EXPORT_JSONL = "data/section_versions.jsonl"    # Rami writes, Brian's build_index reads
EXPORT_META = "data/section_versions.meta.json"  # {"coverage_start", "coverage_end", ...}


# ---------------------------------------------------------------------------
# Dates and the interval rule
# ---------------------------------------------------------------------------
def to_date(d: str | date | None) -> date | None:
    if d is None or isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10])


def iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def is_in_force(valid_from: date, valid_to: date | None, on: date) -> bool:
    """The single definition of 'in force'."""
    return valid_from <= on and (valid_to is None or on < valid_to)


# SQL form of the same rule, for any table with valid_from / valid_to TEXT columns.
# Bind the date twice: (d, d).
SQL_VALID_AT = "valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)"


def version_id_for(section_id: str, valid_from: date) -> str:
    return f"{section_id}@{valid_from.isoformat()}"


# ---------------------------------------------------------------------------
# Section version: Rami -> Brian
# ---------------------------------------------------------------------------
@dataclass
class SectionVersion:
    version_id: str                 # "1026.18@2023-03-20"
    section_id: str                 # "1026.18"
    part: str                       # "1026"
    heading: str                    # "§ 1026.18 Content of disclosures."
    path: list[str]                 # ["Title 12", "Chapter X", "Part 1026", "Subpart C", "§ 1026.18"]
    text: str                       # one paragraph per line
    valid_from: date
    valid_to: date | None = None
    fr_citations: list[str] = field(default_factory=list)   # e.g. ["88 FR 12345"]

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SectionVersion":
        return cls(
            version_id=d["version_id"],
            section_id=d["section_id"],
            part=str(d["part"]),
            heading=d["heading"],
            path=list(d["path"]),
            text=d["text"],
            valid_from=to_date(d["valid_from"]),
            valid_to=to_date(d.get("valid_to")),
            fr_citations=list(d.get("fr_citations", [])),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["valid_from"] = iso(self.valid_from)
        d["valid_to"] = iso(self.valid_to)
        return d

    def in_force_on(self, on: date) -> bool:
        return is_in_force(self.valid_from, self.valid_to, on)


def check_intervals(versions: list[SectionVersion]) -> list[str]:
    """
    Problems that would break point-in-time correctness. Empty list = OK.
    Run by Rami before exporting and by Brian before indexing.
    """
    problems: list[str] = []
    by_section: dict[str, list[SectionVersion]] = {}
    seen_ids: set[str] = set()
    for v in versions:
        if v.version_id in seen_ids:
            problems.append(f"duplicate version_id {v.version_id}")
        seen_ids.add(v.version_id)
        if v.version_id != version_id_for(v.section_id, v.valid_from):
            problems.append(f"{v.version_id}: id does not match section_id@valid_from")
        if v.valid_to is not None and v.valid_to <= v.valid_from:
            problems.append(f"{v.version_id}: empty interval {v.valid_from}..{v.valid_to}")
        by_section.setdefault(v.section_id, []).append(v)
    for sec, vs in by_section.items():
        vs.sort(key=lambda v: v.valid_from)
        for a, b in zip(vs, vs[1:]):
            if a.valid_to is None or a.valid_to > b.valid_from:
                problems.append(f"{sec}: {a.version_id} (to {a.valid_to}) overlaps {b.version_id} (from {b.valid_from})")
    return problems


# ---------------------------------------------------------------------------
# Diff records: Rami -> Tony (and Brian's "what changed" explanations)
# ---------------------------------------------------------------------------
@dataclass
class SectionDiff:
    section_id: str
    date_from: str
    date_to: str
    status: str                     # "added" | "removed" | "modified" | "unchanged" | "absent"
    heading: str | None
    path: list[str]
    version_from: str | None        # version_id in force on date_from (None if absent)
    version_to: str | None          # version_id in force on date_to
    words_added: int = 0
    words_removed: int = 0
    ops: list[dict[str, str]] = field(default_factory=list)   # [{"op": "equal"|"insert"|"delete", "text": "..."}]
    unified: str = ""               # line-level unified diff, for plain-text display
    amendments: list[dict[str, Any]] = field(default_factory=list)  # Federal Register docs between the dates

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PartDiff:
    part: str
    date_from: str
    date_to: str
    counts: dict[str, int]          # {"added": n, "removed": n, "modified": n, "unchanged": n}
    sections: list[SectionDiff]

    def to_dict(self) -> dict[str, Any]:
        return {"part": self.part, "date_from": self.date_from, "date_to": self.date_to,
                "counts": self.counts, "sections": [s.to_dict() for s in self.sections]}
