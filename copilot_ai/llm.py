"""
A minimal client for any OpenAI-compatible chat endpoint.

One HTTP call, written out by hand with `requests`, so there is no SDK magic to
explain and the same code talks to:
    OpenAI (ChatGPT models)   LLM_PROVIDER=openai
    Google Gemini             LLM_PROVIDER=gemini   (has a free tier)
    Groq (open models)        LLM_PROVIDER=groq     (has a free tier)
    Ollama (local, offline)   LLM_PROVIDER=ollama   (free, runs on your machine)

We always ask for JSON (response_format = json_object) and temperature 0, so
outputs are machine-checkable and as repeatable as the provider allows.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Protocol

import requests

from .config import Settings


class LLMError(RuntimeError):
    pass


class ChatModel(Protocol):
    name: str

    def complete_json(self, system: str, user: str) -> dict[str, Any]: ...


def parse_json_loose(text: str) -> dict[str, Any]:
    """Models sometimes wrap JSON in ```json fences or add a sentence. Recover the object."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMError(f"Model did not return JSON: {text[:200]!r}")
        try:
            obj = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"Model returned malformed JSON: {text[:200]!r}") from exc
    if not isinstance(obj, dict):
        raise LLMError("Model returned JSON that is not an object")
    return obj


class OpenAICompatibleChat:
    def __init__(self, settings: Settings):
        if not settings.llm_model:
            raise LLMError("LLM_MODEL is not set (e.g. the model name your provider lists).")
        self.base_url = settings.resolved_llm_base_url()
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model
        self.timeout = settings.llm_timeout_s
        self.name = f"{settings.llm_provider}:{self.model}"

    def complete_json(self, system: str, user: str, max_attempts: int = 4) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        delay = 2.0
        last: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                r = requests.post(f"{self.base_url}/chat/completions", json=payload, headers=headers, timeout=self.timeout)
                if r.status_code in (429, 500, 502, 503, 504):
                    # Free tiers rate-limit: back off and retry (respect Retry-After when given).
                    wait = float(r.headers.get("Retry-After", delay))
                    last = LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
                    time.sleep(min(wait, 30))
                    delay *= 2
                    continue
                if r.status_code >= 400:
                    raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
                content = r.json()["choices"][0]["message"]["content"]
                return parse_json_loose(content)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last = exc
                time.sleep(delay)
                delay *= 2
        raise LLMError(f"LLM call failed after {max_attempts} attempts: {last}")


class ScriptedChat:
    """
    Test double. `responder(system, user) -> dict` decides the reply, so tests
    can check how the pipeline reacts to good, bad and malicious model output
    without network calls or API costs.
    """

    def __init__(self, responder: Callable[[str, str], dict[str, Any]], name: str = "scripted"):
        self.responder = responder
        self.name = name
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, system: str, user: str) -> dict[str, Any]:
        self.calls.append((system, user))
        return self.responder(system, user)


def make_chat_model(settings: Settings) -> ChatModel:
    return OpenAICompatibleChat(settings)
