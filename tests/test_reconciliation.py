"""Reconciliation tests: duplicate detection and scalar/collection result reconciliation."""

from __future__ import annotations

from services.rag.extraction.schemas import CollectionItemLLMResult, ScalarLLMResult
from services.rag.reconciliation.duplicate_detector import deduplicate_items
from services.rag.reconciliation.result_reconciler import reconcile_collection_field, reconcile_scalar_result


def test_duplicate_detector_flags_the_spec_worked_example_for_review():
    # From LLM-Finetuning-01.md section 24's own worked example of "may be duplicates".
    items = [
        CollectionItemLLMResult(value="Cybersecurity approval may delay UAT", confidence=0.88, extraction_type="explicit"),
        CollectionItemLLMResult(value="Delay in cybersecurity approval", confidence=0.81, extraction_type="explicit"),
    ]
    deduped = deduplicate_items(items)
    assert len(deduped) == 2  # not silently merged...
    assert any(item.requires_review for item in deduped)  # ...but flagged


def test_duplicate_detector_merges_near_identical_text():
    items = [
        CollectionItemLLMResult(value="Cybersecurity approval may delay UAT", confidence=0.88, extraction_type="explicit"),
        CollectionItemLLMResult(value="Cyber approval may delay UAT", confidence=0.7, extraction_type="explicit"),
    ]
    deduped = deduplicate_items(items)
    assert len(deduped) == 1
    assert deduped[0].possible_duplicate is True
    assert deduped[0].confidence == 0.88  # keeps the higher confidence


def test_duplicate_detector_leaves_materially_different_items_alone():
    items = [
        CollectionItemLLMResult(value="Cybersecurity approval may delay UAT", confidence=0.88, extraction_type="explicit"),
        CollectionItemLLMResult(value="Data quality issues in migration", confidence=0.4, extraction_type="inferred"),
    ]
    deduped = deduplicate_items(items)
    assert len(deduped) == 2
    assert not any(item.possible_duplicate or item.requires_review for item in deduped)


def test_reconcile_scalar_result_low_confidence_requires_review():
    result = ScalarLLMResult(field_key="x", value="v", confidence=0.3, extraction_type="explicit")
    merged = reconcile_scalar_result(result)
    assert merged.manual_review_required is True


def test_reconcile_scalar_result_negative_status_requires_review():
    result = ScalarLLMResult(field_key="x", value="v", confidence=0.9, extraction_type="explicit", value_status="rejected")
    merged = reconcile_scalar_result(result)
    assert merged.manual_review_required is True


def test_reconcile_scalar_result_preserves_location_and_page_number():
    result = ScalarLLMResult(
        field_key="planned_end_date",
        value="2026-12-15",
        confidence=0.9,
        extraction_type="explicit",
        sources=[{"document": "schedule.pdf", "location": "page 4", "source_text": "Completion: 15 Dec 2026"}],
    )
    merged = reconcile_scalar_result(result)
    assert merged.source.page_number == 4
    assert merged.source.location == "page 4"


def test_reconcile_scalar_result_conflict_when_alternatives_present():
    result = ScalarLLMResult(
        field_key="x",
        value="v",
        confidence=0.9,
        extraction_type="explicit",
        alternative_values=[{"value": "other", "source": "doc.pdf"}],
    )
    merged = reconcile_scalar_result(result)
    assert merged.conflict is True
    assert len(merged.alternate_values) == 1


def test_reconcile_collection_field_empty_items():
    merged = reconcile_collection_field("risks", [])
    assert merged.selected_value == []
    assert merged.manual_review_required is False
