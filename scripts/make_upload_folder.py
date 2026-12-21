r"""
Gathers exactly the files of Brian's lane that go to GitHub into ONE clean folder, so you can drag that folder's
contents into GitHub's "Upload files" page without picking files by hand.

    .\.venv\Scripts\python.exe scripts\make_upload_folder.py

Result: a folder called  brian-upload  NEXT TO your project folder (never inside it).
It copies only a fixed list, never .env, data\, .venv, __pycache__ or test files, and it scans every file for
anything that looks like an API key. If it finds one it deletes the folder again and tells you.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT.parent / "brian-upload"

FILES = [
    "README_BRIAN_LANE.md",
    "eval/harness.py",
    "eval/golden_set.jsonl",
    "eval/results/baseline.json",
    "eval/results/improved.json",
    "scripts/ask.py",
    "scripts/brian_selfcheck.py",
    "scripts/build_index.py",
    "scripts/check_index.py",
    "scripts/embed_probe.py",
    "scripts/eval_misses.py",
    "scripts/gemini_check.py",
    "scripts/golden_offline.py",
    "scripts/index_status.py",
    "scripts/make_upload_folder.py",
    "tests/test_embedding_cache_and_api.py",
]
OPTIONAL = ["eval/results/full-llm.json"]          # copied only if it exists (the answer-level run)
FOLDERS = {"copilot_ai": ("*.py", "README.md")}     # whole package, source files only
FORBIDDEN_NAMES = {".env", ".venv", "data", "__pycache__"}
KEY_PATTERNS = [re.compile(r"AIza[0-9A-Za-z_\-]{30,}"), re.compile(r"sk-[A-Za-z0-9]{20,}"),
                re.compile(r"(?i)(api[_-]?key|token|secret)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{24,}")]


def main() -> int:
    if DEST.exists():                                          # an earlier run of this script: start clean
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)

    wanted: list[str] = list(FILES) + [f for f in OPTIONAL if (ROOT / f).exists()]
    for folder, patterns in FOLDERS.items():
        for pat in patterns:
            wanted += sorted(str(p.relative_to(ROOT)).replace("\\", "/") for p in (ROOT / folder).glob(pat))
    missing, copied = [], []
    for rel in dict.fromkeys(wanted):
        src, dst = ROOT / rel, DEST / rel
        if any(part in FORBIDDEN_NAMES for part in Path(rel).parts) or rel.endswith((".pyc", ".sqlite")):
            print(f"STOP: refusing to copy {rel}")
            shutil.rmtree(DEST)
            return 1
        if not src.is_file():
            missing.append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(rel)

    for rel in copied:                                        # secret scan
        text = (DEST / rel).read_text(encoding="utf-8", errors="ignore")
        for pat in KEY_PATTERNS:
            if pat.search(text):
                print(f"STOP: {rel} looks like it contains an API key or secret. Nothing was kept.")
                shutil.rmtree(DEST)
                return 1

    total = 0
    print(f"\nUpload folder ready: {DEST}\n")
    for rel in copied:
        size = (DEST / rel).stat().st_size
        total += size
        print(f"  {rel:<45} {size / 1024:8.1f} KB")
    print(f"\n{len(copied)} files, {total / 1024:.0f} KB in total. No key or secret was found in any of them.")
    if missing:
        print("\nMISSING (not copied, check them): " + ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
