"""Builds the grouped reconciliation-focused extraction prompt sent to the LLM (spec sections 21-25)."""

from __future__ import annotations

import json
import os
from typing import Optional

from models.extraction_models import FieldConfig
from services.rag.chunking.models import DocumentChunk
from services.rag.chunking.token_utils import estimate_tokens
from services.rag.extraction.group_builder import ExtractionGroup
from services.rag.retrieval.hybrid_retriever import RetrievedChunk

DEFAULT_MAX_CONTEXT_TOKENS = 8192
DEFAULT_TOKEN_SAFETY_MARGIN = 500

SYSTEM_PROMPT = (
    "You are an information extraction and reconciliation engine for Project "
    "Governance documents. Use only the supplied evidence. Multiple documents "
    "may contain the same information, historical information, or "
    "conflicting values. Determine the currently applicable value based on "
    "the evidence. Do not invent missing values. Preserve all supporting "
    "source references. Return only structured JSON, with no commentary and "
    "no hidden reasoning."
)


def trim_evidence_to_budget(evidence: list[RetrievedChunk], max_tokens: int) -> list[RetrievedChunk]:
    """Greedily keep the highest-scoring chunks (evidence is assumed sorted by
    final_score already) until the token budget is exhausted, ranking chunks
    rather than blindly passing everything retrieved (spec section 28).
    Never re-splits an already-selected chunk; always keeps at least one
    chunk even if it alone exceeds the budget.
    """

    if max_tokens <= 0 or not evidence:
        return evidence

    kept: list[RetrievedChunk] = []
    total_tokens = 0
    for item in evidence:
        item_tokens = estimate_tokens(item.chunk.text)
        if kept and total_tokens + item_tokens > max_tokens:
            break
        kept.append(item)
        total_tokens += item_tokens
    return kept


def resolve_evidence_token_budget(
    overhead_prompt: str, requested_max_evidence_tokens: int, max_output_tokens: int
) -> int:
    """Cap the evidence budget so overhead (system prompt + field defs +
    instructions) plus evidence plus the reserved completion tokens stay
    within the model's real context window, with a safety margin for the
    token estimate's inaccuracy against the model's actual tokenizer.
    `overhead_prompt` should be the group's prompt built with no evidence,
    so its estimate reflects only the fixed, evidence-independent cost.
    """

    max_context_tokens = int(os.getenv("LLM_MAX_CONTEXT_TOKENS", str(DEFAULT_MAX_CONTEXT_TOKENS)))
    safety_margin = int(os.getenv("LLM_TOKEN_SAFETY_MARGIN", str(DEFAULT_TOKEN_SAFETY_MARGIN)))
    overhead_tokens = estimate_tokens(overhead_prompt)
    available = max_context_tokens - max_output_tokens - overhead_tokens - safety_margin
    return max(0, min(requested_max_evidence_tokens, available))


def _location_label(chunk: DocumentChunk) -> str:
    parts = []
    if chunk.page_number is not None:
        parts.append(f"page {chunk.page_number}")
    if chunk.sheet_name:
        range_suffix = f" ({chunk.cell_range})" if chunk.cell_range else ""
        parts.append(f"sheet '{chunk.sheet_name}'{range_suffix}")
    if chunk.heading:
        parts.append(f"section '{chunk.heading}'")
    if chunk.timestamp_range:
        parts.append(f"time {chunk.timestamp_range}")
    if chunk.paragraph_range:
        parts.append(f"lines {chunk.paragraph_range}")
    return ", ".join(parts) if parts else "whole document"


def _format_evidence(evidence: list[RetrievedChunk]) -> str:
    blocks = []
    for i, item in enumerate(evidence, start=1):
        chunk = item.chunk
        blocks.append(
            f"[Evidence {i}] Document: {chunk.document_name} | {_location_label(chunk)} | "
            f"type: {chunk.document_type}\n{chunk.text}"
        )
    return "\n\n".join(blocks)


def _field_definitions(fields: list[FieldConfig]) -> str:
    return json.dumps([f.model_dump() for f in fields], indent=2)


def build_scalar_prompt(
    group: ExtractionGroup,
    evidence: list[RetrievedChunk],
    reporting_period: Optional[str] = None,
) -> str:
    period_clause = (
        f"\nCurrent reporting period: {reporting_period}. Distinguish historical, "
        "baseline, previous-period, current, proposed/revised, and approved values.\n"
        if reporting_period
        else ""
    )

    return f"""{SYSTEM_PROMPT}

Field group: {group.name}
{period_clause}
Field definitions (return a result only for fields actually supported by the evidence):
{_field_definitions(group.fields)}

Evidence from the uploaded documents:
{_format_evidence(evidence)}

For each field with supporting evidence, return one reconciled scalar result:
{{
  "field_key": "string",
  "value": "reconciled current value",
  "confidence": 0.0,
  "extraction_type": "explicit or inferred",
  "value_status": "tentative | proposed | approved | revised | cancelled | rejected | null",
  "sources": [
    {{"document": "string", "location": "string", "source_text": "string"}}
  ],
  "alternative_values": [
    {{"value": "string", "source": "string"}}
  ],
  "requires_review": false
}}

Respond with JSON in exactly this shape:
{{"fields": [ <one object per field_key with supporting evidence, using the shape above> ]}}
If no fields in this group are supported by the evidence, respond with {{"fields": []}}.
"""


def build_collection_prompt(
    group: ExtractionGroup,
    evidence: list[RetrievedChunk],
    reporting_period: Optional[str] = None,
) -> str:
    period_clause = (
        f"\nCurrent reporting period: {reporting_period}. Only include items still "
        "applicable in this period unless the evidence indicates otherwise.\n"
        if reporting_period
        else ""
    )

    return f"""{SYSTEM_PROMPT}

Field group: {group.name} (collection/grid fields)
{period_clause}
Field definitions:
{_field_definitions(group.fields)}

Evidence from the uploaded documents:
{_format_evidence(evidence)}

Extract ALL distinct items supported by the evidence for each field. The
same item may be mentioned in multiple documents - merge those into one
item with multiple sources, but do NOT merge items whose meaning materially
differs, even if similar.

For each field, return a list of items:
{{
  "field_key": "string",
  "items": [
    {{
      "value": "item description or structured value",
      "confidence": 0.0,
      "extraction_type": "explicit or inferred",
      "sources": [
        {{"document": "string", "location": "string", "source_text": "string"}}
      ]
    }}
  ]
}}

Respond with JSON in exactly this shape:
{{"fields": [ <one object per field_key with supporting evidence, using the shape above> ]}}
If no fields in this group are supported by the evidence, respond with {{"fields": []}}.
"""
