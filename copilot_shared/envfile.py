"""
Tiny .env loader, so nobody has to export variables by hand (the `set -a && . ./.env` trick
does not exist in Windows PowerShell).

    from copilot_shared.envfile import load_dotenv
    load_dotenv()          # reads ./.env if it exists

Rules: KEY=VALUE per line, `#` comments, optional quotes, optional leading `export `.
Variables already set in the real environment WIN over the file, so
`$env:COPILOT_DB_URL="..."` in PowerShell still overrides .env for one session.
"""
from __future__ import annotations

import os
from pathlib import Path


def parse_dotenv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip().lstrip("﻿")          # Windows editors may add a BOM
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if value[:1] in ("'", '"') and value[-1:] == value[:1] and len(value) >= 2:
            value = value[1:-1]
        elif " #" in value:                           # inline comment on an unquoted value
            value = value.split(" #", 1)[0].rstrip()
        if key:
            out[key] = value
    return out


def load_dotenv(path: str | os.PathLike = ".env") -> list[str]:
    """Load `path` into os.environ without overriding existing variables. Returns the keys it set."""
    p = Path(path)
    if not p.is_file():
        return []
    set_keys = []
    for k, v in parse_dotenv(p.read_text(encoding="utf-8-sig")).items():
        if os.environ.get(k) in (None, ""):
            os.environ[k] = v
            set_keys.append(k)
    return set_keys
