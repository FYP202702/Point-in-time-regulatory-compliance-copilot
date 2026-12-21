"""
Embedding back-ends behind one small interface.

  HashingEmbedder               no dependency, deterministic, weak semantics.
                                Used by the tests and as an offline fallback.
  SentenceTransformerEmbedder   free and local (recommended default for the
                                project: no API cost, no rate limit, runs on CPU).
  OpenAICompatibleEmbedder      any /embeddings endpoint (OpenAI, Gemini's
                                OpenAI-compatible endpoint, Ollama, ...).

All return L2-normalised float32 vectors, so cosine similarity = dot product.
The embedder's name is stored in the index; querying an index with a different
embedder raises an error instead of silently returning garbage.
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Protocol

import numpy as np
import requests

from .config import Settings


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (m / norms).astype(np.float32)


class HashingEmbedder:
    """Feature hashing of word unigrams + bigrams. Good enough to test plumbing, not for the demo."""

    def __init__(self, dim: int = 512):
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _tokens(self, text: str) -> list[str]:
        words = re.findall(r"[a-z0-9]+", text.lower())
        return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for tok in self._tokens(t):
                h = int.from_bytes(hashlib.md5(tok.encode()).digest()[:8], "little")
                sign = 1.0 if (h >> 63) & 1 else -1.0
                out[i, h % self.dim] += sign
        return _normalise(out)


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self._model = SentenceTransformer(model_name)
        self.dim = int(self._model.get_sentence_embedding_dimension())
        self.name = f"st:{model_name}"

    def embed(self, texts: list[str]) -> np.ndarray:
        vecs = self._model.encode(texts, batch_size=32, show_progress_bar=False, normalize_embeddings=True)
        return np.asarray(vecs, dtype=np.float32)


class QuotaExhausted(RuntimeError):
    """The provider says to come back much later (daily limit). Retrying now only wastes time."""


def _retry_delay_s(resp) -> float | None:
    """Google's 429 body carries RetryInfo.retryDelay such as "58933s"; None when absent."""
    try:
        details = resp.json()["error"]["details"]
    except Exception:
        return None
    for d in details if isinstance(details, list) else []:
        if str(d.get("@type", "")).endswith("RetryInfo"):
            try:
                return float(str(d.get("retryDelay", "")).rstrip("s"))
            except ValueError:
                return None
    return None


class OpenAICompatibleEmbedder:
    """
    Any /embeddings endpoint. Written for Gemini's free tier: it spaces requests out, retries on
    429/5xx (honouring Retry-After), and can ask for smaller vectors with `dimensions`.
    """

    def __init__(self, base_url: str, api_key: str | None, model: str, batch_size: int = 32,
                 timeout_s: float = 60, dimensions: int | None = None, min_interval_s: float = 0.0,
                 max_attempts: int = 6):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.batch_size = max(1, batch_size)
        self.timeout_s = timeout_s
        self.requested_dim = dimensions
        self.min_interval_s = min_interval_s
        self.max_attempts = max_attempts
        # The name goes into the index: an index built with 768-d vectors cannot be queried with 3072-d ones.
        self.name = f"api:{model}" + (f":{dimensions}" if dimensions else "")
        self.dim = dimensions or 0  # learnt on first call when not requested
        self._last_call = 0.0

    def _post(self, batch: list[str]) -> list[list[float]]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload: dict = {"model": self.model, "input": batch}
        if self.requested_dim:
            payload["dimensions"] = self.requested_dim
        delay = 2.0
        last = "no attempt"
        for _ in range(self.max_attempts):
            wait = self.min_interval_s - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
            try:
                r = requests.post(f"{self.base_url}/embeddings", json=payload, headers=headers, timeout=self.timeout_s)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last = str(exc)
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if r.status_code == 429:
                wait_s = _retry_delay_s(r)
                if wait_s is not None and wait_s > 600:
                    raise QuotaExhausted(
                        f"Daily quota reached: the provider asks to retry in about {wait_s / 3600:.1f} hours. "
                        f"Progress is saved. Run the same command again after that. Provider message: {r.text[:600]}")
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}: {r.text[:2000]}"
                try:
                    pause = float(r.headers.get("Retry-After", delay))
                except (TypeError, ValueError):
                    pause = delay
                time.sleep(min(pause, 60))
                delay = min(delay * 2, 60)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Embedding request failed: HTTP {r.status_code}: {r.text[:2000]}")
            data = r.json()["data"]
            # OpenAI includes an "index" per item; Gemini's compatible endpoint may not. Keep the
            # returned order when it is missing (the API returns vectors in the order of the input).
            if all("index" in d for d in data):
                data = sorted(data, key=lambda d: d["index"])
            return [d["embedding"] for d in data]
        raise RuntimeError(f"Embedding request failed after {self.max_attempts} attempts: {last}")

    def embed(self, texts: list[str]) -> np.ndarray:
        rows: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            rows.extend(self._post(texts[i : i + self.batch_size]))
        m = _normalise(np.asarray(rows, dtype=np.float32))
        self.dim = m.shape[1]
        return m


def make_embedder(settings: Settings) -> Embedder:
    if settings.embedder == "hashing":
        return HashingEmbedder()
    if settings.embedder == "sentence-transformers":
        return SentenceTransformerEmbedder(settings.embedding_model)
    if settings.embedder == "openai-compatible":
        base = settings.embedding_base_url or settings.resolved_llm_base_url()
        return OpenAICompatibleEmbedder(
            base, settings.embedding_api_key or settings.llm_api_key, settings.embedding_model,
            batch_size=settings.embedding_batch_size, dimensions=settings.embedding_dimensions,
            min_interval_s=settings.embedding_min_interval_s)
    raise ValueError(f"Unknown EMBEDDER '{settings.embedder}'")
