"""
Build (or update) the temporal index from Rami's section-version export.

Input: a JSON Lines file, one SectionVersion per line (see copilot_ai/models.py):
  {"version_id": "1026.18@2023-03-20", "section_id": "1026.18", "part": "1026",
   "heading": "§ 1026.18 Content of disclosures.",
   "path": ["Title 12", "Chapter X", "Part 1026", "Subpart C", "§ 1026.18"],
   "text": "...", "valid_from": "2023-03-20", "valid_to": null, "fr_citations": ["88 FR 0000"]}

Usage (after Rami's `python -m copilot_data.cli export`):
  python scripts/build_index.py                       # reads data/section_versions.jsonl + .meta.json
  python scripts/build_index.py other.jsonl --coverage-start 2021-01-01 --coverage-end 2026-09-01 [--rebuild]

For incremental updates after Rami re-ingests, prefer scripts/sync_index.py.

Run with `python -m scripts.build_index` from the repo root, or set PYTHONPATH=.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.embeddings import make_embedder  # noqa: E402
from copilot_ai.index import TemporalIndex  # noqa: E402
from copilot_shared.contract import EXPORT_JSONL, EXPORT_META, SectionVersion, check_intervals  # noqa: E402


def main() -> None:
    from copilot_shared.envfile import load_dotenv
    load_dotenv()          # reads ./.env, so no manual exporting (works on Windows)
    ap = argparse.ArgumentParser()
    ap.add_argument("versions_jsonl", nargs="?", default=EXPORT_JSONL)
    ap.add_argument("--meta", default=EXPORT_META, help="Rami's export metadata (coverage_start / coverage_end)")
    ap.add_argument("--coverage-start", type=date.fromisoformat, help="overrides the value in --meta")
    ap.add_argument("--coverage-end", type=date.fromisoformat, help="overrides the value in --meta")
    ap.add_argument("--rebuild", action="store_true", help="delete the existing index first")
    ap.add_argument("--batch", type=int, default=10, help="section versions per step; progress is saved after each step, so a re-run resumes")
    args = ap.parse_args()

    meta = json.loads(Path(args.meta).read_text(encoding="utf-8")) if Path(args.meta).exists() else {}
    cov_start = args.coverage_start or (date.fromisoformat(meta["coverage_start"]) if meta.get("coverage_start") else None)
    cov_end = args.coverage_end or (date.fromisoformat(meta["coverage_end"]) if meta.get("coverage_end") else None)
    if not (cov_start and cov_end):
        sys.exit("coverage dates missing: pass --coverage-start/--coverage-end or provide Rami's --meta file")

    s = Settings()
    if args.rebuild and os.path.exists(s.index_path):
        os.remove(s.index_path)

    lines = Path(args.versions_jsonl).read_text(encoding="utf-8").splitlines()
    versions = [SectionVersion.from_dict(json.loads(line)) for line in lines if line.strip()]
    problems = check_intervals(versions)
    if problems:
        print("Refusing to index: interval problems in the input:\n  " + "\n  ".join(problems[:50]))
        sys.exit(1)

    t0 = time.time()
    index = TemporalIndex(s.index_path, make_embedder(s))
    n = 0
    batch = max(1, args.batch)
    embedded = 0
    try:
        for i in range(0, len(versions), batch):
            try:
                n += index.add_versions(versions[i : i + batch], s.chunk_max_tokens, s.chunk_min_tokens)
            finally:
                embedded += index.last_embedded      # counted even when the step is interrupted
            print(f"  {min(i + batch, len(versions))}/{len(versions)} versions, {n} chunks ({embedded} embedded, rest reused)", flush=True)
    except RuntimeError as exc:
        print("\nSTOPPED:", str(exc)[:900])
        print(f"{embedded} new embeddings were received in this run and are saved. "
              "Run the same command again (without --rebuild) when the limit has reset.")
        sys.exit(2)
    index.clear_vector_cache()
    index.set_coverage(cov_start, cov_end)
    print(json.dumps(index.stats(), indent=2))
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
