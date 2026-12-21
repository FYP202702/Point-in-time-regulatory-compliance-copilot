r"""
Find out what size of embedding request Gemini accepts right now.

    .\.venv\Scripts\python.exe scripts\embed_probe.py

It sends ONE request each with 1, 4, 8, 16 and 32 paragraphs (about 300 words each), waits a few
seconds between them, and stops at the first failure. It prints the HTTP status and Google's full
error text (never the key). It uses a small part of your quota.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

from copilot_ai.config import Settings  # noqa: E402
from copilot_shared.envfile import load_dotenv  # noqa: E402

WORDS = ("creditor consumer account periodic statement disclosure interest finance charge annual percentage "
         "rate amount financed payment schedule late fee penalty safe harbor card issuer billing cycle "
         "dispute error notice written request section regulation amendment effective").split()


def paragraph(i: int, n_words: int = 300) -> str:
    return f"Section 1026.{i}. " + " ".join(WORDS[(i * 7 + k * 3) % len(WORDS)] + (str(k % 10) if k % 5 == 0 else "")
                                           for k in range(n_words))


def main() -> int:
    load_dotenv()
    s = Settings()
    key = s.embedding_api_key or s.llm_api_key
    if not key:
        print("LLM_API_KEY is empty")
        return 1
    base = (s.embedding_base_url or s.resolved_llm_base_url()).rstrip("/")
    print(f"model={s.embedding_model} dimensions={s.embedding_dimensions} batch_size_setting={s.embedding_batch_size}")
    for n in (1, 4, 8, 16, 32):
        texts = [paragraph(i) for i in range(n)]
        words = sum(len(t.split()) for t in texts)
        payload = {"model": s.embedding_model, "input": texts}
        if s.embedding_dimensions:
            payload["dimensions"] = s.embedding_dimensions
        t0 = time.time()
        r = requests.post(f"{base}/embeddings", json=payload,
                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, timeout=90)
        dt = time.time() - t0
        print(f"\n{n:>2} paragraphs (~{words} words): HTTP {r.status_code} in {dt:.1f}s")
        if r.status_code >= 400:
            keep = {k: v for k, v in r.headers.items() if k.lower() in ("retry-after",) or "ratelimit" in k.lower()}
            print("headers:", keep)
            print("body:", r.text[:2500])
            print(f"\nStopped: a request of {n} paragraphs is refused.")
            return 2
        time.sleep(5)
    print("\nAll sizes accepted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
