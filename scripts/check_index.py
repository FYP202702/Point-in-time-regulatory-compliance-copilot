r"""
Is the finished index complete and healthy?  (free: no API call, changes nothing)

    .\.venv\Scripts\python.exe scripts\check_index.py

Compares data\index.sqlite with the export file chunk by chunk and prints PASS / FAIL per check.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.chunking import chunk_section  # noqa: E402
from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.embeddings import make_embedder  # noqa: E402
from copilot_ai.index import TemporalIndex  # noqa: E402
from copilot_shared.contract import EXPORT_JSONL, SectionVersion  # noqa: E402
from copilot_shared.envfile import load_dotenv  # noqa: E402

bad = 0


def check(ok: bool, label: str, detail: str = "") -> None:
    global bad
    bad += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"   ({detail})" if detail else ""))


def main() -> int:
    load_dotenv()
    s = Settings()
    if not Path(s.index_path).exists():
        print(f"FAIL  index file not found: {s.index_path}")
        return 1
    lines = Path(EXPORT_JSONL).read_text(encoding="utf-8").splitlines()
    versions = [SectionVersion.from_dict(json.loads(x)) for x in lines if x.strip()]
    expected: dict[str, str] = {}               # chunk_id -> text hash
    for sv in versions:
        for c in chunk_section(sv, s.chunk_max_tokens, s.chunk_min_tokens):
            expected[c.chunk_id] = hashlib.sha256(c.text.encode("utf-8")).hexdigest()

    db = sqlite3.connect(s.index_path)
    rows = db.execute("SELECT chunk_id, version_id, text_hash, length(embedding) FROM chunks").fetchall()
    have = {r[0]: r for r in rows}
    print(f"index file: {s.index_path}  ({Path(s.index_path).stat().st_size / 1e6:.1f} MB)\n")
    check(len(have) == len(expected), "every chunk of the export is in the index", f"{len(have)} in index, {len(expected)} expected")
    missing = [c for c in expected if c not in have]
    extra = [c for c in have if c not in expected]
    check(not missing, "no chunk is missing", f"{len(missing)} missing")
    check(not extra, "no chunk is left over from an old export", f"{len(extra)} extra")
    check(all(have[c][2] == h for c, h in expected.items() if c in have), "stored text matches the export (same hash)")
    n_versions = len({r[1] for r in rows})
    check(n_versions == len(versions), "every section version has chunks", f"{n_versions}/{len(versions)}")
    dim = s.embedding_dimensions or 0
    sizes = {r[3] for r in rows}
    check(len(sizes) == 1 and (not dim or sizes == {dim * 4}), "all vectors have the same size", f"byte sizes found: {sorted(sizes)[:3]}")
    try:
        left = db.execute("SELECT COUNT(*) FROM vec_cache").fetchone()[0]
    except sqlite3.Error:
        left = 0
    print(f"info  safety copy rows still stored: {left} (cleared automatically after a complete build)")
    db.close()

    idx = TemporalIndex(s.index_path, make_embedder(s))      # does not call the API
    st = idx.stats()
    check(st["coverage_start"] is not None and st["coverage_end"] is not None, "coverage dates stored",
          f"{st['coverage_start']} to {st['coverage_end']}")
    print(f"info  embedder in the index: {st['embedder']}")
    print("\nIn-force chunks per date (the date filter):")
    for d in ("2021-01-01", "2022-06-15", "2024-03-01", "2024-06-01", "2026-09-01"):
        n = len(idx.pool_at(date.fromisoformat(d)).chunks)
        check(n > 0, f"chunks in force on {d}", str(n))
    print("\nALL CHECKS PASSED" if bad == 0 else f"\n{bad} CHECK(S) FAILED: send this output to Claude")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
