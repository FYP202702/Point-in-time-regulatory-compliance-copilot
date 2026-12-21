r"""
How much embedding work is LEFT? (free: no API call, nothing is changed)

    .\.venv\Scripts\python.exe scripts\index_status.py

It cuts every section version into chunks exactly like build_index.py, counts the DISTINCT chunk
texts, and compares them with the vectors already stored in data\index.sqlite. Then it tells you how
many embeddings are still missing and how many days that takes at a daily limit
(default 1000 per key per day; change with --per-day).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.chunking import chunk_section  # noqa: E402
from copilot_ai.config import Settings  # noqa: E402
from copilot_shared.contract import EXPORT_JSONL, SectionVersion  # noqa: E402
from copilot_shared.envfile import load_dotenv  # noqa: E402


def main() -> int:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("versions_jsonl", nargs="?", default=EXPORT_JSONL)
    ap.add_argument("--per-day", type=int, default=1000, help="new embeddings allowed per key per day")
    ap.add_argument("--keys", type=int, default=2, help="how many keys you rotate")
    args = ap.parse_args()
    s = Settings()

    lines = Path(args.versions_jsonl).read_text(encoding="utf-8").splitlines()
    versions = [SectionVersion.from_dict(json.loads(x)) for x in lines if x.strip()]
    all_chunks = 0
    unique: dict[str, int] = {}
    per_version_new: list[tuple[int, str]] = []
    for sv in versions:
        cs = chunk_section(sv, s.chunk_max_tokens, s.chunk_min_tokens)
        all_chunks += len(cs)
        for c in cs:
            unique.setdefault(hashlib.sha256(c.text.encode("utf-8")).hexdigest(), 0)

    done: set[str] = set()
    cached: set[str] = set()
    if Path(s.index_path).exists():
        db = sqlite3.connect(s.index_path)
        try:
            done = {r[0] for r in db.execute("SELECT DISTINCT text_hash FROM chunks WHERE text_hash IS NOT NULL")}
        except sqlite3.Error:
            pass
        try:                                  # vectors received from the API but not yet attached to finished chunks
            cached = {r[0] for r in db.execute("SELECT text_hash FROM vec_cache")}
        except sqlite3.Error:
            pass
        db.close()
    saved = done | cached
    missing = [h for h in unique if h not in saved]
    print(f"section versions in the export : {len(versions)}")
    print(f"chunks in total                : {all_chunks}")
    print(f"distinct chunk texts           : {len(unique)}   (identical texts are embedded only once)")
    print(f"already embedded (finished)    : {len([h for h in unique if h in done])}")
    print(f"received, saved in the safety copy: {len([h for h in unique if h in cached and h not in done])}")
    print(f"STILL TO EMBED                 : {len(missing)}")
    if missing:
        per = max(1, args.per_day * max(1, args.keys))
        days = -(-len(missing) // per)
        print(f"at {args.per_day} per key per day with {args.keys} key(s): about {days} day(s)")
    else:
        print("Nothing left: the index is complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
