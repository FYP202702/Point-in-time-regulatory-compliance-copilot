"""
Grounded answer generation and the checker that guards it.

The model only ever sees chunks that were in force on the date (they come from
the temporal retriever). After it answers, a deterministic checker verifies:

  1. CITATIONS EXIST     every [S#] label it cites was in the context it was given
  2. QUOTES ARE VERBATIM every quote is an exact substring of the cited chunk
                         (after whitespace normalisation) -> "citations bound to
                         retrieved spans" (week 4 milestone)
  3. NUMBERS ARE TRACED  every number in the answer appears in a cited chunk
                         (or in the dates we gave it) -> directly addresses the
                         brief's automatic deduction for "numeric or factual
                         values that cannot be traced to a retrieved source"
  4. NOT EMPTY           an answer, or an explicit "insufficient"

If the check fails, the model gets ONE retry with the list of problems. If it
fails again, the system ABSTAINS rather than show an unverified answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .llm import ChatModel, LLMError
from .models import Citation, RetrievalResult, RetrievedChunk
from .prompts import ANSWER_RETRY_SUFFIX, ANSWER_SYSTEM, ANSWER_USER

# $1,250.00 | 1,250 | 12.5 | 30 | 3rd — captured as the digit string, commas removed
_NUMBER_RE = re.compile(r"(?<![A-Za-z])\$?\d[\d,]*(?:\.\d+)?")


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _norm_quote(s: str) -> str:
    # Models often swap curly/straight quotes and section signs spacing.
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return _norm_ws(s).lower()


def numbers_in(text: str) -> set[str]:
    out = set()
    for m in _NUMBER_RE.findall(text):
        n = m.lstrip("$").replace(",", "").rstrip(".")
        if n:
            out.add(n)
            if "." in n:
                out.update(n.split("."))  # "1026.18" also licenses "1026" and "18"
            if n.endswith(".00"):
                out.add(n[:-3])
    return out


def build_context(chunks: list[RetrievedChunk], as_of: date) -> tuple[str, dict[str, RetrievedChunk]]:
    labels: dict[str, RetrievedChunk] = {}
    blocks = []
    for i, rc in enumerate(chunks, start=1):
        label = f"S{i}"
        labels[label] = rc
        c = rc.chunk
        until = c.valid_to.isoformat() if c.valid_to else "still in force at end of coverage"
        hop = f" | reached via cross-reference from {rc.via}" if rc.hop > 1 else ""
        blocks.append(
            f"[{label}] {c.path_str()}\n"
            f"In force from {c.valid_from.isoformat()} until {until}{hop}\n"
            f"{c.text}"
        )
    return "\n\n".join(blocks), labels


@dataclass
class GenerationOutcome:
    status: str                         # "answered" | "abstained"
    answer: str
    citations: list[Citation] = field(default_factory=list)
    abstain_reason: str | None = None
    problems: list[str] = field(default_factory=list)
    attempts: int = 0


def validate(raw: dict, labels: dict[str, RetrievedChunk], as_of: date) -> list[str]:
    problems: list[str] = []
    answer = raw.get("answer")
    if not isinstance(answer, str):
        return ["'answer' missing or not a string"]
    if raw.get("insufficient") is True:
        return []  # an honest "I can't" is always acceptable

    cited = raw.get("citations") or []
    inline = re.findall(r"\[(S\d+)\]", answer)
    cited = list(dict.fromkeys([c for c in cited if isinstance(c, str)] + inline))
    if not cited:
        problems.append("no citations")
    unknown = [c for c in cited if c not in labels]
    if unknown:
        problems.append(f"cited labels that were not provided: {unknown}")

    known_cited = [labels[c] for c in cited if c in labels]

    quotes = raw.get("quotes") or []
    if not quotes:
        problems.append("no verbatim quote")
    for q in quotes:
        if not isinstance(q, dict) or not isinstance(q.get("text"), str):
            problems.append("malformed quote")
            continue
        src = labels.get(q.get("source", ""))
        if src is None:
            problems.append(f"quote source {q.get('source')!r} was not provided")
        elif _norm_quote(q["text"]) not in _norm_quote(src.chunk.text):
            problems.append(f"quote is not verbatim from {q.get('source')}: {q['text'][:60]!r}")

    allowed = set()
    for rc in known_cited:
        allowed |= numbers_in(rc.chunk.text) | numbers_in(rc.chunk.path_str())
        allowed |= numbers_in(rc.chunk.valid_from.isoformat())
        if rc.chunk.valid_to:
            allowed |= numbers_in(rc.chunk.valid_to.isoformat())
    allowed |= numbers_in(as_of.isoformat())
    allowed |= {re.sub(r"\D", "", lbl) for lbl in labels}  # the "1" in "[S1]"
    stray = sorted(n for n in numbers_in(answer) if n not in allowed)
    if stray:
        problems.append(f"numbers not found in any cited excerpt: {stray}")
    return problems


def _citations(raw: dict, labels: dict[str, RetrievedChunk]) -> list[Citation]:
    cited = list(dict.fromkeys((raw.get("citations") or []) + re.findall(r"\[(S\d+)\]", raw.get("answer", ""))))
    quotes_by_src: dict[str, str] = {}
    for q in raw.get("quotes") or []:
        if isinstance(q, dict) and q.get("source") in labels:
            quotes_by_src.setdefault(q["source"], q.get("text"))
    out = []
    for label in cited:
        rc = labels.get(label)
        if rc is None:
            continue
        c = rc.chunk
        out.append(Citation(
            label=label, chunk_id=c.chunk_id, version_id=c.version_id, section_id=c.section_id,
            heading=c.heading, path=c.path_str(), valid_from=c.valid_from.isoformat(),
            valid_to=c.valid_to.isoformat() if c.valid_to else None, quote=quotes_by_src.get(label),
        ))
    return out


def generate_answer(question: str, retrieval: RetrievalResult, llm: ChatModel, retries: int = 1) -> GenerationOutcome:
    if not retrieval.chunks:
        return GenerationOutcome("abstained", "", abstain_reason="NO_VALID_TEXT")

    context, labels = build_context(retrieval.chunks, retrieval.as_of)
    user = ANSWER_USER.format(as_of=retrieval.as_of.isoformat(), context=context, question=question)
    problems: list[str] = []
    attempts = 0
    for attempt in range(retries + 1):
        attempts += 1
        prompt = user if attempt == 0 else user + ANSWER_RETRY_SUFFIX.format(problems="\n".join(f"- {p}" for p in problems))
        try:
            raw = llm.complete_json(ANSWER_SYSTEM, prompt)
        except LLMError as exc:
            return GenerationOutcome("abstained", "", abstain_reason="LLM_ERROR", problems=[str(exc)], attempts=attempts)
        problems = validate(raw, labels, retrieval.as_of)
        if not problems:
            if raw.get("insufficient") is True:
                return GenerationOutcome("abstained", raw.get("answer", ""), abstain_reason="MODEL_INSUFFICIENT", attempts=attempts)
            return GenerationOutcome("answered", raw["answer"].strip(), _citations(raw, labels), attempts=attempts)
    return GenerationOutcome("abstained", "", abstain_reason="GROUNDING_FAILED", problems=problems, attempts=attempts)
