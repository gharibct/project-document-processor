"""Post-extraction validation tests: placeholder rejection and application-side confidence."""

from __future__ import annotations

from models.extraction_models import MergedField, SourceRef
from services.rag.validation.result_validator import (
    compute_application_confidence,
    is_placeholder_value,
    validate_merged_field,
)


def _field(**overrides) -> MergedField:
    defaults = dict(
        field_key="x",
        selected_value="real value",
        confidence=0.9,
        conflict=False,
        manual_review_required=False,
        selection_reason="reason",
        source=SourceRef(document_name="doc", page_number=1, source_text="text"),
    )
    defaults.update(overrides)
    return MergedField(**defaults)


def test_is_placeholder_value_variants():
    assert is_placeholder_value(None)
    assert is_placeholder_value("-")
    assert is_placeholder_value("N/A")
    assert is_placeholder_value("  n/a  ")
    assert not is_placeholder_value("Falcon Migration")
    assert not is_placeholder_value(0)  # a real numeric zero is not a placeholder


def test_validate_merged_field_flags_placeholder_scalar():
    field = _field(selected_value="N/A")
    validated = validate_merged_field(field)
    assert validated.manual_review_required is True


def test_validate_merged_field_leaves_real_value_untouched():
    field = _field(selected_value="Falcon Migration")
    validated = validate_merged_field(field)
    assert validated.manual_review_required is False


def test_validate_merged_field_skips_collection_values():
    field = _field(selected_value=[{"value": "risk one"}])
    validated = validate_merged_field(field)
    assert validated.manual_review_required is False


def test_application_confidence_boosted_by_multiple_agreeing_sources():
    field = _field(confidence=0.8, conflict=False)
    score = compute_application_confidence(field, source_count=3)
    assert score > 0.8


def test_application_confidence_penalized_by_conflict_and_review():
    field = _field(confidence=0.8, conflict=True, manual_review_required=True)
    score = compute_application_confidence(field, source_count=2)
    assert score < 0.8
