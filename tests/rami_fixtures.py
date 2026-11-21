"""
Offline stand-ins for the eCFR and Federal Register APIs, for Rami's tests.

The eCFR XML is GENERATED from the same synthetic Part 9001 that Brian's tests
use (tests/fixtures/synthetic_sections.json). That makes the strongest shared
test possible: Rami's pipeline (XML -> parse -> versions) must reproduce
Brian's fixture exactly — same version ids, intervals, headings, paths, text.

Part 9001 is FICTITIOUS. Never show it to users or put it in the evaluation set.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from copilot_shared.contract import SectionVersion

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_sections.json"
SNAPSHOT_DATES = [date(2020, 1, 1), date(2021, 6, 1), date(2022, 9, 1), date(2023, 6, 1), date(2024, 9, 1), date(2026, 9, 1)]
REMOVALS = {"9001.7": date(2024, 1, 1)}

# Invented Federal Register citations per version (realistic shape, fictitious documents).
CITATIONS = {
    "9001.4@2022-07-01": ("2022-11111", "87 FR 200"),
    "9001.4@2024-07-01": ("2024-22222", "89 FR 500"),
    "9001.5@2023-01-01": ("2022-33333", "87 FR 900"),
    "9001.7@2021-03-15": ("2021-44444", "86 FR 400"),
}
REMOVAL_DOC = ("2023-55555", "88 FR 600", date(2024, 1, 1))
BASE_CITE = "85 FR 100"


def brian_versions() -> list[SectionVersion]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [SectionVersion.from_dict(v) for v in data["versions"]]


def xml_at(on: date) -> bytes:
    """eCFR-style XML for Part 9001 as it stood on `on`."""
    live = [v for v in brian_versions() if v.in_force_on(on)]
    by_sub: dict[str, list[SectionVersion]] = {}
    for v in live:
        by_sub.setdefault(v.path[3].replace("Subpart ", ""), []).append(v)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<DIV5 N="9001" TYPE="PART"><HEAD>PART 9001—EXAMPLE LENDING RULE (FICTITIOUS)</HEAD>',
           '<AUTH><HED>Authority:</HED><PSPACE>12 U.S.C. 0000.</PSPACE></AUTH>']
    for sub in sorted(by_sub):
        out.append(f'<DIV6 N="{sub}" TYPE="SUBPART"><HEAD>Subpart {sub}—General</HEAD>')
        for v in sorted(by_sub[sub], key=lambda x: x.section_id):
            out.append(f'<DIV8 N="{v.section_id}" TYPE="SECTION"><HEAD>{escape(v.heading)}</HEAD>')
            for line in v.text.split("\n"):
                out.append(f"<P>{escape(line)}</P>")
            cites = [BASE_CITE] + ([CITATIONS[v.version_id][1]] if v.version_id in CITATIONS else [])
            out.append(f"<CITA>[{', as amended at '.join(cites)}]</CITA></DIV8>")
        out.append("</DIV6>")
    out.append("</DIV5>")
    return "\n".join(out).encode("utf-8")


def version_records() -> list[dict]:
    """What eCFR /versions returns for the part: one record per section per amendment."""
    recs = []
    for v in brian_versions():
        recs.append({"identifier": v.section_id, "amendment_date": v.valid_from.isoformat(),
                     "issue_date": v.valid_from.isoformat(), "part": "9001", "type": "section",
                     "substantive": True, "removed": False, "name": v.heading})
    for sid, d in REMOVALS.items():
        recs.append({"identifier": sid, "amendment_date": d.isoformat(), "issue_date": d.isoformat(), "part": "9001",
                     "type": "section", "substantive": True, "removed": True, "name": f"§ {sid} [Removed]"})
    return recs


def fr_documents() -> list[dict]:
    docs = [{"document_number": "2019-00001", "citation": BASE_CITE, "title": "Example Lending Rule (fictitious)",
             "type": "Rule", "action": "Final rule.", "publication_date": "2019-10-01", "effective_on": "2020-01-01",
             "html_url": "https://example.invalid/2019-00001", "cfr_references": [{"title": 12, "part": 9001}]}]
    for vid, (num, cite) in CITATIONS.items():
        eff = vid.split("@")[1]
        docs.append({"document_number": num, "citation": cite, "title": f"Amendment creating {vid} (fictitious)",
                     "type": "Rule", "action": "Final rule.", "publication_date": eff, "effective_on": eff,
                     "html_url": f"https://example.invalid/{num}", "cfr_references": [{"title": 12, "part": 9001}]})
    num, cite, eff = REMOVAL_DOC
    docs.append({"document_number": num, "citation": cite, "title": "Removal of § 9001.7 (fictitious)", "type": "Rule",
                 "action": "Final rule.", "publication_date": "2023-10-01", "effective_on": eff.isoformat(),
                 "html_url": f"https://example.invalid/{num}", "cfr_references": [{"title": 12, "part": 9001}]})
    docs.append({"document_number": "2024-99999", "citation": "89 FR 999", "title": "Unrelated proposed rule",
                 "type": "Proposed Rule", "effective_on": None, "cfr_references": [{"title": 12, "part": 9001}]})
    return docs


class FakeEcfr:
    """Same methods as copilot_data.ecfr_client.EcfrClient, no network."""

    def __init__(self, records: list[dict] | None = None):
        self.records = version_records() if records is None else records
        self.calls: list[tuple] = []

    def versions(self, title: int, part: str) -> list[dict]:
        self.calls.append(("versions", title, part))
        return self.records

    def full_xml(self, on: date, title: int, part: str) -> tuple[bytes, str]:
        self.calls.append(("full", on, part))
        return xml_at(on), f"https://www.ecfr.gov/api/versioner/v1/full/{on}/title-{title}.xml?part={part}"

    def up_to_date_as_of(self, title: int) -> date:
        return date(2026, 9, 1)

    def title_info(self, title: int) -> dict:
        return {"number": title, "up_to_date_as_of": "2026-09-01"}


class FakeFR:
    def rules_for_part(self, title: int, part: str):
        yield from fr_documents()
