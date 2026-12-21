"""
Central configuration, read from environment variables.

Keeping every tunable in one place means the evaluation harness can run the
"before" and "after" of the deliberate improvement by changing settings only,
not code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# Default OpenAI-compatible endpoints. All four accept the same
# POST {base_url}/chat/completions request, so switching provider is a
# configuration change, not a code change.
PROVIDER_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://localhost:11434/v1",
}


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass
class Settings:
    # ---- storage -----------------------------------------------------------
    index_path: str = field(default_factory=lambda: _env("COPILOT_INDEX_PATH", "data/index.sqlite"))
    query_log_path: str = field(default_factory=lambda: _env("COPILOT_QUERY_LOG", "data/query_log.jsonl"))

    # ---- LLM (chat) --------------------------------------------------------
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "openai"))
    llm_base_url: str | None = field(default_factory=lambda: _env("LLM_BASE_URL"))
    llm_api_key: str | None = field(default_factory=lambda: _env("LLM_API_KEY"))
    llm_model: str | None = field(default_factory=lambda: _env("LLM_MODEL"))
    llm_timeout_s: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT_S", "60")))

    # ---- embeddings --------------------------------------------------------
    # "hashing" (no dependency, for tests), "sentence-transformers" (free, local),
    # or "openai-compatible" (remote API).
    embedder: str = field(default_factory=lambda: _env("EMBEDDER", "hashing"))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"))
    embedding_base_url: str | None = field(default_factory=lambda: _env("EMBEDDING_BASE_URL"))
    embedding_api_key: str | None = field(default_factory=lambda: _env("EMBEDDING_API_KEY"))
    # Smaller vectors = smaller index file. Gemini embeddings accept a `dimensions` value (e.g. 768).
    # Unset = the model's default size.
    embedding_dimensions: int | None = field(
        default_factory=lambda: int(_env("EMBEDDING_DIMENSIONS")) if _env("EMBEDDING_DIMENSIONS") else None)
    # Texts per request, and minimum seconds between requests (free tiers limit requests per minute).
    embedding_batch_size: int = field(default_factory=lambda: int(_env("EMBEDDING_BATCH_SIZE", "32")))
    embedding_min_interval_s: float = field(default_factory=lambda: float(_env("EMBEDDING_MIN_INTERVAL_S", "0.7")))

    # ---- chunking ----------------------------------------------------------
    chunk_max_tokens: int = field(default_factory=lambda: int(_env("CHUNK_MAX_TOKENS", "350")))
    chunk_min_tokens: int = field(default_factory=lambda: int(_env("CHUNK_MIN_TOKENS", "40")))

    # ---- retrieval ---------------------------------------------------------
    # "hybrid" | "dense" | "bm25"
    retrieval_mode: str = field(default_factory=lambda: _env("RETRIEVAL_MODE", "hybrid"))
    top_k: int = field(default_factory=lambda: int(_env("TOP_K", "6")))
    rrf_k: int = field(default_factory=lambda: int(_env("RRF_K", "60")))
    max_chunks_per_section: int = field(default_factory=lambda: int(_env("MAX_CHUNKS_PER_SECTION", "2")))
    follow_cross_references: bool = field(default_factory=lambda: _env("FOLLOW_XREFS", "true").lower() == "true")
    max_xref_hops: int = field(default_factory=lambda: int(_env("MAX_XREF_HOPS", "2")))

    # ---- abstention --------------------------------------------------------
    min_dense_score: float = field(default_factory=lambda: float(_env("MIN_DENSE_SCORE", "0.20")))
    min_bm25_score: float = field(default_factory=lambda: float(_env("MIN_BM25_SCORE", "0.5")))

    # ---- generation --------------------------------------------------------
    use_llm_decomposition: bool = field(default_factory=lambda: _env("LLM_DECOMPOSITION", "true").lower() == "true")
    generation_retries: int = field(default_factory=lambda: int(_env("GENERATION_RETRIES", "1")))

    def resolved_llm_base_url(self) -> str:
        if self.llm_base_url:
            return self.llm_base_url.rstrip("/")
        try:
            return PROVIDER_BASE_URLS[self.llm_provider]
        except KeyError as exc:
            raise ValueError(
                f"Unknown LLM_PROVIDER '{self.llm_provider}'. "
                f"Use one of {sorted(PROVIDER_BASE_URLS)} or set LLM_BASE_URL."
            ) from exc
