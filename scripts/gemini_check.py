r"""
Check the Gemini settings BEFORE building the index (one small call each, no index needed):

    .\.venv\Scripts\python.exe scripts\gemini_check.py

It tests (1) the chat model returns JSON, (2) the embedding model returns a vector of the
size you asked for. Reads .env (LLM_PROVIDER, LLM_API_KEY, LLM_MODEL, EMBEDDER, EMBEDDING_*).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot_ai.config import Settings  # noqa: E402
from copilot_ai.embeddings import make_embedder  # noqa: E402
from copilot_ai.llm import make_chat_model  # noqa: E402
from copilot_shared.envfile import load_dotenv  # noqa: E402


def main() -> int:
    load_dotenv()
    s = Settings()
    print(f"provider={s.llm_provider}  chat model={s.llm_model}  embedder={s.embedder}  "
          f"embedding model={s.embedding_model}  dimensions={s.embedding_dimensions}")
    if not s.llm_api_key:
        print("LLM_API_KEY is empty: put your Google AI Studio key in .env")
        return 1
    ok = True
    try:
        out = make_chat_model(s).complete_json('Reply with a JSON object only.', 'Return {"ok": true, "word": "hello"}')
        print("1) chat model OK:", out)
    except Exception as exc:  # show the provider's own message
        ok = False
        print("1) chat model FAILED:", exc)
    try:
        emb = make_embedder(s)
        vec = emb.embed(["interest rate disclosure"])
        print(f"2) embedding model OK: {emb.name}, vector size {vec.shape[1]}")
    except Exception as exc:
        ok = False
        print("2) embedding model FAILED:", exc)
    print("ALL GOOD" if ok else "Fix the failing line above, then run this again.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
