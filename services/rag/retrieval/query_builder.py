"""Builds retrieval query text from field configuration - never hard-coded per field.

Produces richer retrieval intent than a bare field name (e.g. not just
"project manager", but a sentence assembled from the section, field
descriptions, aliases, and retrieval hints). For collection/grid groups,
supports multiple query variants so a single semantic query doesn't miss
part of the collection (spec section 15).
"""

from __future__ import annotations

from typing import Optional

from models.extraction_models import FieldConfig


def _field_terms(field_config: FieldConfig) -> list[str]:
    terms = [field_config.description, *field_config.aliases, *field_config.retrieval_hints]
    return [t for t in terms if t]


def _period_clause(reporting_period: Optional[str]) -> str:
    return f" for the reporting period {reporting_period}" if reporting_period else ""


def build_primary_query(
    section: str, fields: list[FieldConfig], reporting_period: Optional[str] = None
) -> str:
    """A single query summarizing the whole group's information need."""

    section_label = section.replace("_", " ")
    all_terms: list[str] = []
    for field_config in fields:
        all_terms.extend(_field_terms(field_config))

    unique_terms = list(dict.fromkeys(all_terms))  # de-dup, preserve order
    terms_text = ", ".join(unique_terms[:20])

    return f"Find current {section_label} information{_period_clause(reporting_period)}, including {terms_text}."


def build_multi_queries(
    section: str, fields: list[FieldConfig], reporting_period: Optional[str] = None
) -> list[str]:
    """One query per field (its own description/aliases/hints), plus the combined
    primary query - used for collection/grid groups so retrieval doesn't miss
    items that only match one field's terminology.
    """

    queries = [build_primary_query(section, fields, reporting_period)]
    for field_config in fields:
        terms = _field_terms(field_config)
        if not terms:
            continue
        queries.append(f"{field_config.description}{_period_clause(reporting_period)}: {', '.join(terms[:10])}")
    return queries
