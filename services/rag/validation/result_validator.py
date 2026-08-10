"""Post-extraction validation: rejects placeholder values, computes an
application-side confidence/review indicator independent of the model's
raw confidence (spec sections 42-43).
"""

from __future__ import annotations

from typing import Any

from models.extraction_models import MergedField

_PLACEHOLDER_VALUES = {"-", "--", "n/a", "na", "none", "null", "tbd", "unknown", ""}


def is_placeholder_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip().lower() in _PLACEHOLDER_VALUES:
        return True
    return False


def validate_merged_field(field: MergedField) -> MergedField:
    """Flags placeholder scalar values for manual review instead of presenting
    them as real extracted data. Collection fields (list-valued) are already
    validated per-item during deduplication/reconciliation."""

    if isinstance(field.selected_value, list):
        return field

    if is_placeholder_value(field.selected_value):
        field.manual_review_required = True
        field.selection_reason = (
            f"{field.selection_reason} Selected value looks like a placeholder and was flagged for review."
        )

    return field


def compute_application_confidence(field: MergedField, source_count: int) -> float:
    """An application-side confidence indicator: source agreement, number of
    supporting sources, and conflict/review status - not just the raw model
    confidence (spec section 43)."""

    score = field.confidence
    if source_count > 1 and not field.conflict:
        score = min(1.0, score + 0.05)
    if field.conflict:
        score = max(0.0, score - 0.15)
    if field.manual_review_required:
        score = max(0.0, score - 0.1)
    return round(score, 3)
