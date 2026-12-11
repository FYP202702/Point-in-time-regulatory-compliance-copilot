"""
Bridge between the API and the answer engine.

The API only talks to an object with `ask(question, on) -> list[dict]`.
Each dict has: question, as_of (date), status ("answered" | "abstained"),
answer (str), version_ids (list[str]).

* StubEngine  - works today with Rami's data alone (date-filtered keyword match).
                It lets you build and demo the whole UI before Brian's package lands.
* BrianEngine - wraps Brian's CopilotPipeline. Fill in build_pipeline() together with Brian.
"""
from __future__ import annotations

import re
from datetime import date

from copilot_data.store import Store

_WORD = re.compile(r"[a-z0-9$%.]+")
_STOP = {"the", "a", "an", "of", "to", "is", "are", "was", "were", "in", "on", "for", "and", "or",
         "what", "which", "this", "that", "it", "be", "by", "as", "at", "with", "does", "do", "how"}


def _tokens(text: str) -> set[str]:
    return {w.strip(".") for w in _WORD.findall(text.lower())} - _STOP - {""}


class StubEngine:
    name = "stub"

    def __init__(self, store: Store, parts: tuple[str, ...]):
        self.store, self.parts = store, parts

    def ask(self, question: str, on: date) -> list[dict]:
        q = _tokens(question)
        best, best_score = None, 0
        for part in self.parts:
            # the date filter happens FIRST: only versions in force on `on` are ever scored
            for v in self.store.versions_at(part, on):
                for line in v.text.split("\n"):
                    score = len(q & _tokens(line + " " + v.heading))
                    if score > best_score:
                        best, best_score = (v, line), score
        if best is None:
            return [dict(question=question, as_of=on, status="abstained",
                         answer="No provision in force on this date matches the question.", version_ids=[])]
        v, line = best
        return [dict(question=question, as_of=on, status="answered", answer=line, version_ids=[v.version_id])]


class BrianEngine:
    name = "pipeline"

    def __init__(self, pipeline):
        self.pipeline = pipeline

    def ask(self, question: str, on: date) -> list[dict]:
        result = self.pipeline.ask(question, on)
        out = []
        for s in result.sub_answers:   # fields seen in tests/test_integration_rami_brian.py
            out.append(dict(
                question=getattr(s, "question", question),
                as_of=getattr(s, "as_of", on),
                status=s.status,
                answer=s.answer,
                version_ids=[c.version_id for c in s.citations],
            ))
        return out


def build_pipeline(store: Store):
    """TODO(Brian): agree the real constructor. From the shared test it is roughly:
         index = TemporalIndex(path, embedder); sync(store, index)
         return CopilotPipeline(index, llm, settings, today=date.today())
    """
    raise NotImplementedError


def build_engine(store: Store, parts: tuple[str, ...]):
    try:
        import copilot_ai  # noqa: F401
        return BrianEngine(build_pipeline(store))
    except (ImportError, NotImplementedError):
        return StubEngine(store, parts)
