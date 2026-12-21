r"""
Golden-set helper that reads the EXPORT FILE instead of PostgreSQL (for a PC without the database).

Commands (run from the project folder):

  .\.venv\Scripts\python.exe scripts\golden_offline.py candidates
      sections that changed inside our coverage: where date-sensitive questions come from

  .\.venv\Scripts\python.exe scripts\golden_offline.py diff --section 1026.52 --from 2024-03-01 --to 2024-06-01
      ONLY the lines that differ between two dates (old text, then new text). Fastest way to see
      what a question could ask about, and to check that the answer really changes.

  .\.venv\Scripts\python.exe scripts\golden_offline.py show --section 1026.52 --date 2024-06-01 --grep "safe harbor"
      readable text in force on a date; --grep keeps only the lines that contain that word.
      Without --grep it prints the whole section (long). Add --json for the old JSON output.

  .\.venv\Scripts\python.exe scripts\golden_offline.py list
      the golden set as a readable checklist: one block per group, DONE / TODO per date, answers shown.
      Add --todo to hide finished groups.

  .\.venv\Scripts\python.exe scripts\golden_offline.py add --from eval\golden_set.PART2.jsonl
      appends the lines of another question file to eval\golden_set.jsonl (refuses if an id already exists).

  .\.venv\Scripts\python.exe scripts\golden_offline.py verify --by Rami
      for questions that already carry a proposed answer: re-checks that every answer phrase really is in the
      text in force on the date(s) of the question. Shows the result and signs NOTHING until you add --yes.
      Read each line first: signing means "I checked this against the text".

  .\.venv\Scripts\python.exe scripts\golden_offline.py edit --group qm-threshold --section 1026-Supplement-I --dates 2022-06-01,2023-06-01
      changes a group's section, dates or question (any of the three). Its answers are reset to TODO,
      because a changed question or date has to be checked again.

  .\.venv\Scripts\python.exe scripts\golden_offline.py drop --group supp-threshold
      deletes a whole group from the file. (--id single-03 deletes just one question.)
      edit also accepts --id (one question, not a group) and --note.

  .\.venv\Scripts\python.exe scripts\golden_offline.py fill --group late-fee-first --by Rami --answer '2024-03-01=$30' --answer '2024-06-01=$8'
      writes the answers YOU typed into eval\golden_set.jsonl for one group (no manual JSON editing).
      Each answer must appear word for word in the text in force on that date, or it refuses.
      Use SINGLE quotes in PowerShell ($30 inside double quotes is read as a variable).
      --abstain 2025-06-01 marks that date as "the system should abstain".

  .\.venv\Scripts\python.exe scripts\golden_offline.py validate eval\golden_set.jsonl
      checks the rules (50+ questions, 15+ date-sensitive, sections existed on their date,
      no <placeholders>, a person's name in verified_by)

It never writes answers: expected answers must be typed by a person after reading the text.
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
import textwrap
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import golden_helper as gh  # noqa: E402  (reuses its candidates / show / validate logic)
from copilot_shared.contract import EXPORT_JSONL, EXPORT_META, SectionVersion, is_in_force  # noqa: E402
from copilot_shared.envfile import load_dotenv  # noqa: E402


class JsonlStore:
    """Just enough of the Store interface, backed by data/section_versions.jsonl."""

    def __init__(self, jsonl: str, meta: str):
        lines = Path(jsonl).read_text(encoding="utf-8").splitlines()
        self.versions = [SectionVersion.from_dict(json.loads(x)) for x in lines if x.strip()]
        m = json.loads(Path(meta).read_text(encoding="utf-8")) if Path(meta).exists() else {}
        self._cov = (date.fromisoformat(m["coverage_start"]) if m.get("coverage_start") else None,
                     date.fromisoformat(m["coverage_end"]) if m.get("coverage_end") else None)

    def coverage(self):
        return self._cov

    def section_ids(self, part: str):
        return sorted({v.section_id for v in self.versions if v.part == part})

    def section_history(self, sid: str):
        return sorted((v for v in self.versions if v.section_id == sid), key=lambda v: v.valid_from)

    def version_at(self, sid: str, on: date):
        for v in self.section_history(sid):
            if is_in_force(v.valid_from, v.valid_to, on):
                return v
        return None


def _wrap(prefix: str, line: str, width: int = 110) -> str:
    return textwrap.fill(line, width=width, initial_indent=prefix, subsequent_indent=" " * len(prefix))


def _words_marked(old: str, new: str) -> tuple[str, str]:
    """Same two lines, with [[...]] around the words that were removed / added."""
    a, b = old.split(), new.split()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    ra, rb = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            ra += a[i1:i2]
            rb += b[j1:j2]
        else:
            if i2 > i1:
                ra.append("[[" + " ".join(a[i1:i2]) + "]]")
            if j2 > j1:
                rb.append("[[" + " ".join(b[j1:j2]) + "]]")
    return " ".join(ra), " ".join(rb)


def diff_text(store: JsonlStore, sid: str, d1: date, d2: date, limit: int = 40) -> str:
    a, b = store.version_at(sid, d1), store.version_at(sid, d2)
    if a is None or b is None:
        gone = [str(d) for d, v in ((d1, a), (d2, b)) if v is None]
        return f"Section {sid} was NOT in force on {', '.join(gone)} (no text to compare)."
    head = (f"{sid}: version in force on {d1} = {a.version_id} (from {a.valid_from})\n"
            f"{sid}: version in force on {d2} = {b.version_id} (from {b.valid_from})\n")
    if a.version_id == b.version_id:
        return head + "\nSAME VERSION on both dates: nothing changed. Choose other dates."
    la, lb = a.text.splitlines(), b.text.splitlines()
    out = [head]
    n = 0
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        n += 1
        if n > limit:
            out.append(f"... more changes not shown (use --limit {limit * 3}).")
            break
        out.append(f"--- change {n} ---")
        if op == "replace" and (i2 - i1) == (j2 - j1):
            for x, y in zip(la[i1:i2], lb[j1:j2]):
                mx, my = _words_marked(x, y)
                out.append(_wrap(f"OLD ({d1}): ", mx))
                out.append(_wrap(f"NEW ({d2}): ", my))
        else:
            for x in la[i1:i2]:
                out.append(_wrap(f"OLD ({d1}): ", x))
            for y in lb[j1:j2]:
                out.append(_wrap(f"NEW ({d2}): ", y))
    if n == 0:
        out.append("The text is identical (only dates / citations differ). Choose other dates.")
    else:
        out.append(f"\n{n} changed block(s). [[double brackets]] = the words that differ.")
    return "\n".join(out)


def show_plain(store: JsonlStore, sid: str, dates: list[date], grep: str | None, context: int = 0) -> str:
    out = []
    for d in dates:
        v = store.version_at(sid, d)
        if v is None:
            out.append(f"===== {sid} on {d}: NOT IN FORCE (no text) =====")
            continue
        out.append(f"===== {sid} on {d}: {v.version_id}  valid {v.valid_from} -> {v.valid_to or 'open'}  "
                   f"{', '.join(v.fr_citations)} =====")
        lines = v.text.splitlines()
        if grep:
            hit = [k for k, x in enumerate(lines) if grep.lower() in x.lower()]
            keep = sorted({j for k in hit for j in range(max(0, k - context), min(len(lines), k + context + 1))})
            lines = [lines[j] for j in keep]
            if not lines:
                out.append(f"(no line contains '{grep}')")
        for x in lines:
            out.append(_wrap("", x))
            out.append("")
    return "\n".join(out)


def fill_group(store: JsonlStore, path: str, group: str, by: str, answers: list[str],
               abstains: list[str], force: bool) -> str:
    rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    mine = [r for r in rows if r.get("group") == group]
    if not mine:
        return f"ERROR: no group '{group}' in {path}. Groups: {sorted({r.get('group') for r in rows if r.get('group')})}"
    want: dict[str, list[str]] = {}
    for a in answers:
        if "=" not in a:
            return f"ERROR: --answer must look like 2024-03-01=$30 (got: {a})"
        d, phrases = a.split("=", 1)
        want[d.strip()] = [x.strip() for x in phrases.split("|") if x.strip()]
    for d in abstains:
        want[d.strip()] = []
    problems = []
    dates_in_file = {r["as_of"] for r in mine}
    for d in want:
        if d not in dates_in_file:
            problems.append(f"{d} is not one of this group's dates {sorted(dates_in_file)}")
    for r in mine:
        d = r["as_of"]
        if d not in want:
            continue
        for phrase in want[d]:
            ok = False
            for sid in r.get("expected_sections", []):
                v = store.version_at(sid, date.fromisoformat(d))
                if v is not None and phrase.lower() in v.text.lower():
                    ok = True
            if not ok and not force:
                problems.append(f"'{phrase}' is NOT in the text of {r.get('expected_sections')} on {d} "
                                f"(typo? check with show --grep)")
    if problems:
        return "NOTHING WRITTEN.\n" + "\n".join("  - " + x for x in problems)
    changed = []
    for r in mine:
        d = r["as_of"]
        if d in want:
            if d in abstains:
                r["expected_abstain"], r["expected_answer_contains"] = True, []
            else:
                r["expected_abstain"], r["expected_answer_contains"] = False, want[d]
            r["verified_by"] = by
            changed.append(f"{r['id']} ({d}) -> {'ABSTAIN' if d in abstains else want[d]}")
    Path(path).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    left = [r["as_of"] for r in mine if r["as_of"] not in want]
    msg = "WRITTEN:\n" + "\n".join("  " + x for x in changed)
    if left:
        msg += f"\nSTILL TO FILL in this group: {left}"
    return msg


def _load_rows(path: str) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def _save_rows(path: str, rows: list[dict]) -> None:
    Path(path).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def edit_group(store: JsonlStore, path: str, group: str | None, question: str | None,
               section: str | None, dates: str | None, qid: str | None = None, note: str | None = None) -> str:
    rows = _load_rows(path)
    if qid:
        idx = [i for i, r in enumerate(rows) if r.get("id") == qid]
        group = qid
    else:
        idx = sorted((i for i, r in enumerate(rows) if r.get("group") == group), key=lambda i: rows[i]["as_of"])
    if not idx:
        return f"ERROR: nothing named '{group}' in {path}."
    if not (question or section or dates or note):
        return "ERROR: give at least one of --question, --section, --dates, --note."
    new_dates = None
    if dates:
        new_dates = sorted(x.strip() for x in dates.split(",") if x.strip())
        try:
            for d in new_dates:
                date.fromisoformat(d)
        except ValueError:
            return f"ERROR: dates must look like 2022-06-01 and be separated by commas (got: {dates})"
        if len(new_dates) != len(idx):
            return f"ERROR: group '{group}' has {len(idx)} lines, so give exactly {len(idx)} dates (got {len(new_dates)})."
    secs = [x.strip() for x in section.split(",") if x.strip()] if section else None
    problems = []
    for k, i in enumerate(idx):
        d = new_dates[k] if new_dates else rows[i]["as_of"]
        for sid in (secs if secs is not None else rows[i].get("expected_sections", [])):
            if store.version_at(sid, date.fromisoformat(d)) is None:
                problems.append(f"section {sid} was not in force on {d}")
    if problems:
        return "NOTHING WRITTEN.\n" + "\n".join("  - " + x for x in problems)
    for k, i in enumerate(idx):
        r = rows[i]
        if new_dates:
            r["as_of"] = new_dates[k]
        if secs is not None:
            r["expected_sections"] = secs
        if question:
            r["question"] = question
        if note is not None:
            r["notes"] = note
        if r.get("type") != "unanswerable":
            r["expected_answer_contains"] = ["<FILL from the text>"]
            r["expected_abstain"] = False
            r["verified_by"] = ""
    _save_rows(path, rows)
    if all(rows[i].get("type") == "unanswerable" for i in idx):
        return f"WRITTEN: '{group}' updated (it is still an 'unanswerable' question, so nothing else to do)."
    return (f"WRITTEN: group '{group}' now = {rows[idx[0]]['expected_sections']} on "
            f"{[rows[i]['as_of'] for i in idx]}\nIts answers are TODO again: run fill for it.")


def drop_group(path: str, group: str | None, qid: str | None = None) -> str:
    rows = _load_rows(path)
    keep = [r for r in rows if (r.get("id") != qid if qid else r.get("group") != group)]
    if len(keep) == len(rows):
        return f"ERROR: nothing named '{qid or group}' in {path}."
    _save_rows(path, keep)
    return f"WRITTEN: removed '{qid or group}' ({len(rows) - len(keep)} lines). {len(keep)} lines left."


def add_rows(path: str, src: str) -> str:
    existing = _load_rows(path) if Path(path).exists() else []
    new = _load_rows(src)
    have = {r.get("id") for r in existing}
    dup = [r["id"] for r in new if r.get("id") in have]
    if dup:
        return "NOTHING WRITTEN. These ids are already in the file: " + ", ".join(dup)
    _save_rows(path, existing + new)
    return f"WRITTEN: added {len(new)} lines. The file now has {len(existing) + len(new)} lines."


def _places(r: dict) -> list[tuple[str, str]]:
    """(section, date) pairs where this question's answer must be found in the text."""
    out = []
    if r.get("type") == "multi_hop" and r.get("steps"):
        for st in r["steps"]:
            for sid in st.get("expected_sections") or r.get("expected_sections", []):
                out.append((sid, st["as_of"]))
    else:
        for sid in r.get("expected_sections", []):
            out.append((sid, r["as_of"]))
    return out


def verify_rows(store: JsonlStore, path: str, by: str, yes: bool) -> str:
    rows = _load_rows(path)
    pending = [r for r in rows if r.get("type") != "unanswerable" and not r.get("verified_by")
               and "<" not in json.dumps(r)]
    out, good = [], []
    for r in pending:
        places = _places(r)
        missing_sec = [f"{sid} not in force on {d}" for sid, d in places
                       if store.version_at(sid, date.fromisoformat(d)) is None]
        checks = []
        for ph in r.get("expected_answer_contains", []):
            found = any((v := store.version_at(sid, date.fromisoformat(d))) is not None and ph.lower() in v.text.lower()
                        for sid, d in places)
            checks.append((ph, found))
        ok = not missing_sec and (all(f for _, f in checks) if checks else bool(r.get("expected_abstain")))
        tag = "OK  " if ok else "FAIL"
        out.append(f"{tag} {r['id']}  ({r['type']}, {r['as_of']})")
        out.append(_wrap("       Q: ", r["question"], 100))
        out.append("       answer must contain: " + ", ".join(f"'{p}'" + ("" if f else "  <-- NOT IN THE TEXT")
                                                               for p, f in checks))
        for m in missing_sec:
            out.append(f"       problem: {m}")
        if ok:
            good.append(r)
    n_fail = len(pending) - len(good)
    if not pending:
        return "Nothing to verify: every question that has an answer is already signed (or still has a <placeholder>)."
    out.append("")
    out.append(f"{len(good)} OK, {n_fail} FAIL, out of {len(pending)} waiting for a signature.")
    if yes:
        for r in good:
            r["verified_by"] = by
        _save_rows(path, rows)
        out.append(f"SIGNED by {by}: {len(good)} questions. The FAIL ones were left unsigned.")
    else:
        out.append("Nothing signed yet. If you agree with every OK line, run the same command again with --yes.")
    return "\n".join(out)


def list_set(path: str, todo_only: bool) -> str:
    rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    blocks: dict[str, list[dict]] = {}
    for r in rows:
        blocks.setdefault(r.get("group") or r.get("id"), []).append(r)

    def done(r: dict) -> bool:
        return "<" not in json.dumps(r) and (bool(r.get("verified_by")) or r.get("type") == "unanswerable")

    out, n_done = [], 0
    for g, members in blocks.items():
        ok = [done(m) for m in members]
        n_done += sum(ok)
        if todo_only and all(ok):
            continue
        first = members[0]
        out.append(f"[{'DONE' if all(ok) else 'TODO'}] {g}   ({', '.join(first.get('expected_sections', [])) or 'no section'}, "
                   f"{first.get('type')})")
        out.append(_wrap("   Q: ", first.get("question", ""), 100))
        for m, k in zip(members, ok):
            if k:
                ans = "ABSTAIN (system should refuse)" if m.get("expected_abstain") else " + ".join(m.get("expected_answer_contains", []))
                out.append(f"   {m['as_of']}  done   answer: {ans}   (checked by {m.get('verified_by') or '-'})")
            else:
                out.append(f"   {m['as_of']}  TODO")
        out.append("")
    ds = sum(1 for r in rows if r.get("type") == "date_sensitive" and done(r))
    ds_all = sum(1 for r in rows if r.get("type") == "date_sensitive")
    out.append(f"Finished {n_done} of {len(rows)} questions. Date-sensitive finished: {ds} of {ds_all} (need 15 or more).")
    return "\n".join(out)


def main() -> None:
    for s in (sys.stdout, sys.stderr):      # Windows consoles: never crash on § or —
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    load_dotenv()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates").add_argument("--part", default="1026")
    p = sub.add_parser("show")
    p.add_argument("--section", required=True)
    p.add_argument("--date", type=date.fromisoformat, action="append", required=True)
    p.add_argument("--grep", default=None)
    p.add_argument("--context", type=int, default=0, help="with --grep: also show N lines before and after")
    p.add_argument("--json", action="store_true")
    q = sub.add_parser("diff")
    q.add_argument("--section", required=True)
    q.add_argument("--from", dest="d1", type=date.fromisoformat, required=True)
    q.add_argument("--to", dest="d2", type=date.fromisoformat, required=True)
    q.add_argument("--limit", type=int, default=40)
    f = sub.add_parser("fill")
    f.add_argument("--group", required=True)
    f.add_argument("--by", required=True, help="your name: the person who checked the text")
    f.add_argument("--answer", action="append", default=[], help="DATE=phrase  (use | between several phrases)")
    f.add_argument("--abstain", action="append", default=[], help="DATE where the system should abstain")
    f.add_argument("--file", default="eval/golden_set.jsonl")
    f.add_argument("--force", action="store_true", help="skip the 'phrase must be in the text' check")
    e = sub.add_parser("edit")
    e.add_argument("--group", default=None)
    e.add_argument("--id", dest="qid", default=None, help="edit ONE question by its id instead of a group")
    e.add_argument("--note", default=None)
    e.add_argument("--question", default=None)
    e.add_argument("--section", default=None, help="one section, or several separated by commas")
    e.add_argument("--dates", default=None, help="comma-separated, one per line of the group")
    e.add_argument("--file", default="eval/golden_set.jsonl")
    dr = sub.add_parser("drop")
    dr.add_argument("--group", default=None)
    dr.add_argument("--id", dest="qid", default=None)
    dr.add_argument("--file", default="eval/golden_set.jsonl")
    ad = sub.add_parser("add")
    ad.add_argument("--from", dest="src", required=True)
    ad.add_argument("--file", default="eval/golden_set.jsonl")
    vf = sub.add_parser("verify")
    vf.add_argument("--by", required=True)
    vf.add_argument("--yes", action="store_true")
    vf.add_argument("--file", default="eval/golden_set.jsonl")
    ls = sub.add_parser("list")
    ls.add_argument("--file", default="eval/golden_set.jsonl")
    ls.add_argument("--todo", action="store_true")
    sub.add_parser("validate").add_argument("path")
    args = ap.parse_args()
    if args.cmd == "list":
        print(list_set(args.file, args.todo))
        return
    if args.cmd == "add":
        msg = add_rows(args.file, args.src)
        print(msg)
        if msg.startswith("NOTHING"):
            sys.exit(1)
        return
    store = JsonlStore(EXPORT_JSONL, EXPORT_META)
    if args.cmd == "fill":
        msg = fill_group(store, args.file, args.group, args.by, args.answer, args.abstain, args.force)
        print(msg)
        if msg.startswith(("ERROR", "NOTHING")):
            sys.exit(1)
        return
    if args.cmd == "verify":
        print(verify_rows(store, args.file, args.by, args.yes))
        return
    if args.cmd in ("edit", "drop"):
        if not (args.group or args.qid):
            print("ERROR: give --group NAME or --id QUESTION-ID.")
            sys.exit(1)
        if args.cmd == "edit":
            msg = edit_group(store, args.file, args.group, args.question, args.section, args.dates,
                             args.qid, args.note)
        else:
            msg = drop_group(args.file, args.group, args.qid)
        print(msg)
        if msg.startswith(("ERROR", "NOTHING")):
            sys.exit(1)
        return
    if args.cmd == "diff":
        print(diff_text(store, args.section, args.d1, args.d2, args.limit))
        return
    if args.cmd == "show" and not args.json:
        print(show_plain(store, args.section, args.date, args.grep, args.context))
        return
    if args.cmd == "candidates":
        out = gh.candidates(store, args.part)
    elif args.cmd == "show":
        out = gh.show(store, args.section, args.date)
    else:
        out = gh.validate(store, args.path)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    if args.cmd == "validate" and out["problems"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
