r"""
Which golden questions does retrieval get "wrong at rank 1", and what took the place of the right section?

  .\.venv\Scripts\python.exe scripts\eval_misses.py
  .\.venv\Scripts\python.exe scripts\eval_misses.py --a eval\results\baseline.json --b eval\results\improved.json

Reads two result files written by eval\harness.py plus eval\golden_set.jsonl. Prints, for every question
where the first retrieved section is not an expected section: the question, what was expected, and the
top sections of each run. Ends with a count of which sections won instead.
It changes nothing and calls no API.
"""
from __future__ import annotations

import argparse
import json
import sys
import textwrap
from collections import Counter
from pathlib import Path


def flat(rec: dict) -> list[str]:
    out: list[str] = []
    for st in rec.get("steps", []):
        out += st.get("sections", [])
    return list(dict.fromkeys(out))


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="eval/results/baseline.json")
    ap.add_argument("--b", default="eval/results/improved.json")
    ap.add_argument("--golden", default="eval/golden_set.jsonl")
    args = ap.parse_args()

    gold = {}
    for line in Path(args.golden).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            gold[r["id"]] = r
    ra = {r["id"]: r for r in json.loads(Path(args.a).read_text(encoding="utf-8"))["per_question"]}
    rb = {r["id"]: r for r in json.loads(Path(args.b).read_text(encoding="utf-8"))["per_question"]}
    la, lb = Path(args.a).stem, Path(args.b).stem

    won_a, won_b = Counter(), Counter()
    n_a = n_b = n_scored = 0
    lines: list[str] = []
    for qid, g in gold.items():
        exp = g.get("expected_sections", [])
        if not exp or qid not in ra or qid not in rb:
            continue
        n_scored += 1
        fa, fb = flat(ra[qid]), flat(rb[qid])
        miss_a = not fa or fa[0] not in exp
        miss_b = not fb or fb[0] not in exp
        n_a += miss_a
        n_b += miss_b
        if miss_a:
            won_a[fa[0] if fa else "(nothing)"] += 1
        if miss_b:
            won_b[fb[0] if fb else "(nothing)"] += 1
        if not (miss_a or miss_b):
            continue
        tag = "WORSE in " + lb if (miss_b and not miss_a) else ("BETTER in " + lb if (miss_a and not miss_b) else "wrong in both")
        lines.append(f"{qid}  ({g.get('type')}, {g.get('as_of')})   [{tag}]")
        lines.append(textwrap.fill(g["question"], 100, initial_indent="   Q: ", subsequent_indent="      "))
        lines.append(f"   expected : {exp}")
        lines.append(f"   {la:<9}: {fa[:5]}")
        lines.append(f"   {lb:<9}: {fb[:5]}")
        lines.append("")
    print("\n".join(lines))
    print(f"Scored questions (with an expected section): {n_scored}")
    print(f"Wrong section at rank 1:  {la} = {n_a}   {lb} = {n_b}")
    print(f"Sections that took rank 1 instead, in {la}: {dict(won_a)}")
    print(f"Sections that took rank 1 instead, in {lb}: {dict(won_b)}")


if __name__ == "__main__":
    main()
