"""
Federal Register API client (no key required) — the amendment narrative.

GET https://www.federalregister.gov/api/v1/documents.json
    ?conditions[agencies][]=consumer-financial-protection-bureau
    &conditions[type][]=RULE
    &conditions[cfr][title]=12&conditions[cfr][part]=1026
    &fields[]=document_number&fields[]=citation&...
    &per_page=100&order=oldest
Response: {"count", "total_pages", "next_page_url", "results": [...]}.
We follow next_page_url until it is empty. Note the casing trap: the filter
takes "RULE" while documents come back with "type": "Rule".
"""
from __future__ import annotations

import time
from typing import Any, Iterator

import requests

from .config import DataSettings

FIELDS = ["document_number", "citation", "title", "type", "action", "publication_date", "effective_on",
          "html_url", "cfr_references", "abstract"]


class FederalRegisterError(RuntimeError):
    pass


class FederalRegisterClient:
    def __init__(self, settings: DataSettings | None = None, session: requests.Session | None = None):
        self.s = settings or DataSettings()
        self.base = self.s.fr_base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": self.s.user_agent, "Accept-Encoding": "gzip, deflate"})

    def _get_json(self, url: str, params: list[tuple[str, Any]] | None = None, max_attempts: int = 4) -> dict[str, Any]:
        delay = 2.0
        for _ in range(max_attempts):
            try:
                r = self.session.get(url, params=params, timeout=self.s.http_timeout_s)
            except (requests.Timeout, requests.ConnectionError):
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(float(r.headers.get("Retry-After", delay)), 60))
                delay *= 2
                continue
            if r.status_code >= 400:
                raise FederalRegisterError(f"HTTP {r.status_code} from {r.url}: {r.text[:300]}")
            return r.json()
        raise FederalRegisterError(f"Federal Register request failed after {max_attempts} attempts: {url}")

    def rules_for_part(self, title: int, part: str, per_page: int = 100, max_pages: int = 50) -> Iterator[dict[str, Any]]:
        params: list[tuple[str, Any]] = [
            ("conditions[agencies][]", self.s.fr_agency),
            ("conditions[type][]", "RULE"),
            ("conditions[cfr][title]", title),
            ("conditions[cfr][part]", part),
            ("per_page", per_page),
            ("order", "oldest"),
        ] + [("fields[]", f) for f in FIELDS]
        url: str | None = f"{self.base}/documents.json"
        pages = 0
        while url and pages < max_pages:
            data = self._get_json(url, params if pages == 0 else None)   # next_page_url already carries the query
            for doc in data.get("results", []):
                yield doc
            url = data.get("next_page_url")
            pages += 1
