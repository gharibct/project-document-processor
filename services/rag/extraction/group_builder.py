"""Groups configured fields into LLM extraction groups, primarily by their
`section` value (never hard-coded section names). A section that mixes
scalar and collection fields is split into two groups so `is_collection`
stays accurate per group - avoiding "N fields -> N LLM calls" (spec section 4).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from models.extraction_models import FieldConfig
from services.rag.retrieval.query_builder import build_multi_queries, build_primary_query


@dataclass
class ExtractionGroup:
    name: str
    fields: list[FieldConfig]
    retrieval_queries: list[str]
    is_collection: bool


def build_extraction_groups(
    field_configs: list[FieldConfig], reporting_period: Optional[str] = None
) -> list[ExtractionGroup]:
    sections: dict[str, list[FieldConfig]] = {}
    for field_config in field_configs:
        sections.setdefault(field_config.section, []).append(field_config)

    groups: list[ExtractionGroup] = []
    for section, fields in sections.items():
        scalar_fields = [f for f in fields if not f.multiple]
        collection_fields = [f for f in fields if f.multiple]

        if scalar_fields:
            groups.append(
                ExtractionGroup(
                    name=section,
                    fields=scalar_fields,
                    retrieval_queries=[build_primary_query(section, scalar_fields, reporting_period)],
                    is_collection=False,
                )
            )
        if collection_fields:
            groups.append(
                ExtractionGroup(
                    name=f"{section}_collection",
                    fields=collection_fields,
                    retrieval_queries=build_multi_queries(section, collection_fields, reporting_period),
                    is_collection=True,
                )
            )

    return groups
