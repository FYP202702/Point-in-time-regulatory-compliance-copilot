"""
Shared test fixtures.

Everything here is offline: a hashing embedder, an in-memory SQLite index built
from the SYNTHETIC Part 9001 fixture, and a scripted 'LLM' that answers by
copying a sentence from the first excerpt it is given (so it can only be right
if retrieval handed it the right text).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.embeddings import HashingEmbedder  # noqa: E402
from copilot_ai.index import TemporalIndex  # noqa: E402
from copilot_ai.llm import ScriptedChat  # noqa: E402
from copilot_ai.models import SectionVersion  # noqa: E402
from copilot_ai.prompts import ANSWER_SYSTEM  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_sections.json"


@pytest.fixture(scope="session")
def fixture_data() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture()
def settings() -> Settings:
    s = Settings()
    s.embedder = "hashing"
    s.top_k = 3
    s.use_llm_decomposition = False
    s.min_dense_score = 0.05
    s.min_bm25_score = 0.1
    return s


@pytest.fixture()
def index(fixture_data, settings) -> TemporalIndex:
    idx = TemporalIndex(":memory:", HashingEmbedder())
    idx.add_versions([SectionVersion.from_dict(v) for v in fixture_data["versions"]])
    idx.set_coverage(date.fromisoformat(fixture_data["coverage_start"]), date.fromisoformat(fixture_data["coverage_end"]))
    return idx


def extractive_responder(system: str, user: str) -> dict:
    """Answer = first sentence of excerpt S1 that contains a number, quoted verbatim."""
    assert system == ANSWER_SYSTEM, "this fake only answers generation prompts"
    m = re.search(r"\[S1\][^\n]*\n[^\n]*\n[^\n]*\n(.*?)(?=\n\n\[S2\]|\n\nQuestion:)", user, re.S)
    body = m.group(1) if m else ""
    sentences = re.split(r"(?<=\.)\s+", body.replace("\n", " "))
    pick = next((s for s in sentences if re.search(r"\d", s)), sentences[0] if sentences else "")
    return {"answer": f"{pick} [S1]", "citations": ["S1"], "quotes": [{"source": "S1", "text": pick}], "insufficient": False}


@pytest.fixture()
def extractive_llm() -> ScriptedChat:
    return ScriptedChat(extractive_responder, name="extractive-fake")
