"""
Data objects shared between the three lanes.

The three JSON shapes the team agreed to define in week 1:
  * SectionVersion  — Rami -> Brian   (defined in copilot_shared/contract.py)
  * Answer          — Brian -> Tony   (defined here)
  * SectionDiff     — Rami -> Tony    (defined in copilot_shared/contract.py)

Interval convention used EVERYWHERE in this package:
    a version is in force on date D  <=>  valid_from <= D < valid_to
valid_from is inclusive, valid_to is exclusive, valid_to = None means
"still in force at the end of our coverage".
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any


# The interval rule and the section-version record are defined ONCE, in the
# shared contract, and re-exported here so the rest of copilot_ai keeps
# importing them from .models. Rami's copilot_data imports the same objects.
from copilot_shared.contract import SectionVersion, is_in_force  # noqa: E402,F401


# ---------------------------------------------------------------------------
# Internal retrieval objects
# ---------------------------------------------------------------------------
@dataclass
class Chunk:
    chunk_id: str                   # "<version_id>#<n>"
    version_id: str
    section_id: str
    part: str
    heading: str
    path: list[str]
    text: str                       # chunk body, already prefixed with its heading
    valid_from: date
    valid_to: date | None
    chunk_index: int
    paragraph_label: str | None = None   # e.g. "(b)(1)" when the chunk starts at a labelled paragraph
    fr_citations: list[str] = field(default_factory=list)

    def in_force_on(self, on: date) -> bool:
        return is_in_force(self.valid_from, self.valid_to, on)

    def path_str(self) -> str:
        return " > ".join(self.path)


@dataclass
class RetrievedChunk:
    chunk: Chunk
    score: float                    # fused score (RRF) — comparable only within one query
    dense_score: float | None = None
    bm25_score: float | None = None
    hop: int = 1                    # 1 = matched the question; 2+ = pulled in via a cross-reference
    via: str | None = None          # chunk_id that referenced it (for hop >= 2)


@dataclass
class RetrievalResult:
    as_of: date
    chunks: list[RetrievedChunk]
    candidates_considered: int      # how many chunks were in force on as_of (size of the filtered pool)
    top_dense: float = 0.0
    top_bm25: float = 0.0
    elapsed_ms: float = 0.0


# ---------------------------------------------------------------------------
# Decomposition
# ---------------------------------------------------------------------------
@dataclass
class SubQuestion:
    id: str                         # "q1", "q2", ...
    text: str                       # the sub-question, without the date phrase
    as_of: date                     # the date this sub-question is resolved against
    period_end: date | None = None  # set when the user gave a period ("March 2024") rather than a day
    date_source: str = "selector"   # "question" | "selector" | "default"
    date_phrase: str | None = None  # the exact phrase found in the question, e.g. "March 2024"
    depends_on: list[str] = field(default_factory=list)


@dataclass
class DecomposedQuery:
    original: str
    sub_questions: list[SubQuestion]
    intent: str = "lookup"          # "lookup" | "compare"
    method: str = "rules"           # "rules" | "llm"
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Output to Tony
# ---------------------------------------------------------------------------
@dataclass
class Citation:
    label: str                      # "S1" — the label used in the prompt
    chunk_id: str
    version_id: str
    section_id: str
    heading: str
    path: str                       # "Title 12 > Chapter X > Part 1026 > ... > § 1026.18"
    valid_from: str
    valid_to: str | None
    quote: str | None = None        # verbatim span from the chunk (validated)


@dataclass
class SubAnswer:
    id: str
    question: str
    as_of: str                      # the date the user asked about (ISO)
    snapshot_date: str              # the snapshot date actually used (= as_of, clamped to coverage)
    date_source: str
    status: str                     # "answered" | "abstained"
    answer: str
    citations: list[Citation] = field(default_factory=list)
    abstain_reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    retrieved: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Answer:
    query_id: str
    question: str
    selector_date: str
    intent: str
    sub_answers: list[SubAnswer]
    summary: str
    status: str                     # "answered" | "partial" | "abstained"
    disclaimer: str
    decomposition_method: str
    timings_ms: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DISCLAIMER = (
    "This tool reports what the regulation text said on the selected date and "
    "quotes it. It is not legal advice."
)
