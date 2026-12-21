"""
copilot_ai — Retrieval & AI lane of the Point-in-Time Regulatory Compliance Copilot.

Owner: Brian.
Responsibilities (from the team plan):
  * indexing of section versions (chunking + embeddings + keyword index)
  * hybrid retrieval with an effective-date filter applied BEFORE ranking
  * query decomposition into dated sub-questions (multi-hop)
  * grounded answer generation with citations bound to retrieved spans
  * abstention behaviour
  * evaluation harness (retrieval metrics, temporal leakage, multi-hop steps)

Upstream dependency: Rami's section-version database (see models.SectionVersion).
Downstream consumer: Tony's backend/frontend (see models.Answer.to_dict()).
"""

__version__ = "0.1.0"
