"""
copilot_data — Data & Temporal lane of the Point-in-Time Regulatory Compliance Copilot.

Owner: Rami.
Responsibilities (from the team plan):
  * eCFR Versioner + Federal Register ingestion (with the gzip / HTTP 406 quirk)
  * parsing eCFR XML into clean sections with full paths
  * the section-version model: each distinct text stored once, with
    valid_from / valid_to taken from the eCFR amendment dates
  * amendment-chain linking (which Federal Register rule created each version)
  * diff engine, snapshot manager (fetch / store / retire), change alerts

Downstream: Brian's copilot_ai reads the exported SectionVersion records;
Tony's backend calls the snapshot manager, diff engine and alerts.
Shared names and formats come from copilot_shared.contract.
"""

__version__ = "0.1.0"
