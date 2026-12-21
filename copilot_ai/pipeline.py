"""
The end-to-end question-answering pipeline (the function Tony's API calls).

    answer = CopilotPipeline(...).ask("Was a $35 late fee allowed in March 2024?", selector_date)

Steps:
  1. decompose      question -> dated sub-questions (decompose.py)
  2. for each sub-question, at ITS OWN date:
       a. coverage    abstain if the date is before our earliest snapshot;
                      clamp to the latest snapshot if after it (and say so)
       b. retrieve    date-filtered hybrid retrieval + cross-reference hops
       c. confidence  abstain if nothing relevant was found
       d. generate    grounded answer + checker (generate.py)
       e. period      if the user gave a period ("March 2024") and a cited
                      section changed inside it, warn
  3. summarise       for multi-date questions, a validated summary that states
                      which date each fact belongs to (falls back to a plain
                      listing if the summary fails the number check)
  4. log             one analytics record per question (querylog.py)

Abstention reasons (shown to the user and counted in the admin analytics):
  BEFORE_COVERAGE, NO_VALID_TEXT, LOW_RETRIEVAL_CONFIDENCE,
  MODEL_INSUFFICIENT, GROUNDING_FAILED, LLM_ERROR
"""
from __future__ import annotations

import time
import uuid
from datetime import date

from .config import Settings
from .decompose import decompose
from .generate import generate_answer, numbers_in
from .index import TemporalIndex
from .llm import ChatModel
from .models import DISCLAIMER, Answer, DecomposedQuery, SubAnswer, SubQuestion
from .prompts import PROMPT_VERSION, SUMMARY_SYSTEM, SUMMARY_USER
from .querylog import QueryLogger, QueryRecord, now_iso
from .retriever import TemporalRetriever
from .temporal import clamp_to_coverage

ABSTAIN_MESSAGES = {
    "BEFORE_COVERAGE": "The date asked about is earlier than the oldest version of the rulebook loaded in this system.",
    "NO_VALID_TEXT": "No regulation text in our corpus was in force on that date.",
    "LOW_RETRIEVAL_CONFIDENCE": "No section in force on that date appears to address this question.",
    "MODEL_INSUFFICIENT": "The retrieved sections do not contain enough information to answer.",
    "GROUNDING_FAILED": "An answer could not be verified against the quoted regulation text, so none is shown.",
    "LLM_ERROR": "The language model could not be reached. Please try again.",
}


class CopilotPipeline:
    def __init__(self, index: TemporalIndex, llm: ChatModel, settings: Settings | None = None,
                 logger: QueryLogger | None = None, today: date | None = None):
        self.index = index
        self.llm = llm
        self.s = settings or Settings()
        self.retriever = TemporalRetriever(index, self.s)
        self.logger = logger
        self._today = today

    def today(self) -> date:
        return self._today or date.today()

    # ------------------------------------------------------------ one date
    def _answer_sub(self, sq: SubQuestion) -> SubAnswer:
        cov_start, cov_end = self.index.coverage()
        snapshot, flag = clamp_to_coverage(sq.as_of, cov_start, cov_end)
        warnings: list[str] = []
        base = dict(id=sq.id, question=sq.text, as_of=sq.as_of.isoformat(), date_source=sq.date_source)

        if flag == "before_coverage":
            return SubAnswer(**base, snapshot_date=sq.as_of.isoformat(), status="abstained",
                             answer=ABSTAIN_MESSAGES["BEFORE_COVERAGE"] + f" (earliest: {cov_start})",
                             abstain_reason="BEFORE_COVERAGE")
        if flag == "after_coverage":
            warnings.append(f"Our latest snapshot is {snapshot}; the answer uses the text in force on that date.")

        retrieval = self.retriever.retrieve(sq.text, snapshot)
        retrieved_meta = [
            {"chunk_id": r.chunk.chunk_id, "section_id": r.chunk.section_id, "score": round(r.score, 5),
             "dense": None if r.dense_score is None else round(r.dense_score, 4),
             "bm25": None if r.bm25_score is None else round(r.bm25_score, 3),
             "hop": r.hop, "via": r.via,
             "valid_from": r.chunk.valid_from.isoformat(),
             "valid_to": r.chunk.valid_to.isoformat() if r.chunk.valid_to else None}
            for r in retrieval.chunks
        ]
        if not retrieval.chunks:
            return SubAnswer(**base, snapshot_date=snapshot.isoformat(), status="abstained",
                             answer=ABSTAIN_MESSAGES["NO_VALID_TEXT"], abstain_reason="NO_VALID_TEXT",
                             warnings=warnings)
        if retrieval.top_dense < self.s.min_dense_score and retrieval.top_bm25 < self.s.min_bm25_score:
            return SubAnswer(**base, snapshot_date=snapshot.isoformat(), status="abstained",
                             answer=ABSTAIN_MESSAGES["LOW_RETRIEVAL_CONFIDENCE"],
                             abstain_reason="LOW_RETRIEVAL_CONFIDENCE", warnings=warnings, retrieved=retrieved_meta)

        out = generate_answer(sq.text, retrieval, self.llm, self.s.generation_retries)
        if out.status != "answered":
            msg = ABSTAIN_MESSAGES.get(out.abstain_reason or "", "No answer.")
            if out.abstain_reason == "MODEL_INSUFFICIENT" and out.answer:
                msg = f"{msg} {out.answer}"
            return SubAnswer(**base, snapshot_date=snapshot.isoformat(), status="abstained", answer=msg,
                             abstain_reason=out.abstain_reason, warnings=warnings + out.problems,
                             retrieved=retrieved_meta)

        if sq.period_end:
            for cit in out.citations:
                changes = self.index.version_boundaries(cit.section_id, sq.as_of, sq.period_end)
                if changes:
                    warnings.append(
                        f"§ {cit.section_id} changed on {', '.join(d.isoformat() for d in changes)}, inside the period "
                        f"'{sq.date_phrase}'. This answer uses the text in force on {sq.as_of}; ask about a specific "
                        f"day after the change to see the newer text."
                    )
        return SubAnswer(**base, snapshot_date=snapshot.isoformat(), status="answered", answer=out.answer,
                         citations=out.citations, warnings=warnings, retrieved=retrieved_meta)

    # ------------------------------------------------------------ summary
    def _summarise(self, dq: DecomposedQuery, subs: list[SubAnswer]) -> str:
        answered = [s for s in subs if s.status == "answered"]
        if len(subs) == 1:
            return subs[0].answer
        listing = "\n".join(f"- As of {s.snapshot_date}: {s.answer}" for s in subs)
        if len(answered) < 2:
            return listing
        try:
            raw = self.llm.complete_json(SUMMARY_SYSTEM, SUMMARY_USER.format(question=dq.original, sub_answers=listing))
            summary = raw.get("summary", "")
        except Exception:  # the summary is optional: any failure falls back to the plain listing
            return listing
        allowed = numbers_in(listing)
        if not isinstance(summary, str) or not summary.strip() or (numbers_in(summary) - allowed):
            return listing  # summary invented a number -> do not show it
        return summary.strip()

    # --------------------------------------------------------------- public
    def ask(self, question: str, selector_date: date | None = None) -> Answer:
        t0 = time.perf_counter()
        qid = uuid.uuid4().hex[:12]
        selector_date = selector_date or self.today()
        timings: dict[str, float] = {}
        error = None
        try:
            t = time.perf_counter()
            dq = decompose(question, selector_date, self.llm, self.s.use_llm_decomposition, self.today())
            timings["decompose"] = (time.perf_counter() - t) * 1000

            t = time.perf_counter()
            subs = [self._answer_sub(sq) for sq in dq.sub_questions]
            timings["answer_subquestions"] = (time.perf_counter() - t) * 1000

            t = time.perf_counter()
            summary = self._summarise(dq, subs)
            timings["summary"] = (time.perf_counter() - t) * 1000

            n_ok = sum(s.status == "answered" for s in subs)
            status = "answered" if n_ok == len(subs) else ("partial" if n_ok else "abstained")
            answer = Answer(qid, question, selector_date.isoformat(), dq.intent, subs, summary, status,
                            DISCLAIMER, dq.method, timings)
        except Exception as exc:  # never crash the API; log and return an honest failure
            error = f"{type(exc).__name__}: {exc}"
            dq = DecomposedQuery(question, [], "lookup", "none", [])
            answer = Answer(qid, question, selector_date.isoformat(), "lookup", [],
                            "Something went wrong while answering. The error has been logged.",
                            "error", DISCLAIMER, "none", timings)
        answer.timings_ms["total"] = (time.perf_counter() - t0) * 1000

        if self.logger:
            self.logger.log(QueryRecord(
                query_id=qid, timestamp=now_iso(), question=question, selector_date=selector_date.isoformat(),
                status=answer.status, n_sub_questions=len(answer.sub_answers),
                sub_dates=[s.snapshot_date for s in answer.sub_answers],
                abstain_reasons=[s.abstain_reason for s in answer.sub_answers if s.abstain_reason],
                decomposition_method=answer.decomposition_method, latency_ms=answer.timings_ms["total"],
                timings_ms=answer.timings_ms,
                cited_sections=sorted({c.section_id for s in answer.sub_answers for c in s.citations}),
                model=getattr(self.llm, "name", "?"), prompt_version=PROMPT_VERSION,
                notes=dq.notes, error=error,
            ))
        return answer
