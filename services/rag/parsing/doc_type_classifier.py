"""Lightweight document-type classification from filename + a text sample. No LLM call."""

from __future__ import annotations

DOCUMENT_TYPES = [
    "project_charter",
    "contract",
    "statement_of_work",
    "schedule",
    "commercial",
    "risk_register",
    "issue_register",
    "weekly_status",
    "meeting_minutes",
    "transcript",
    "resource_plan",
    "governance_report",
    "unknown",
]

# Ordered by specificity - the first matching type wins.
_KEYWORDS: list[tuple[str, list[str]]] = [
    ("transcript", ["transcript", "recording"]),
    ("meeting_minutes", ["meeting minutes", "mom", "minutes of meeting"]),
    ("weekly_status", ["weekly status", "status report", "progress report"]),
    ("risk_register", ["risk register", "raid log", "risk log"]),
    ("issue_register", ["issue register", "issue log"]),
    ("resource_plan", ["resource plan", "staffing plan", "resource allocation"]),
    ("governance_report", ["governance report", "steering committee", "governance"]),
    ("statement_of_work", ["statement of work", "sow"]),
    ("contract", ["contract", "agreement", "purchase order", "po number"]),
    ("commercial", ["commercial", "invoice", "order acknowledgement", "pricing"]),
    ("schedule", ["schedule", "gantt", "milestone plan", "project plan"]),
    ("project_charter", ["project charter", "charter"]),
]


def classify_document_type(filename: str, sample_text: str) -> str:
    haystack = f"{filename} {sample_text[:2000]}".lower()
    for doc_type, keywords in _KEYWORDS:
        if any(keyword in haystack for keyword in keywords):
            return doc_type
    return "unknown"
