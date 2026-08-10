"""Document-type based ranking boost, per extraction-group / section name.

A weak signal only (spec section 18): never an absolute filter, just a
score contribution alongside semantic + lexical scores. Sections without an
explicit entry get no boost (score 0), which is fine since this signal is
optional by design - relevant information can appear in any document.
"""

from __future__ import annotations

_SECTION_TYPE_BOOSTS: dict[str, set[str]] = {
    "commercial": {"contract", "statement_of_work", "commercial"},
    "project_schedule": {"schedule", "project_charter", "weekly_status"},
    "schedule": {"schedule", "project_charter", "weekly_status"},
    "project_status": {"weekly_status", "governance_report", "meeting_minutes"},
    "raido_registers": {"risk_register", "issue_register", "weekly_status"},
    "governance": {"governance_report", "meeting_minutes"},
    "stakeholders": {"project_charter", "governance_report"},
    "measurement": {"weekly_status", "governance_report"},
}


def metadata_score(section: str, document_type: str) -> float:
    boosted_types = _SECTION_TYPE_BOOSTS.get(section.lower())
    if not boosted_types:
        return 0.0
    return 1.0 if document_type in boosted_types else 0.0
