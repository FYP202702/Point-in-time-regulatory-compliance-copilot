"""
copilot_shared — the contract between the three lanes.

Everything that crosses a lane boundary is defined ONCE, here:
  * the interval rule                 is_in_force()
  * the section-version record        SectionVersion   (Rami -> Brian)
  * the version id format             version_id_for()
  * the interval sanity check         check_intervals()
  * the diff records                  SectionDiff, PartDiff (Rami -> Tony)
  * the export file locations         EXPORT_JSONL, EXPORT_META
Brian's copilot_ai and Rami's copilot_data both import from this module, so
a shared name or format cannot drift between them.
"""
