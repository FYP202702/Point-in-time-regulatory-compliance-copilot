r"""
One-command self-check of Brian's lane (Retrieval & AI).

    .\.venv\Scripts\python.exe scripts\brian_selfcheck.py            # free: no API call at all
    .\.venv\Scripts\python.exe scripts\brian_selfcheck.py --live     # also 5 small Gemini calls

Prints PASS / FAIL / WARN per check and ends with ALL CHECKS PASSED (or tells you what to send to Claude).
It changes nothing and never prints your API key.

What it checks, in this order:
  1. the setup      .env, key present (hidden), data export, index file
  2. the index      complete, matches the export, same size as Rami's export
  3. the date rule  the SAME section gives different text on 2024-03-01 and 2024-06-01;
                    no retrieved chunk is ever out of force; a date before 2021 abstains
  4. the tests      pytest (offline)
  5. the golden set 50+ questions, 15+ date-sensitive, no problems
  6. the results    eval/results/baseline.json and improved.json: leakage 0.0, recall, numbers
  7. (--live)       Gemini chat + embedding work; real answers: $30 on 2024-03-01, $8 on 2024-06-01,
                    BEFORE_COVERAGE on 2019-01-01
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)                                    # all relative paths (data\, eval\, .env) resolve from the repo root
sys.path.insert(0, str(ROOT))
for stream in (sys.stdout, sys.stderr):           # Windows consoles: never crash on an odd character
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from copilot_shared.envfile import load_dotenv  # noqa: E402

FAILS = 0
WARNS = 0
CHECKS = 0

LATE_FEE_SECTION = "1026.52"                      # the section whose amount changes between 2024-03-01 and 2024-06-01
DATE_BEFORE, DATE_AFTER = date(2024, 3, 1), date(2024, 6, 1)
AMOUNT_BEFORE = re.compile(r"\$30(?!\d)")
AMOUNT_AFTER = re.compile(r"\$8(?![\d,])")


def check(ok: bool, label: str, detail: str = "") -> bool:
    global FAILS, CHECKS
    CHECKS += 1
    FAILS += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"   ({detail})" if detail else ""))
    return ok


def warn(label: str, detail: str = "") -> None:
    global WARNS
    WARNS += 1
    print(f"WARN  {label}" + (f"   ({detail})" if detail else ""))


def info(text: str) -> None:
    print(f"info  {text}")


def title(text: str) -> None:
    print(f"\n== {text}")


def run(args: list[str], timeout: int = 900) -> tuple[int, str]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    try:
        p = subprocess.run([sys.executable, *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env, cwd=ROOT)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


# --------------------------------------------------------------------------- 1. setup
def check_setup() -> dict | None:
    title("1. Setup")
    check(sys.version_info >= (3, 10), "Python is 3.10 or newer", sys.version.split()[0])
    if not (".venv" in sys.executable.replace("\\", "/") or sys.prefix != getattr(sys, "base_prefix", sys.prefix)):
        warn("not running from the project's .venv (use .\\.venv\\Scripts\\python.exe)", sys.executable)
    check(Path(".env").exists(), ".env file exists")
    from copilot_ai.config import Settings
    s = Settings()
    check(bool(s.llm_api_key), "LLM_API_KEY is filled in (value hidden)")
    check(s.llm_provider == "gemini", "LLM_PROVIDER is gemini", s.llm_provider)
    info(f"chat model: {s.llm_model}   embedder: {s.embedder}   embedding model: {s.embedding_model}   "
         f"dimensions: {s.embedding_dimensions}")

    jsonl, meta = Path("data/section_versions.jsonl"), Path("data/section_versions.meta.json")
    if not (check(jsonl.exists(), "data\\section_versions.jsonl exists (Rami's export)")
            and check(meta.exists(), "data\\section_versions.meta.json exists")):
        return None
    m = json.loads(meta.read_text(encoding="utf-8"))
    n_lines = sum(1 for x in jsonl.read_text(encoding="utf-8").splitlines() if x.strip())
    check(n_lines == m.get("n_versions"), "export file and its meta file agree on the number of versions",
          f"{n_lines} lines, meta says {m.get('n_versions')}")
    info(f"export: parts {m.get('parts')}  coverage {m.get('coverage_start')} to {m.get('coverage_end')}  "
         f"exported {m.get('exported_at', m.get('exported', '?'))}")
    check(Path(s.index_path).exists(), f"index file exists: {s.index_path}")
    return m


# --------------------------------------------------------------------------- 2. index
def check_index(meta: dict) -> object | None:
    title("2. Index")
    rc, out = run(["scripts/check_index.py"])
    check(rc == 0 and "ALL CHECKS PASSED" in out, "scripts\\check_index.py says ALL CHECKS PASSED")
    if rc != 0 or "ALL CHECKS PASSED" not in out:
        print("      ---- output of check_index.py ----")
        for line in out.strip().splitlines()[-25:]:
            print("      " + line)
    rc, out = run(["scripts/index_status.py"])
    m = re.search(r"STILL TO EMBED\s*:\s*(\d+)", out)
    check(bool(m) and int(m.group(1)) == 0, "no embedding work is left (STILL TO EMBED 0)",
          f"{m.group(1)} left" if m else "could not read the output")

    from copilot_ai.config import Settings
    from copilot_ai.embeddings import make_embedder
    from copilot_ai.index import TemporalIndex
    s = Settings()
    idx = TemporalIndex(s.index_path, make_embedder(s))

    def _no_api(*_a, **_k):                      # proves that nothing below can spend a request
        raise RuntimeError("selfcheck (offline part) must not call the embedding API")
    idx.embedder.embed = _no_api                  # type: ignore[method-assign]

    st = idx.stats()
    check(st["versions"] == meta.get("n_versions"), "the index holds every section version of the export",
          f"{st['versions']} in index, {meta.get('n_versions')} in export")
    check(st["chunks"] > 0, "the index holds chunks", f"{st['chunks']} chunks, {st['sections']} sections")
    check(st["coverage_start"] == meta.get("coverage_start") and st["coverage_end"] == meta.get("coverage_end"),
          "the index coverage equals the export coverage", f"{st['coverage_start']} to {st['coverage_end']}")
    info(f"embedder stored in the index: {st['embedder']}")
    return idx


# --------------------------------------------------------------------------- 3. date rule
def check_date_rule(idx) -> None:
    title("3. The point-in-time rule (the core of the project)")
    before = idx.section_chunks_at(LATE_FEE_SECTION, DATE_BEFORE)
    after = idx.section_chunks_at(LATE_FEE_SECTION, DATE_AFTER)
    if not (check(bool(before), f"section {LATE_FEE_SECTION} has text in force on {DATE_BEFORE}")
            and check(bool(after), f"section {LATE_FEE_SECTION} has text in force on {DATE_AFTER}")):
        return
    v_before = {c.version_id for c in before}
    v_after = {c.version_id for c in after}
    check(v_before.isdisjoint(v_after), "the two dates use DIFFERENT versions of the section",
          f"{sorted(v_before)} vs {sorted(v_after)}")
    t_before = "\n".join(c.text for c in before)
    t_after = "\n".join(c.text for c in after)
    check(bool(AMOUNT_BEFORE.search(t_before)), f"the {DATE_BEFORE} text contains $30")
    check(bool(AMOUNT_AFTER.search(t_after)), f"the {DATE_AFTER} text contains $8")
    check(all(c.in_force_on(DATE_BEFORE) for c in before) and all(c.in_force_on(DATE_AFTER) for c in after),
          "every chunk returned for a date is in force on that date (valid_from <= date < valid_to)")

    # keyword-only retrieval (no API) on several dates: nothing out of force may ever come back
    from copilot_ai.config import Settings
    from copilot_ai.retriever import TemporalRetriever
    s = Settings()
    s.follow_cross_references = False
    r = TemporalRetriever(idx, s)
    queries = ["late fee safe harbor credit card", "qualified mortgage debt-to-income", "periodic statement billing error"]
    dates = [date(2021, 1, 1), date(2022, 6, 1), DATE_BEFORE, DATE_AFTER, date(2025, 6, 1), date(2026, 9, 1)]
    bad = n = 0
    for d in dates:
        for q in queries:
            res = r.retrieve(q, d, k=6, mode="bm25")
            for rc in res.chunks:
                n += 1
                bad += 0 if rc.chunk.in_force_on(d) else 1
    check(bad == 0 and n > 0, f"retrieval never returns a chunk that was not in force ({len(dates)} dates x {len(queries)} queries)",
          f"{n} chunks checked, {bad} out of force")

    # a date before our coverage must abstain, without any AI call
    from copilot_ai.llm import ScriptedChat
    from copilot_ai.pipeline import CopilotPipeline

    def _boom(_s: str, _u: str) -> dict:
        raise RuntimeError("the AI model must not be called for a date before coverage")
    s2 = Settings()
    s2.use_llm_decomposition = False
    pipe = CopilotPipeline(idx, ScriptedChat(_boom, name="must-not-be-called"), s2, None)
    ans = pipe.ask("What was the late fee safe harbor?", date(2019, 1, 1))
    sub = ans.sub_answers[0]
    check(sub.status == "abstained" and sub.abstain_reason == "BEFORE_COVERAGE",
          "a question dated 2019-01-01 abstains with BEFORE_COVERAGE (no answer is generated)", f"{sub.status} / {sub.abstain_reason}")


# --------------------------------------------------------------------------- 4. tests
def check_tests() -> None:
    title("4. Automatic tests (offline)")
    rc, out = run(["-m", "pytest", "-q", "-p", "no:cacheprovider"], timeout=900)
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    passed = re.search(r"(\d+) passed", tail)
    failed = re.search(r"(\d+) failed", tail) or re.search(r"(\d+) error", tail)
    check(rc == 0 and bool(passed) and not failed, "pytest: all tests pass", tail)
    if rc != 0:
        for line in out.strip().splitlines()[-25:]:
            print("      " + line)


# --------------------------------------------------------------------------- 5. golden set
def check_golden() -> None:
    title("5. Golden set")
    path = Path("eval/golden_set.jsonl")
    if not check(path.exists(), "eval\\golden_set.jsonl exists"):
        return
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    types: dict[str, int] = {}
    for r in rows:
        types[r.get("type", "?")] = types.get(r.get("type", "?"), 0) + 1
    info("questions by type: " + ", ".join(f"{k} {v}" for k, v in sorted(types.items())))
    script = Path("scripts/golden_offline.py")
    if not script.exists():
        warn("scripts\\golden_offline.py is missing, so the golden set was not re-validated")
        return
    rc, out = run([str(script), "validate", str(path)])
    try:
        v = json.loads(out[out.index("{"):])
    except Exception:  # noqa: BLE001
        check(False, "golden set validates", "could not read the validator output: " + out.strip()[-300:])
        return
    check(v.get("meets_50", False), "at least 50 questions", str(v.get("questions")))
    check(v.get("meets_15_date_sensitive", False), "at least 15 date-sensitive questions", str(v.get("date_sensitive")))
    check(not v.get("problems"), "no problems reported by the validator (signed, sections in force, no placeholders)",
          "; ".join(v.get("problems", [])[:3]))


# --------------------------------------------------------------------------- 6. results
def check_results() -> None:
    title("6. Evaluation results already produced")
    runs = {}
    for name in ("baseline", "improved"):
        p = Path(f"eval/results/{name}.json")
        if not check(p.exists(), f"eval\\results\\{name}.json exists"):
            continue
        runs[name] = json.loads(p.read_text(encoding="utf-8"))["summary"]
    for name, sm in runs.items():
        check(sm.get("temporal_leakage_ours") == 0.0, f"{name}: temporal leakage of our retriever is 0.0",
              str(sm.get("temporal_leakage_ours")))
        rk = next((k for k in sm if k.startswith("recall@")), None)
        check(bool(rk) and sm[rk] >= 0.95, f"{name}: {rk} is at least 0.95", str(sm.get(rk)))
        check(sm.get("n_questions", 0) >= 50, f"{name}: scored on the full golden set", str(sm.get("n_questions")))
    if len(runs) == 2:
        print("\n      metric                         baseline   improved")
        for k in ("hit@1", "recall@6", "mrr", "temporal_leakage_ours", "temporal_leakage_naive_baseline",
                  "multi_hop_date_accuracy", "multi_hop_step_recall"):
            a, b = runs["baseline"].get(k), runs["improved"].get(k)
            print(f"      {k:<30} {a!s:<10} {b!s:<10}")
        for name, sm in runs.items():
            if "answer_accuracy" in sm:
                info(f"{name} also has answer-level metrics (answer_accuracy {sm['answer_accuracy']})")


# --------------------------------------------------------------------------- 7. live
def ask_json(question: str, on: str) -> dict | None:
    rc, out = run(["scripts/ask.py", question, "--date", on, "--json"], timeout=300)
    try:
        return json.loads(out[out.index("{"):])
    except Exception:  # noqa: BLE001
        warn(f"ask.py gave no readable answer for {on}", out.strip()[-200:])
        return None


def check_live() -> None:
    title("7. Live checks with Gemini (a few free calls)")
    rc, out = run(["scripts/gemini_check.py"], timeout=300)
    ok = "ALL GOOD" in out
    if not ok and re.search(r"\b(503|429|UNAVAILABLE|overloaded|quota)\b", out, re.I):
        warn("Gemini is busy or over its limit right now; run --live again in a few minutes", " ".join(out.strip().splitlines()[-2:])[:150])
        return
    check(ok, "scripts\\gemini_check.py: chat model and embedding model both answer")
    if not ok:
        print("      " + out.strip().replace("\n", "\n      ")[-600:])
        return
    q = "What is the late fee safe harbor amount for a first late payment on a credit card?"
    for on, pattern, label in ((str(DATE_BEFORE), AMOUNT_BEFORE, "$30"), (str(DATE_AFTER), AMOUNT_AFTER, "$8")):
        a = ask_json(q, on)
        if a is None:
            continue
        if a.get("status") == "error":
            warn(f"{on}: Gemini returned an error (usually a temporary 503); run --live again in a minute")
            continue
        text = a.get("summary", "") + " " + " ".join(sa.get("answer", "") for sa in a.get("sub_answers", []))
        check(a.get("status") == "answered" and bool(pattern.search(text)), f"as of {on} the answer says {label}",
              f"status {a.get('status')}")
    a = ask_json("What was the late fee safe harbor?", "2019-01-01")
    if a is not None:
        reasons = [sa.get("abstain_reason") for sa in a.get("sub_answers", [])]
        check(a.get("status") == "abstained" and "BEFORE_COVERAGE" in reasons,
              "as of 2019-01-01 the copilot abstains (BEFORE_COVERAGE)", f"{a.get('status')} {reasons}")


# --------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description="Self-check of Brian's lane")
    ap.add_argument("--live", action="store_true", help="also run 5 small Gemini calls (chat + embedding + 3 questions)")
    ap.add_argument("--skip-tests", action="store_true", help="skip pytest (saves about a minute)")
    args = ap.parse_args()
    load_dotenv()
    print("Brian's lane: self-check   (nothing is changed, nothing secret is printed)")
    meta = check_setup()
    if meta is None:
        print("\nSetup is incomplete: fix the FAIL lines above first, then run this again.")
        return 1
    idx = check_index(meta)
    if idx is not None:
        check_date_rule(idx)
    if not args.skip_tests:
        check_tests()
    check_golden()
    check_results()
    if args.live:
        check_live()
    else:
        print("\n(info) Not run: the live Gemini checks. Add --live to include them.")
    print()
    if FAILS == 0:
        print(f"ALL CHECKS PASSED  ({CHECKS} checks" + (f", {WARNS} warning(s)" if WARNS else "") + ")")
        return 0
    print(f"{FAILS} CHECK(S) FAILED out of {CHECKS}: send this whole output to Claude")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
