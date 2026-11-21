"""
Amendment-chain linking: which Federal Register rule created each section version.

For every version whose valid_from came from an amendment date (or a snapshot),
we look for CFPB rules affecting the same part and pick the best evidence:

  1. "cita+effective"  the rule's citation ("88 FR 12345") appears in the section's
                       own history line (CITA) AND its effective_on == valid_from
  2. "effective_exact" effective_on == valid_from
  3. "cita"            the citation appears in the section's history line and the rule
                       took effect within the link window before valid_from
  4. "effective_near"  effective_on within +/- link_window_days of valid_from

The version's fr_citations (the shared-contract field Brian indexes) are set
from the links found. Versions starting at coverage_start are not linked:
nothing in our window changed them.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from copilot_shared.contract import to_date

from .store import Store


def link_part(store: Store, part: str, window_days: int = 7) -> dict[str, int]:
    docs = [d for d in store.fr_documents_for_part(part) if str(d.get("type") or "").lower() == "rule"]
    store.clear_links(part)
    stats = {"versions": 0, "linked": 0, "unlinked": 0}
    window = timedelta(days=window_days)
    for row in store.version_rows(part):
        if row["from_source"] == "coverage_start":
            store.set_version_citations(row["version_id"], [])
            continue
        stats["versions"] += 1
        vf: date = to_date(row["valid_from"])
        cita = set(json.loads(store.section_text(row["text_sha256"])["cita_json"]))
        picked: list[tuple[dict, str]] = []
        for d in docs:
            eff = to_date(d["effective_on"]) if d.get("effective_on") else None
            in_cita = bool(d.get("citation")) and d["citation"] in cita
            if eff == vf and in_cita:
                picked.append((d, "cita+effective"))
            elif eff == vf:
                picked.append((d, "effective_exact"))
            elif in_cita and eff is not None and vf - window <= eff <= vf:
                picked.append((d, "cita"))
        if not picked:
            near = [d for d in docs if d.get("effective_on") and abs(to_date(d["effective_on"]) - vf) <= window]
            picked = [(d, "effective_near") for d in near]
        rank = {"cita+effective": 0, "effective_exact": 1, "cita": 2, "effective_near": 3}
        best_rank = min((rank[m] for _, m in picked), default=None)
        chosen = [(d, m) for d, m in picked if rank[m] == best_rank]
        for d, m in chosen:
            store.link_amendment(row["version_id"], d["document_number"], m)
        store.set_version_citations(row["version_id"], [d["citation"] for d, _ in chosen if d.get("citation")])
        stats["linked" if chosen else "unlinked"] += 1
    return stats
