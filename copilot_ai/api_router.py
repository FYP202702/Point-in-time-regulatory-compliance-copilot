"""
Integration point for Tony's FastAPI backend (optional — Tony owns the API).

Tony mounts it with:
    from copilot_ai.api_router import build_router
    app.include_router(build_router(pipeline), prefix="/api")

Auth/roles are Tony's: wrap these routes with his dependencies.
Requires `fastapi` (not needed by the rest of this package).
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .pipeline import CopilotPipeline


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    as_of: date | None = None   # the "as of" date selector; None = today


class RetrieveRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    as_of: date
    k: int = Field(default=6, ge=1, le=20)


def build_router(pipeline: CopilotPipeline) -> APIRouter:
    router = APIRouter(tags=["copilot"])

    @router.post("/ask")
    def ask(req: AskRequest) -> dict:
        return pipeline.ask(req.question, req.as_of).to_dict()

    @router.post("/retrieve")
    def retrieve(req: RetrieveRequest) -> dict:
        """Admin/debug: show exactly what the retriever returns for a date (no LLM)."""
        res = pipeline.retriever.retrieve(req.query, req.as_of, k=req.k)
        return {
            "as_of": res.as_of.isoformat(),
            "candidates_considered": res.candidates_considered,
            "elapsed_ms": round(res.elapsed_ms, 1),
            "results": [
                {"chunk_id": r.chunk.chunk_id, "section_id": r.chunk.section_id, "path": r.chunk.path_str(),
                 "valid_from": r.chunk.valid_from.isoformat(),
                 "valid_to": r.chunk.valid_to.isoformat() if r.chunk.valid_to else None,
                 "score": r.score, "hop": r.hop, "text": r.chunk.text[:500]}
                for r in res.chunks
            ],
        }

    @router.get("/index/stats")
    def stats() -> dict:
        return pipeline.index.stats()

    @router.get("/health")
    def health() -> dict:
        s = pipeline.index.stats()
        if s["chunks"] == 0:
            raise HTTPException(503, "index is empty")
        return {"ok": True, **s}

    return router
