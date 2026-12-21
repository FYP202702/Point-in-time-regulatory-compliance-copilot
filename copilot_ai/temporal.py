"""
Finding dates inside a question and turning them into concrete calendar days.

Why rules and not the LLM: a date is the one thing that must never be
hallucinated. The LLM may *point at* a phrase ("March 2024"), but the
conversion of that phrase into a date is always done here, deterministically,
and is unit-tested.

Granularity policy (documented in SPEC.md):
  * "2024-03-15", "March 15, 2024", "15 March 2024", "03/15/2024" -> that day
  * "March 2024"   -> period 2024-03-01 .. 2024-03-31, evaluated at the START
  * "Q1 2024"      -> period 2024-01-01 .. 2024-03-31, evaluated at the START
  * "in 2024"      -> period 2024-01-01 .. 2024-12-31, evaluated at the START
  * "today", "now", "currently", "still", "as it stands" -> today
When a period is given, the pipeline additionally checks whether any cited
section changed INSIDE the period and warns the user if so, because then the
question has two correct answers depending on the day.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

MONTHS = {
    name.lower(): i
    for i, name in enumerate(calendar.month_name)
    if name
}
MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
MONTHS["sept"] = 9

_MONTH_RE = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.?"
_YEAR_RE = r"((?:19|20)\d{2})"


@dataclass(frozen=True)
class DateMention:
    phrase: str          # text exactly as it appears in the question
    start: date
    end: date            # == start for single days
    granularity: str     # "day" | "month" | "quarter" | "year" | "relative"
    span: tuple[int, int]

    @property
    def is_period(self) -> bool:
        return self.end != self.start


def _last_day(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


# Order matters: more specific patterns first, and spans already claimed by a
# more specific pattern are not re-matched by a less specific one.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("iso", re.compile(r"\b" + _YEAR_RE + r"-(\d{1,2})-(\d{1,2})\b")),
    ("us_numeric", re.compile(r"\b(\d{1,2})/(\d{1,2})/" + _YEAR_RE + r"\b")),
    ("month_day_year", re.compile(r"\b" + _MONTH_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+" + _YEAR_RE + r"\b", re.I)),
    ("day_month_year", re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH_RE + r",?\s+" + _YEAR_RE + r"\b", re.I)),
    ("month_year", re.compile(r"\b" + _MONTH_RE + r",?\s+(?:of\s+)?" + _YEAR_RE + r"\b", re.I)),
    ("quarter", re.compile(r"\bQ([1-4])\s*,?\s*" + _YEAR_RE + r"\b", re.I)),
    ("year", re.compile(r"\b(?:in|during|for|of|since|year)\s+" + _YEAR_RE + r"\b", re.I)),
    # A bare 4-digit year, but not "$2000", "2000%", "§ 2010.5" or part of a longer number.
    ("bare_year", re.compile(r"(?<![\d.,§$])(?<!§\s)" + _YEAR_RE + r"(?!\d)(?![.,]\d)(?!\s*%)")),
    ("relative", re.compile(r"\b(today|now|currently|current(?:ly)?|at present|as it stands|still|nowadays|these days)\b", re.I)),
]


def _build(kind: str, m: re.Match[str], today: date) -> DateMention | None:
    g = m.groups()
    try:
        if kind == "iso":
            d = date(int(g[0]), int(g[1]), int(g[2]))
            return DateMention(m.group(0), d, d, "day", m.span())
        if kind == "us_numeric":
            d = date(int(g[2]), int(g[0]), int(g[1]))
            return DateMention(m.group(0), d, d, "day", m.span())
        if kind == "month_day_year":
            d = date(int(g[2]), MONTHS[g[0].lower()], int(g[1]))
            return DateMention(m.group(0), d, d, "day", m.span())
        if kind == "day_month_year":
            d = date(int(g[2]), MONTHS[g[1].lower()], int(g[0]))
            return DateMention(m.group(0), d, d, "day", m.span())
        if kind == "month_year":
            y, mo = int(g[1]), MONTHS[g[0].lower()]
            return DateMention(m.group(0), date(y, mo, 1), _last_day(y, mo), "month", m.span())
        if kind == "quarter":
            q, y = int(g[0]), int(g[1])
            first = 3 * (q - 1) + 1
            return DateMention(m.group(0), date(y, first, 1), _last_day(y, first + 2), "quarter", m.span())
        if kind in ("year", "bare_year"):
            y = int(g[0])
            return DateMention(m.group(0), date(y, 1, 1), date(y, 12, 31), "year", m.span())
        if kind == "relative":
            return DateMention(m.group(0), today, today, "relative", m.span())
    except ValueError:
        # e.g. "February 30, 2024" — not a real date, ignore rather than crash
        return None
    return None


def find_dates(text: str, today: date | None = None) -> list[DateMention]:
    """Return every date mention in `text`, in reading order, without overlaps."""
    today = today or date.today()
    claimed: list[tuple[int, int]] = []
    found: list[DateMention] = []
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            s, e = m.span()
            if any(s < ce and cs < e for cs, ce in claimed):
                continue
            mention = _build(kind, m, today)
            if mention is None:
                continue
            claimed.append((s, e))
            found.append(mention)
    found.sort(key=lambda dm: dm.span[0])
    # Several relative words ("is it still compliant today") are ONE date.
    deduped: list[DateMention] = []
    for dm in found:
        if dm.granularity == "relative" and any(x.granularity == "relative" for x in deduped):
            continue
        deduped.append(dm)
    return deduped


def parse_single_phrase(phrase: str, today: date | None = None) -> DateMention | None:
    """Parse a phrase proposed by the LLM. Returns None if it is not a date we understand."""
    mentions = find_dates(phrase, today)
    return mentions[0] if mentions else None


def strip_date_phrases(text: str, mentions: list[DateMention]) -> str:
    """Remove date phrases (and the little words glued to them) to get the core question."""
    out = text
    for dm in sorted(mentions, key=lambda x: x.span[0], reverse=True):
        s, e = dm.span
        out = out[:s] + out[e:]
    out = re.sub(r"\b(in|on|as of|during|for|since|at)\s+(?=[,?.!]|\s*(and|or|but)\b|$)", "", out, flags=re.I)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([,?.!])", r"\1", out)
    return out.strip(" ,")


def clamp_to_coverage(d: date, coverage_start: date | None, coverage_end: date | None) -> tuple[date, str | None]:
    """
    Map a requested date onto the range our corpus actually covers.
      * before coverage_start -> cannot answer (caller abstains)          -> returns (d, "before_coverage")
      * after  coverage_end   -> answer with the latest text we have, and say so
    """
    if coverage_start and d < coverage_start:
        return d, "before_coverage"
    if coverage_end and d > coverage_end:
        return coverage_end, "after_coverage"
    return d, None
