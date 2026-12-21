"""
One record per question, for the admin analytics the brief requires:
query volume, latency, failure rate, and the questions the system could not answer.

The default sink appends JSON lines to a file. Tony can replace it with a
function that inserts into the application database; the record shape stays
the same, so the admin dashboard does not depend on where it is stored.
"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable


@dataclass
class QueryRecord:
    query_id: str
    timestamp: str
    question: str
    selector_date: str
    status: str                         # answered | partial | abstained | error
    n_sub_questions: int
    sub_dates: list[str]
    abstain_reasons: list[str]
    decomposition_method: str
    latency_ms: float
    timings_ms: dict[str, float]
    cited_sections: list[str]
    model: str
    prompt_version: str
    notes: list[str] = field(default_factory=list)
    error: str | None = None


class QueryLogger:
    def __init__(self, path: str | None = None, sink: Callable[[QueryRecord], None] | None = None):
        self._lock = threading.Lock()
        self._path = Path(path) if path else None
        self._sink = sink
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, rec: QueryRecord) -> None:
        if self._sink:
            self._sink(rec)
        if self._path:
            with self._lock, self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(rec)) + "\n")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def summarise(path: str) -> dict:
    """Quick analytics over a JSONL log (Tony's dashboard can call this or do the same in SQL)."""
    recs = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not recs:
        return {"queries": 0}
    lat = sorted(r["latency_ms"] for r in recs)
    pct = lambda p: lat[min(len(lat) - 1, int(p * len(lat)))]  # noqa: E731
    failed = [r for r in recs if r["status"] in ("abstained", "error")]
    return {
        "queries": len(recs),
        "latency_p50_ms": round(pct(0.50), 1),
        "latency_p95_ms": round(pct(0.95), 1),
        "failure_rate": round(len(failed) / len(recs), 3),
        "unanswered": [{"question": r["question"], "reasons": r["abstain_reasons"], "when": r["timestamp"]} for r in failed][-50:],
    }
