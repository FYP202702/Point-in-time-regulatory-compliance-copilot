"""
eCFR Versioner API client.

Endpoints used (base https://www.ecfr.gov/api/versioner/v1):
  GET /titles.json                                   up_to_date_as_of / latest_amended_on per title
  GET /versions/title-{t}.json?part={p}              every amendment date of every section in a part
  GET /full/{YYYY-MM-DD}/title-{t}.xml?part={p}      the part's full XML text as of that date
  GET /structure/{YYYY-MM-DD}/title-{t}.json         the hierarchy without text

The two traps from the brief, handled here:
  * HTTP 406 unless the request sends Accept-Encoding allowing compression.
    We always send "Accept-Encoding: gzip, deflate" (requests then decompresses
    for us) and turn a 406 into an error that says exactly this.
  * govinfo.gov/bulkdata/ECFR is a dead path: this client never uses it.

We ask for one PART at a time (?part=1026), never a whole title: the brief
measured 799 KB for Reg Z against 39 MB for title 12.
"""
from __future__ import annotations

import time
from datetime import date
from typing import Any

import requests

from .config import DataSettings


class EcfrError(RuntimeError):
    pass


class EcfrClient:
    def __init__(self, settings: DataSettings | None = None, session: requests.Session | None = None):
        self.s = settings or DataSettings()
        self.base = self.s.ecfr_base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.update({
            "Accept-Encoding": "gzip, deflate",      # without this: HTTP 406
            "User-Agent": self.s.user_agent,
        })

    # ---------------------------------------------------------------- HTTP
    def _get(self, path: str, params: dict[str, Any] | None = None, max_attempts: int = 4) -> requests.Response:
        url = f"{self.base}/{path.lstrip('/')}"
        delay = 2.0
        last: str = ""
        for _ in range(max_attempts):
            try:
                r = self.session.get(url, params=params, timeout=self.s.http_timeout_s)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last = str(exc)
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code == 406:
                raise EcfrError(
                    f"HTTP 406 from {r.url}: the eCFR API requires a compressed response. "
                    "Send 'Accept-Encoding: gzip' (curl: --compressed).")
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}"
                time.sleep(min(float(r.headers.get("Retry-After", delay)), 60))
                delay *= 2
                continue
            if r.status_code >= 400:
                raise EcfrError(f"HTTP {r.status_code} from {r.url}: {r.text[:300]}")
            return r
        raise EcfrError(f"eCFR request failed after {max_attempts} attempts ({last}): {url}")

    def url_for(self, path: str, params: dict[str, Any] | None = None) -> str:
        req = requests.Request("GET", f"{self.base}/{path.lstrip('/')}", params=params).prepare()
        return req.url or ""

    # ----------------------------------------------------------- endpoints
    def titles(self) -> list[dict[str, Any]]:
        return self._get("titles.json").json()["titles"]

    def title_info(self, title: int) -> dict[str, Any]:
        for t in self.titles():
            if int(t.get("number", -1)) == int(title):
                return t
        raise EcfrError(f"title {title} not found in titles.json")

    def up_to_date_as_of(self, title: int) -> date | None:
        v = self.title_info(title).get("up_to_date_as_of")
        return date.fromisoformat(v) if v else None

    def versions(self, title: int, part: str) -> list[dict[str, Any]]:
        """Raw 'content_versions' records for a part (one per section per amendment)."""
        data = self._get(f"versions/title-{title}.json", {"part": part}).json()
        return list(data.get("content_versions", []))

    def full_xml(self, on: date, title: int, part: str) -> tuple[bytes, str]:
        """The XML of one part as of a date, and the exact URL fetched (stored with the snapshot)."""
        path, params = f"full/{on.isoformat()}/title-{title}.xml", {"part": part}
        r = self._get(path, params)
        return r.content, r.url

    def structure(self, on: date, title: int) -> dict[str, Any]:
        return self._get(f"structure/{on.isoformat()}/title-{title}.json").json()


def normalise_version_records(records: list[dict[str, Any]], part: str) -> list[dict[str, Any]]:
    """
    Turn /versions content_versions records into amendment_dates rows:
      {"section_id", "amendment_date", "issue_date", "removed", "substantive"}
    Only section-level records of this part are kept. The field names follow
    the published API; `date` is accepted as a fallback for `amendment_date`.
    """
    out = []
    for r in records:
        if str(r.get("type", "section")).lower() not in ("section", "appendix"):
            continue
        if str(r.get("part", part)) != str(part):
            continue
        ident = str(r.get("identifier") or "").replace("§", "").strip()
        when = r.get("amendment_date") or r.get("date")
        if not ident or not when:
            continue
        out.append({
            "section_id": ident,
            "amendment_date": str(when)[:10],
            "issue_date": (str(r["issue_date"])[:10] if r.get("issue_date") else None),
            "removed": bool(r.get("removed", False)),
            "substantive": bool(r.get("substantive", True)),
        })
    return out
