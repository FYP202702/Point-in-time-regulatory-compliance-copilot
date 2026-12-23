"""
Bridge between the API and the answer engine.

The API only talks to an engine with three members:

    engine.name                 "pipeline" (Brian's CopilotPipeline) or "stub"
    engine.coverage()           (first_date, last_date) the engine can answer for
    engine.parts()              the CFR parts it covers
    engine.ask(question, on)    one normalised payload (see below)

Normalised payload (a plain dict, the same for both engines):

    {query_id, status, summary, disclaimer,
     sub_answers: [{question, as_of, snapshot_date, status, answer, abstain_reason, warnings,
                    citations: [{label, version_id, section_id, heading, path[list], valid_from,
                                 valid_to, quote}]}]}

* BrianEngine - wraps copilot_ai.pipeline.CopilotPipeline (needs the index file and a model key).
* StubEngine  - date-filtered keyword match over Rami's database. Used for tests and as a
                fallback when the index or the key is missing, so the app still starts.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

from copilot_data.store import Store

log = logging.getLogger("copilot.engine")

DEFAULT_DISCLAIMER = ("This tool retrieves and explains regulation text as it stood on a date. "
                      "It is not legal advice.")

_WORD = re.compile(r"[a-z0-9$%.]+")
_STOP = {"the", "a", "an", "of", "to", "is", "are", "was", "were", "in", "on", "for", "and", "or",
         "what", "which", "this", "that", "it", "be", "by", "as", "at", "with", "does", "do", "how"}


def _tokens(text: str) -> set[str]:
    return {w.strip(".") for w in _WORD.findall(text.lower())} - _STOP - {""}


def _day(value) -> date | None:
    if value in (None, ""):
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value))


# ------------------------------------------------------------------ stub engine
class StubEngine:
    name = "stub"

    def __init__(self, store: Store, parts: tuple[str, ...]):
        self.store, self.parts_ = store, tuple(parts)

    def coverage(self):
        return self.store.coverage()

    def parts(self) -> list[str]:
        return list(self.parts_)

    def ask(self, question: str, on: date) -> dict:
        q = _tokens(question)
        best, best_score = None, 0
        for part in self.parts_:
            # the date filter happens FIRST: only versions in force on `on` are ever scored
            for v in self.store.versions_at(part, on):
                for line in v.text.split("\n"):
                    score = len(q & _tokens(line + " " + v.heading))
                    if score > best_score:
                        best, best_score = (v, line), score
        if best is None:
            text, status, cites, reason = "No provision in force on this date matches the question.", "abstained", [], "NO_VALID_TEXT"
        else:
            v, line = best
            text, status, reason = line, "answered", None
            cites = [dict(label="S1", version_id=v.version_id, section_id=v.section_id, heading=v.heading,
                          path=list(v.path), valid_from=v.valid_from, valid_to=v.valid_to, quote=line)]
        sub = dict(question=question, as_of=on, snapshot_date=on, status=status, answer=text,
                   abstain_reason=reason, warnings=[], citations=cites)
        return dict(query_id=None, status=status, summary=text, disclaimer=DEFAULT_DISCLAIMER, sub_answers=[sub])


# ---------------------------------------------------------------- pipeline engine
class BrianEngine:
    name = "pipeline"

    def __init__(self, pipeline):
        self.pipeline = pipeline

    def coverage(self):
        return self.pipeline.index.coverage()

    def parts(self) -> list[str]:
        rows = self.pipeline.index.db.execute("SELECT DISTINCT part FROM chunks ORDER BY part").fetchall()
        return [r[0] for r in rows]

    def ask(self, question: str, on: date) -> dict:
        ans = self.pipeline.ask(question, on)          # copilot_ai.models.Answer
        subs = []
        for s in ans.sub_answers:
            cites = [dict(label=c.label, version_id=c.version_id, section_id=c.section_id, heading=c.heading,
                          path=[p.strip() for p in c.path.split(">")], valid_from=_day(c.valid_from),
                          valid_to=_day(c.valid_to), quote=c.quote)
                     for c in s.citations]
            subs.append(dict(question=s.question, as_of=_day(s.as_of), snapshot_date=_day(s.snapshot_date),
                             status=s.status, answer=s.answer, abstain_reason=s.abstain_reason,
                             warnings=list(s.warnings), citations=cites))
        return dict(query_id=ans.query_id, status=ans.status, summary=ans.summary,
                    disclaimer=ans.disclaimer, sub_answers=subs)


def build_pipeline():
    """Same construction as scripts/ask.py. Settings come from .env / environment variables."""
    from copilot_ai.config import Settings
    from copilot_ai.embeddings import make_embedder
    from copilot_ai.index import TemporalIndex
    from copilot_ai.llm import make_chat_model
    from copilot_ai.pipeline import CopilotPipeline
    from copilot_ai.querylog import QueryLogger

    s = Settings()
    if not Path(s.index_path).is_file():                 # TemporalIndex would silently create an empty file
        raise FileNotFoundError(f"index file not found: {s.index_path} (set COPILOT_INDEX_PATH)")
    if not s.llm_api_key and s.llm_provider != "ollama":
        raise RuntimeError("LLM_API_KEY is not set")
    index = TemporalIndex(s.index_path, make_embedder(s))
    if index.stats()["chunks"] == 0:
        raise RuntimeError(f"index {s.index_path} is empty")
    return CopilotPipeline(index, make_chat_model(s), s, QueryLogger(s.query_log_path))


def build_engine(store: Store, parts: tuple[str, ...]):
    try:
        return BrianEngine(build_pipeline())
    except Exception as exc:  # noqa: BLE001 - any setup problem must not stop the API from starting
        log.warning("Using the stub engine instead of copilot_ai: %s: %s", type(exc).__name__, exc)
        return StubEngine(store, parts)