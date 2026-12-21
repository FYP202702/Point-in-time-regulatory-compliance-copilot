"""
Query decomposition: one user question -> dated sub-questions.

Two decomposers, used in this order:

  1. LLM decomposer — good at splitting questions whose parts ask about
     DIFFERENT things ("What was the fee cap in 2022 and the loan threshold in
     2025?"). The LLM only proposes sub-question text and points at the date
     phrase in the question; it never produces a date itself.

  2. Rule decomposer — deterministic: one sub-question per date phrase found
     by temporal.find_dates. Always available, used as the fallback and as the
     validator of the LLM's output.

"LLM proposes, code disposes": the LLM output is rejected (and the rule
decomposer used) if it
   * cites a date phrase that does not appear in the question (hallucination),
   * misses a date the rules found in the question,
   * returns something that is not the expected JSON shape.
Every rejection is recorded in DecomposedQuery.notes so it shows up in the
evaluation and the admin analytics.
"""
from __future__ import annotations

import re
from datetime import date

from .llm import ChatModel, LLMError
from .models import DecomposedQuery, SubQuestion
from .prompts import DECOMPOSE_SYSTEM, DECOMPOSE_USER
from .temporal import DateMention, find_dates, parse_single_phrase, strip_date_phrases

_COMPARE_RE = re.compile(
    r"\b(still|change[ds]?|changing|differ(?:ent|ence)?|anymore|compared?|between|versus|vs\.?|before and after|amended|since)\b",
    re.I,
)
MAX_SUBQUESTIONS = 4


def _sub_from_mention(i: int, text: str, dm: DateMention) -> SubQuestion:
    return SubQuestion(
        id=f"q{i}",
        text=text,
        as_of=dm.start,
        period_end=dm.end if dm.is_period else None,
        date_source="question",
        date_phrase=dm.phrase,
    )


def decompose_rules(question: str, selector_date: date, today: date | None = None) -> DecomposedQuery:
    mentions = find_dates(question, today)
    intent = "compare" if (len(mentions) > 1 or _COMPARE_RE.search(question)) else "lookup"
    core = strip_date_phrases(question, mentions) or question

    if not mentions:
        sq = SubQuestion("q1", question, selector_date, date_source="selector")
        return DecomposedQuery(question, [sq], intent, "rules")

    subs: list[SubQuestion] = []
    seen_dates: set[date] = set()
    for dm in mentions:
        if dm.start in seen_dates:
            continue
        seen_dates.add(dm.start)
        subs.append(_sub_from_mention(len(subs) + 1, core, dm))
        if len(subs) == MAX_SUBQUESTIONS:
            break
    notes = []
    if len(subs) == 1 and subs[0].as_of != selector_date:
        notes.append(f"Date in the question ('{subs[0].date_phrase}') overrides the selector date {selector_date}.")
    # "Is X still allowed?" with a single past date => also ask about the selector date / today
    if len(subs) == 1 and intent == "compare" and subs[0].date_source == "question" and subs[0].as_of != selector_date:
        subs.append(SubQuestion("q2", core, selector_date, date_source="selector"))
        notes.append("Comparison wording with one date: added the selector date as the second point in time.")
    return DecomposedQuery(question, subs, intent, "rules", notes)


def decompose_llm(question: str, selector_date: date, llm: ChatModel, today: date | None = None) -> DecomposedQuery:
    rules = decompose_rules(question, selector_date, today)
    try:
        raw = llm.complete_json(DECOMPOSE_SYSTEM, DECOMPOSE_USER.format(question=question))
    except LLMError as exc:
        rules.notes.append(f"LLM decomposition failed ({exc}); used rules.")
        return rules

    problems: list[str] = []
    items = raw.get("sub_questions")
    if not isinstance(items, list) or not items:
        problems.append("no sub_questions list")
        items = []

    subs: list[SubQuestion] = []
    q_lower = question.lower()
    for i, item in enumerate(items[:MAX_SUBQUESTIONS], start=1):
        if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
            problems.append(f"item {i} malformed")
            continue
        phrase = item.get("date_phrase")
        if phrase in (None, "", "null"):
            subs.append(SubQuestion(f"q{i}", item["text"].strip(), selector_date, date_source="selector"))
            continue
        if not isinstance(phrase, str) or phrase.lower() not in q_lower:
            problems.append(f"date phrase {phrase!r} is not in the question (hallucinated)")
            continue
        dm = parse_single_phrase(phrase, today)
        if dm is None:
            problems.append(f"date phrase {phrase!r} could not be parsed")
            continue
        sq = _sub_from_mention(i, item["text"].strip(), dm)
        deps = item.get("depends_on") or []
        sq.depends_on = [d for d in deps if isinstance(d, str)]
        subs.append(sq)

    # The LLM must not drop a date that is plainly in the question.
    rule_dates = {s.as_of for s in rules.sub_questions if s.date_source == "question"}
    llm_dates = {s.as_of for s in subs if s.date_source == "question"}
    missing = rule_dates - llm_dates
    if missing:
        problems.append(f"LLM dropped date(s) {sorted(d.isoformat() for d in missing)}")

    ids = {s.id for s in subs}
    for s in subs:
        s.depends_on = [d for d in s.depends_on if d in ids and d != s.id]

    if problems or not subs:
        rules.notes.append("LLM decomposition rejected: " + "; ".join(problems or ["empty"]) + ". Used rules.")
        return rules

    intent = raw.get("intent") if raw.get("intent") in ("lookup", "compare") else rules.intent
    if len({s.as_of for s in subs}) > 1:
        intent = "compare"
    return DecomposedQuery(question, subs, intent, "llm", rules.notes)


def decompose(question: str, selector_date: date, llm: ChatModel | None = None,
              use_llm: bool = True, today: date | None = None) -> DecomposedQuery:
    if use_llm and llm is not None:
        return decompose_llm(question, selector_date, llm, today)
    return decompose_rules(question, selector_date, today)
