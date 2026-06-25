"""
Page Evidence & Rule Engine (Role B).

Extracts structured evidence from a URL without calling any LLM.
All outputs are facts derived from scraping and parsing only.
"""

from app.page_evidence.evidence_builder import EvidenceBuilder
from app.page_evidence.schemas import PageEvidencePack

__all__ = ["EvidenceBuilder", "PageEvidencePack"]
