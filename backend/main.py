"""Compliance Copilot API (Tony's lane).
Run from the repo root with: python -m uvicorn backend.main:app --reload
"""
from __future__ import annotations

import os
from datetime import date
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from copilot_data.config import DataSettings
from copilot_data.db import connect
from copilot_data.diff import diff_section
from copilot_data.store import Store
from copilot_shared.envfile import load_dotenv

from .engine import build_engine

load_dotenv()   # same .env the CLI reads; real environment variables still win

DISCLAIMER = ("This tool retrieves and explains regulation text as it stood on a date. "
              "It is not legal advice.")

app = FastAPI(title="Compliance Copilot API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("COPILOT_CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


# ---------------------------------------------------------------- wiring
@lru_cache
def settings() -> DataSettings:
    return DataSettings()


@lru_cache
def store() -> Store:
    s = Store(connect(settings().db_url))
    s.init_schema()
    return s


@lru_cache
def engine():
    return build_engine(store(), settings().parts)


def _coverage() -> tuple[date, date]:
    lo, hi = store().coverage()
    if lo is None:
        raise HTTPException(503, "No active snapshots yet. Ingest data first (rami.ps1 fetch-planned / rebuild).")
    return lo, hi


def _check_date(d: date) -> None:
    lo, _ = _coverage()
    if d < lo:
        raise HTTPException(422, f"as-of date {d} is before our coverage starts ({lo}).")
    if d > date.today():
        raise HTTPException(422, f"as-of date {d} is in the future.")


# ---------------------------------------------------------------- models
class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    as_of: date | None = None          # default: end of coverage


class Citation(BaseModel):
    version_id: str
    section_id: str
    heading: str
    path: list[str]
    valid_from: date
    valid_to: date | None


class SubAnswer(BaseModel):
    question: str
    status: str                         # "answered" | "abstained"
    answer: str
    snapshot_date: date
    section_path: str | None
    citations: list[Citation]


class AskResponse(BaseModel):
    engine: str
    disclaimer: str
    sub_answers: list[SubAnswer]


# ---------------------------------------------------------------- endpoints
@app.get("/api/v1/health")
def health():
    return {"status": "ok", "db": store().db.ping(), "engine": engine().name}


@app.get("/api/v1/coverage")
def coverage():
    lo, hi = _coverage()
    return {"start": lo, "end": hi, "parts": list(settings().parts)}


@app.post("/api/v1/ask", response_model=AskResponse)
def ask(req: AskRequest):
    lo, hi = _coverage()
    on = req.as_of or hi
    _check_date(on)
    subs: list[SubAnswer] = []
    for raw in engine().ask(req.question, on):
        sub_on = raw["as_of"]
        _check_date(sub_on)
        cites, status, answer = [], raw["status"], raw["answer"]
        for vid in raw["version_ids"]:
            v = store().version(vid)
            # defence in depth: a version not in force on the date must never reach the user
            if v is None or not v.in_force_on(sub_on):
                status, answer = "abstained", "Withheld: a cited provision was not in force on this date."
                cites = []
                break
            cites.append(Citation(version_id=v.version_id, section_id=v.section_id, heading=v.heading,
                                  path=v.path, valid_from=v.valid_from, valid_to=v.valid_to))
        subs.append(SubAnswer(
            question=raw["question"], status=status, answer=answer, snapshot_date=sub_on,
            section_path=" > ".join(cites[0].path) if cites else None, citations=cites))
    return AskResponse(engine=engine().name, disclaimer=DISCLAIMER, sub_answers=subs)


@app.get("/api/v1/sections")
def list_sections(part: str, as_of: date | None = None):
    _, hi = _coverage()
    on = as_of or hi
    _check_date(on)
    return [{"section_id": v.section_id, "heading": v.heading, "path": v.path, "version_id": v.version_id}
            for v in store().versions_at(part, on)]


@app.get("/api/v1/sections/{section_id}")
def get_section(section_id: str, as_of: date | None = None):
    _, hi = _coverage()
    on = as_of or hi
    _check_date(on)
    v = store().version_at(section_id, on)
    if v is None:
        raise HTTPException(404, f"{section_id} was not in force on {on}.")
    return {**v.to_dict(), "amendments": store().amendments_for_version(v.version_id)}


@app.get("/api/v1/sections/{section_id}/history")
def section_history(section_id: str):
    hist = store().section_history(section_id)
    if not hist:
        raise HTTPException(404, f"Unknown section {section_id}.")
    return [{**v.to_dict(), "amendments": store().amendments_for_version(v.version_id)} for v in hist]


@app.get("/api/v1/diff")
def diff(section_id: str, date_a: date, date_b: date):
    _check_date(date_a)
    _check_date(date_b)
    return diff_section(store(), section_id, date_a, date_b).to_dict()
