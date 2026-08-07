"""Merges per-chunk field extractions into one selected value per field_key."""

from __future__ import annotations

from collections import defaultdict
from typing import Optional

from models.extraction_models import (
    AlternateValue,
    ChunkExtractionResult,
    ExtractedField,
    FieldConfig,
    MergedField,
    SourceRef,
)

# Higher rank wins. Values without a recognized status are treated as neutral,
# ranked the same as "proposed" so plain factual statements aren't penalized.
STATUS_RANK = {
    "approved": 4,
    "revised": 3,
    "proposed": 2,
    "tentative": 1,
}
DEFAULT_STATUS_RANK = 2
NEGATIVE_STATUSES = {"cancelled", "rejected"}
LOW_CONFIDENCE_THRESHOLD = 0.6

Candidate = tuple[ExtractedField, str, int]  # (field, document_name, page_number)


def _status_rank(field: ExtractedField) -> int:
    status = (field.value_status or "").lower()
    return STATUS_RANK.get(status, DEFAULT_STATUS_RANK)


def _candidate_score(field: ExtractedField) -> tuple:
    explicit_rank = 1 if field.extraction_type == "explicit" else 0
    return (_status_rank(field), explicit_rank, field.confidence)


def merge_field_candidates(field_key: str, candidates: list[Candidate]) -> MergedField:
    """Apply the selection rules from the spec to pick one value for a field.

    Rules (in order): approved > proposed/tentative; revised > older;
    explicit > inferred; higher confidence when otherwise equal.
    Cancelled/rejected values are only used if nothing else is available.
    Alternate values are always retained, never deleted.
    """

    non_negative = [c for c in candidates if (c[0].value_status or "").lower() not in NEGATIVE_STATUSES]
    usable = non_negative if non_negative else candidates

    ranked = sorted(usable, key=lambda c: _candidate_score(c[0]), reverse=True)
    best_candidate = ranked[0]
    best_field, best_doc, best_page = best_candidate

    unique_values = {repr(c[0].value) for c in candidates}
    conflict = len(unique_values) > 1

    reasons: list[str] = []
    manual_review_required = False

    if conflict:
        reasons.append("Multiple differing values were found across documents.")
        if len(ranked) > 1 and _candidate_score(ranked[1][0]) == _candidate_score(best_field):
            manual_review_required = True
            reasons.append("Top candidates are equally ranked.")

    if best_field.confidence < LOW_CONFIDENCE_THRESHOLD:
        manual_review_required = True
        reasons.append(f"Selected value confidence ({best_field.confidence}) is below threshold.")

    best_status = (best_field.value_status or "").lower()
    if best_status in NEGATIVE_STATUSES:
        manual_review_required = True
        reasons.append(f"Only a '{best_status}' value is available.")
    elif not non_negative:
        manual_review_required = True
        reasons.append("All candidate values are cancelled or rejected.")

    status_label = best_status if best_status else "stated"
    selection_reason = f"Selected the {status_label} {best_field.extraction_type} value."
    if reasons:
        selection_reason += " " + " ".join(reasons)

    alternate_values = [
        AlternateValue(
            value=candidate_field.value,
            document_name=doc_name,
            page_number=page_number,
            confidence=candidate_field.confidence,
        )
        for candidate_field, doc_name, page_number in candidates
        if (candidate_field, doc_name, page_number) != (best_field, best_doc, best_page)
    ]

    return MergedField(
        field_key=field_key,
        selected_value=best_field.value,
        confidence=best_field.confidence,
        conflict=conflict,
        manual_review_required=manual_review_required,
        selection_reason=selection_reason.strip(),
        source=SourceRef(
            document_name=best_doc,
            page_number=best_page,
            source_text=best_field.source_text,
        ),
        alternate_values=alternate_values,
    )


def merge_all_fields(chunk_results: list[ChunkExtractionResult]) -> dict[str, MergedField]:
    """Group every extracted field by field_key and merge each group."""

    grouped: dict[str, list[Candidate]] = defaultdict(list)

    for result in chunk_results:
        for extracted_field in result.fields:
            grouped[extracted_field.field_key].append(
                (extracted_field, result.document_name, result.page_number)
            )

    return {
        field_key: merge_field_candidates(field_key, candidates)
        for field_key, candidates in grouped.items()
    }


def build_sections(
    merged_fields: dict[str, MergedField],
    field_configs: list[FieldConfig],
) -> dict[str, dict[str, MergedField]]:
    """Group merged fields into sections using the config's `section` value (no AI call)."""

    section_by_key = {fc.field_key: fc.section for fc in field_configs}
    sections: dict[str, dict[str, MergedField]] = {}

    for field_key, merged_field in merged_fields.items():
        section = section_by_key.get(field_key, "uncategorized")
        sections.setdefault(section, {})[field_key] = merged_field

    return sections
