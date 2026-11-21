"""
SHARED TASK (Rami + Brian): bring Brian's search index in line with Rami's database.

Run after every `copilot_data.cli rebuild` (new snapshot, retired snapshot):

    python scripts/sync_index.py

What it does, using only shared-contract names:
  1. reads every SectionVersion from Rami's database (COPILOT_DB_URL)
  2. reads {version_id: valid_to} from Brian's index (COPILOT_INDEX_PATH)
  3. versions that are new, or whose valid_to changed  -> index.add_versions()  (re-chunk, re-embed)
     versions that no longer exist (retired snapshot)  -> index.retire_version()
  4. copies coverage_start / coverage_end into the index
Only what changed is re-embedded, so a sync after one new snapshot is quick.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.embeddings import make_embedder  # noqa: E402
from copilot_ai.index import TemporalIndex  # noqa: E402
from copilot_data.config import DataSettings  # noqa: E402
from copilot_data.db import connect  # noqa: E402
from copilot_data.store import Store  # noqa: E402
from copilot_shared.contract import check_intervals, iso  # noqa: E402


def sync(store: Store, index: TemporalIndex, max_tokens: int = 350, min_tokens: int = 40) -> dict:
    versions = store.versions()
    problems = check_intervals(versions)
    if problems:
        raise SystemExit("refusing to sync invalid intervals:\n  " + "\n  ".join(problems[:20]))
    indexed = index.version_state()
    wanted = {v.version_id: v for v in versions}
    to_add = [v for vid, v in wanted.items() if vid not in indexed or indexed[vid] != iso(v.valid_to)]
    to_remove = [vid for vid in indexed if vid not in wanted]
    for vid in to_remove:
        index.retire_version(vid)
    chunks = index.add_versions(to_add, max_tokens, min_tokens) if to_add else 0
    cs, ce = store.coverage()
    if cs and ce:
        index.set_coverage(cs, ce)
    return {"added_or_updated": len(to_add), "removed": len(to_remove), "chunks_written": chunks,
            "coverage": [iso(cs), iso(ce)], "index": index.stats()}


def main() -> None:
    from copilot_shared.envfile import load_dotenv
    load_dotenv()          # reads ./.env, so no manual exporting (works on Windows)
    ds, s = DataSettings(), Settings()
    store = Store(connect(ds.db_url))
    store.init_schema()
    index = TemporalIndex(s.index_path, make_embedder(s))
    print(json.dumps(sync(store, index, s.chunk_max_tokens, s.chunk_min_tokens), indent=2))


if __name__ == "__main__":
    main()
