"""Turns the LLM's already-reconciled grouped extraction output into MergedField
objects, reusing the same confidence/status thresholds as the legacy
pipeline's result_merger.py so `manual_review_required` semantics stay
consistent between the legacy and RAG pipelines.
"""

from __future__ import annotations

import re

from models.extraction_models import AlternateValue, MergedField, SourceRef
from services.rag.extraction.schemas import EvidenceSourceRef, ScalarLLMResult
from services.rag.reconciliation.duplicate_detector import DedupedItem
from services.result_merger import LOW_CONFIDENCE_THRESHOLD, NEGATIVE_STATUSES

_PAGE_NUMBER_RE = re.compile(r"page (\d+)", re.IGNORECASE)


def _page_number_from_location(location: str) -> int:
    """Best-effort numeric page number from a location label like "page 4,
    section 'Schedule'" - 0 when the location isn't page-based (sheet,
    heading, transcript timestamp, etc.)."""

    match = _PAGE_NUMBER_RE.search(location)
    return int(match.group(1)) if match else 0


def _source_ref(evidence_source: EvidenceSourceRef | None) -> SourceRef:
    if evidence_source is None:
        return SourceRef(document_name="unknown", page_number=0, source_text="", location=None)
    return SourceRef(
        document_name=evidence_source.document,
        page_number=_page_number_from_location(evidence_source.location),
        source_text=evidence_source.source_text,
        location=evidence_source.location or None,
    )


def reconcile_scalar_result(result: ScalarLLMResult) -> MergedField:
    status = (result.value_status or "").lower()

    manual_review_required = result.requires_review
    reasons: list[str] = []

    if result.confidence < LOW_CONFIDENCE_THRESHOLD:
        manual_review_required = True
        reasons.append(f"Confidence ({result.confidence}) is below threshold.")

    if status in NEGATIVE_STATUSES:
        manual_review_required = True
        reasons.append(f"Selected value status is '{status}'.")

    conflict = len(result.alternative_values) > 0

    source = _source_ref(result.sources[0] if result.sources else None)

    alternates = [
        AlternateValue(
            value=alt.get("value"),
            document_name=alt.get("source", "unknown"),
            page_number=0,
            confidence=result.confidence,
        )
        for alt in result.alternative_values
    ]

    selection_reason = f"Reconciled by the LLM from {len(result.sources)} source(s) across the retrieved evidence."
    if reasons:
        selection_reason += " " + " ".join(reasons)

    return MergedField(
        field_key=result.field_key,
        selected_value=result.value,
        confidence=result.confidence,
        conflict=conflict,
        manual_review_required=manual_review_required,
        selection_reason=selection_reason,
        source=source,
        alternate_values=alternates,
    )


def reconcile_collection_field(field_key: str, items: list[DedupedItem]) -> MergedField:
    if not items:
        return MergedField(
            field_key=field_key,
            selected_value=[],
            confidence=0.0,
            conflict=False,
            manual_review_required=False,
            selection_reason="No supporting evidence found for this collection field.",
            source=_source_ref(None),
            alternate_values=[],
        )

    selected_value = [
        {
            "value": item.value,
            "confidence": item.confidence,
            "sources": [s.model_dump() for s in item.sources],
            "possible_duplicate": item.possible_duplicate,
            "requires_review": item.requires_review,
        }
        for item in items
    ]

    avg_confidence = sum(item.confidence for item in items) / len(items)
    manual_review_required = any(item.confidence < LOW_CONFIDENCE_THRESHOLD or item.requires_review for item in items)
    conflict = any(item.possible_duplicate for item in items)

    source = _source_ref(items[0].sources[0] if items[0].sources else None)

    return MergedField(
        field_key=field_key,
        selected_value=selected_value,
        confidence=round(avg_confidence, 3),
        conflict=conflict,
        manual_review_required=manual_review_required,
        selection_reason=f"Extracted {len(items)} distinct item(s), deduplicated across documents.",
        source=source,
        alternate_values=[],
    )
