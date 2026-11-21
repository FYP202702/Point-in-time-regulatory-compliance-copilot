"""
SHARED TASK (Rami + Brian): build and check the golden evaluation set.

  python scripts/golden_helper.py candidates --part 1026
      sections with 2+ versions inside our coverage: where three-date questions come from

  python scripts/golden_helper.py show --section 1026.35 --date 2023-01-01 --date 2024-06-01 --date 2026-09-01
      the exact text in force on each date (and the rule that created it), for writing
      expected answers by hand

  python scripts/golden_helper.py validate eval/golden_set.jsonl
      checks the brief's requirements and that every expected section existed on its date

The expected answers themselves must be typed by a person after reading the
text this prints; the script never writes them (that would be grading the
system with its own output).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_data.config import DataSettings  # noqa: E402
from copilot_data.db import connect  # noqa: E402
from copilot_data.store import Store  # noqa: E402

TYPES = {"single", "date_sensitive", "multi_hop", "adversarial", "unanswerable"}


def candidates(store: Store, part: str) -> list[dict]:
    cs, ce = store.coverage()
    out = []
    for sid in store.section_ids(part):
        hist = store.section_history(sid)
        inside = [v for v in hist if cs and v.valid_from > cs]
        if inside:
            out.append({"section_id": sid, "heading": hist[-1].heading, "versions": len(hist),
                        "changed_on": [v.valid_from.isoformat() for v in inside],
                        "fr_citations": sorted({c for v in inside for c in v.fr_citations})})
    return sorted(out, key=lambda r: -len(r["changed_on"]))


def show(store: Store, section_id: str, dates: list[date]) -> list[dict]:
    rows = []
    for d in dates:
        v = store.version_at(section_id, d)
        rows.append({"date": d.isoformat(), "version_id": v.version_id if v else None,
                     "valid_from": v.valid_from.isoformat() if v else None,
                     "valid_to": v.valid_to.isoformat() if v and v.valid_to else None,
                     "fr_citations": v.fr_citations if v else [], "text": v.text if v else None})
    return rows


def validate(store: Store, path: str) -> dict:
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    problems: list[str] = []
    ids = [r.get("id") for r in rows]
    for i in {x for x in ids if ids.count(x) > 1}:
        problems.append(f"duplicate id {i}")
    date_sensitive = 0
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        rid = r.get("id")
        if r.get("type") not in TYPES:
            problems.append(f"{rid}: type must be one of {sorted(TYPES)}")
        if "<" in json.dumps(r):
            problems.append(f"{rid}: still contains a <placeholder>")
        try:
            on = date.fromisoformat(r["as_of"])
        except (KeyError, ValueError):
            problems.append(f"{rid}: as_of missing or not YYYY-MM-DD")
            continue
        if r.get("type") == "date_sensitive":
            date_sensitive += 1
        for sid in r.get("expected_sections", []):
            if store.version_at(sid, on) is None:
                problems.append(f"{rid}: expected section {sid} was not in force on {on}")
        if not r.get("expected_abstain") and r.get("type") != "unanswerable" and not r.get("expected_answer_contains"):
            problems.append(f"{rid}: no expected_answer_contains")
        if not r.get("verified_by") and r.get("type") != "unanswerable":
            problems.append(f"{rid}: verified_by is empty (who checked it against the eCFR text?)")
        if r.get("group"):
            groups[r["group"]].append(r)
    for g, members in groups.items():
        dates = {m["as_of"] for m in members}
        if len(dates) < 2:
            problems.append(f"group {g}: needs the same question at 2+ different dates")
        answers = {json.dumps(m.get("expected_answer_contains")) for m in members}
        if len(answers) < len(members):
            problems.append(f"group {g}: two dates share the same expected answer — is it really date-sensitive?")
    summary = {"questions": len(rows), "date_sensitive": date_sensitive, "groups": len(groups),
               "meets_50": len(rows) >= 50, "meets_15_date_sensitive": date_sensitive >= 15, "problems": problems}
    return summary


def main() -> None:
    from copilot_shared.envfile import load_dotenv
    load_dotenv()          # reads ./.env, so no manual exporting (works on Windows)
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates").add_argument("--part", required=True)
    p = sub.add_parser("show"); p.add_argument("--section", required=True)
    p.add_argument("--date", type=date.fromisoformat, action="append", required=True)
    sub.add_parser("validate").add_argument("path")
    args = ap.parse_args()
    store = Store(connect(DataSettings().db_url))
    store.init_schema()
    if args.cmd == "candidates":
        out = candidates(store, args.part)
    elif args.cmd == "show":
        out = show(store, args.section, args.date)
    else:
        out = validate(store, args.path)
    print(json.dumps(out, indent=2))
    if args.cmd == "validate" and out["problems"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
