"""
Evaluation harness (Brian builds it, Rami supplies verified ground truth,
Tony runs it in CI).

Golden set: eval/golden_set.jsonl, one JSON object per line:
{
  "id": "q017",
  "question": "What is the maximum ... ?",
  "as_of": "2024-03-01",
  "type": "single" | "date_sensitive" | "multi_hop" | "adversarial" | "unanswerable",
  "group": "triple-1026.x",            # rows sharing a group = same question at different dates
  "expected_sections": ["1026.18"],    # section(s) that must be retrieved
  "expected_answer_contains": ["..."],  # short strings that must appear in the answer
  "expected_abstain": false,
  "steps": [                            # multi-hop only: one entry per expected sub-question
     {"as_of": "2023-01-01", "expected_sections": ["1026.18"]},
     {"as_of": "2026-09-01", "expected_sections": ["1026.18"]}
  ],
  "verified_by": "Rami", "verified_against": "eCFR snapshot 2024-03-01", "notes": "..."
}

Metrics
  Retrieval (per sub-question, at its date):
    hit@1, recall@k (section level), MRR
  Temporal leakage rate:
    retrieved chunks NOT in force on the asked date / all retrieved chunks
    (reported for our retriever AND for the naive merged-index baseline)
  Multi-hop:
    date accuracy   — decomposer produced exactly the expected dates
    step recall     — each step retrieved its expected section at its date
    final answer    — answer contains every expected string
  Generation (only with --with-llm):
    answer accuracy, citation validity, abstention accuracy, latency p50/p95

Usage
  python eval/harness.py --golden eval/golden_set.jsonl --label baseline --mode dense --no-xrefs
  python eval/harness.py --golden eval/golden_set.jsonl --label improved --mode hybrid
  python eval/harness.py ... --with-llm          # also runs generation (costs API calls)
  python eval/harness.py --compare eval/results/baseline.json eval/results/improved.json
Results are written to eval/results/<label>.json and a Markdown table is
printed for EVALUATION.md.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.decompose import decompose  # noqa: E402
from copilot_ai.embeddings import make_embedder  # noqa: E402
from copilot_ai.index import TemporalIndex  # noqa: E402
from copilot_ai.retriever import NaiveMergedRetriever, TemporalRetriever  # noqa: E402
from copilot_ai.temporal import clamp_to_coverage  # noqa: E402


def load_golden(path: str) -> list[dict]:
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [r["id"] for r in rows]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise SystemExit(f"duplicate ids in golden set: {sorted(dupes)}")
    return rows


def retrieval_scores(retrieved_sections: list[str], expected: list[str]) -> dict:
    if not expected:
        return {"hit1": None, "recall": None, "rr": None}
    hit1 = 1.0 if retrieved_sections[:1] and retrieved_sections[0] in expected else 0.0
    recall = len(set(retrieved_sections) & set(expected)) / len(set(expected))
    rr = 0.0
    for rank, s in enumerate(retrieved_sections, start=1):
        if s in expected:
            rr = 1.0 / rank
            break
    return {"hit1": hit1, "recall": recall, "rr": rr}


def mean(xs: list[float | None]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.fmean(xs), 4) if xs else None


def run(args: argparse.Namespace) -> dict:
    s = Settings()
    s.retrieval_mode = args.mode
    s.follow_cross_references = not args.no_xrefs
    s.top_k = args.k
    s.use_llm_decomposition = args.with_llm
    index = TemporalIndex(s.index_path, make_embedder(s))
    ours = TemporalRetriever(index, s)
    naive = NaiveMergedRetriever(index, s)
    golden = load_golden(args.golden)
    if getattr(args, "limit", 0):
        golden = golden[: args.limit]

    llm = pipeline = None
    if args.with_llm:
        from copilot_ai.llm import make_chat_model
        from copilot_ai.pipeline import CopilotPipeline
        llm = make_chat_model(s)
        pipeline = CopilotPipeline(index, llm, s)

    cov_start, cov_end = index.coverage()

    def snapshot_of(d: date) -> date:
        # Same rule as the pipeline: dates after our latest snapshot use the latest snapshot.
        return clamp_to_coverage(d, cov_start, cov_end)[0]

    per_q: list[dict] = []
    leak_ours = [0, 0]   # [leaked, total]
    leak_naive = [0, 0]
    llm_error_streak = 0
    t_start = time.perf_counter()
    for n_done, row in enumerate(golden, start=1):
        as_of = date.fromisoformat(row["as_of"])
        dq = decompose(row["question"], as_of, llm, use_llm=bool(llm))
        rec: dict = {"id": row["id"], "type": row.get("type"), "as_of": row["as_of"],
                     "decomposition": [snapshot_of(sq.as_of).isoformat() for sq in dq.sub_questions]}

        # ---- retrieval per sub-question, at its own date
        step_results = []
        all_sections: list[str] = []
        for sq in dq.sub_questions:
            snap = snapshot_of(sq.as_of)
            r = ours.retrieve(sq.text, snap)
            secs = list(dict.fromkeys(rc.chunk.section_id for rc in r.chunks))
            all_sections += secs
            leak_ours[0] += sum(not rc.chunk.in_force_on(snap) for rc in r.chunks)
            leak_ours[1] += len(r.chunks)
            n = naive.retrieve(sq.text, snap)
            leak_naive[0] += sum(not rc.chunk.in_force_on(snap) for rc in n.chunks)
            leak_naive[1] += len(n.chunks)
            step_results.append({"as_of": snap.isoformat(), "sections": secs, "ms": round(r.elapsed_ms, 1)})
        rec["steps"] = step_results
        rec.update(retrieval_scores(list(dict.fromkeys(all_sections)), row.get("expected_sections", [])))

        # ---- multi-hop: dates and per-step retrieval
        if row.get("steps"):
            exp_dates = [st["as_of"] for st in row["steps"]]
            rec["date_accuracy"] = 1.0 if sorted(rec["decomposition"]) == sorted(exp_dates) else 0.0
            hits = []
            for st in row["steps"]:
                got = next((x for x in step_results if x["as_of"] == st["as_of"]), None)
                hits.append(1.0 if got and set(st["expected_sections"]) & set(got["sections"]) else 0.0)
            rec["step_recall"] = mean(hits)

        # ---- generation
        if pipeline:
            t = time.perf_counter()
            ans = pipeline.ask(row["question"], as_of)
            rec["latency_ms"] = round((time.perf_counter() - t) * 1000, 1)
            text = " ".join(sa.answer for sa in ans.sub_answers) + " " + ans.summary
            abstained = ans.status == "abstained"
            rec["abstained"] = abstained
            rec["abstain_correct"] = 1.0 if abstained == bool(row.get("expected_abstain")) else 0.0
            if not row.get("expected_abstain"):
                needles = row.get("expected_answer_contains", [])
                rec["answer_correct"] = 1.0 if needles and all(n.lower() in text.lower() for n in needles) else 0.0
            cits = [c for sa in ans.sub_answers for c in sa.citations]
            rec["citations_valid"] = 1.0 if all(
                c.valid_from <= sa.snapshot_date and (c.valid_to is None or sa.snapshot_date < c.valid_to)
                for sa in ans.sub_answers for c in sa.citations) else 0.0
            rec["n_citations"] = len(cits)
            rec["answer"] = text.strip()[:400]
            reasons = [sa.abstain_reason for sa in ans.sub_answers if sa.abstain_reason]
            rec["abstain_reasons"] = reasons
            llm_error_streak = llm_error_streak + 1 if "LLM_ERROR" in reasons else 0
        per_q.append(rec)
        if pipeline:
            state = "abstained " + ",".join(rec.get("abstain_reasons", [])) if rec.get("abstained") else "answered"
            ok = rec.get("answer_correct")
            mark = "" if ok is None else ("  correct" if ok else "  WRONG")
            print(f"[{n_done}/{len(golden)}] {row['id']:<22} {state}{mark}   "
                  f"({rec['latency_ms'] / 1000:.1f}s, {time.perf_counter() - t_start:.0f}s total)", flush=True)
            if llm_error_streak >= 3:
                raise SystemExit(
                    "\nSTOPPED: the language model failed 3 questions in a row (LLM_ERROR). Gemini is probably "
                    "rate-limiting or busy. Nothing was written. Wait a few minutes (or until the daily limit resets) "
                    "and run again, perhaps with --pause 10.")
            if args.pause:
                time.sleep(args.pause)

    def by_type(key: str) -> dict:
        types = sorted({r["type"] for r in per_q if r.get("type")})
        return {t: mean([r.get(key) for r in per_q if r.get("type") == t]) for t in types}

    lat = sorted(r["latency_ms"] for r in per_q if "latency_ms" in r)
    summary = {
        "label": args.label,
        "config": {"mode": args.mode, "xrefs": not args.no_xrefs, "k": args.k, "llm": getattr(llm, "name", None),
                   "embedder": index.embedder.name},
        "n_questions": len(per_q),
        "hit@1": mean([r["hit1"] for r in per_q]),
        f"recall@{args.k}": mean([r["recall"] for r in per_q]),
        "mrr": mean([r["rr"] for r in per_q]),
        "recall_by_type": by_type("recall"),
        "temporal_leakage_ours": round(leak_ours[0] / leak_ours[1], 4) if leak_ours[1] else None,
        "temporal_leakage_naive_baseline": round(leak_naive[0] / leak_naive[1], 4) if leak_naive[1] else None,
        "multi_hop_date_accuracy": mean([r.get("date_accuracy") for r in per_q]),
        "multi_hop_step_recall": mean([r.get("step_recall") for r in per_q]),
    }
    if pipeline:
        summary.update({
            "answer_accuracy": mean([r.get("answer_correct") for r in per_q]),
            "answer_accuracy_by_type": by_type("answer_correct"),
            "abstention_accuracy": mean([r.get("abstain_correct") for r in per_q]),
            "citation_validity": mean([r.get("citations_valid") for r in per_q]),
            "latency_p50_ms": lat[len(lat) // 2] if lat else None,
            "latency_p95_ms": lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else None,
        })
    return {"summary": summary, "per_question": per_q}


def markdown_compare(a: dict, b: dict) -> str:
    keys = [k for k in a["summary"] if isinstance(a["summary"][k], (int, float)) and k != "n_questions"]
    lines = [f"| Metric | {a['summary']['label']} | {b['summary']['label']} | Δ |", "|---|---|---|---|"]
    for k in keys:
        va, vb = a["summary"].get(k), b["summary"].get(k)
        delta = "" if va is None or vb is None else f"{vb - va:+.4f}"
        lines.append(f"| {k} | {va} | {vb} | {delta} |")
    return "\n".join(lines)


def main() -> None:
    from copilot_shared.envfile import load_dotenv
    load_dotenv()          # reads ./.env, so no manual exporting (works on Windows)
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="eval/golden_set.jsonl")
    ap.add_argument("--label", default="run")
    ap.add_argument("--mode", default="hybrid", choices=["hybrid", "dense", "bm25"])
    ap.add_argument("--no-xrefs", action="store_true")
    ap.add_argument("--k", type=int, default=6)
    ap.add_argument("--with-llm", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="only the first N golden questions (a quick trial run)")
    ap.add_argument("--pause", type=float, default=0.0, help="seconds to wait after each question (with --with-llm: avoids free-tier rate limits)")
    ap.add_argument("--compare", nargs=2, metavar=("BEFORE_JSON", "AFTER_JSON"))
    args = ap.parse_args()

    if args.compare:
        a, b = (json.loads(Path(p).read_text()) for p in args.compare)
        print(markdown_compare(a, b))
        return

    result = run(args)
    out = Path("eval/results") / f"{args.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    print(f"\nwritten to {out}")


if __name__ == "__main__":
    main()
