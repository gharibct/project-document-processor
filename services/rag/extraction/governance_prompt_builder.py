"""Builds the two governance-publishing prompts: one normal-field-screen
prompt (one grouped call per `section`/screen) and one grid prompt (one call
per grid), per the extraction spec in config/project_prompts.json. Reuses
the legacy prompt builder's evidence formatting/budgeting helpers so both
paths behave identically under token pressure.
"""

from __future__ import annotations

import json
from typing import Optional

from models.governance_models import PromptFieldConfig, PromptGridConfig
from services.rag.extraction.prompt_builder import _format_evidence
from services.rag.retrieval.hybrid_retriever import RetrievedChunk

SYSTEM_PROMPT = (
    "You are an information extraction engine for Project Governance "
    "documents, preparing AI suggestions for a human reviewer. Use only the "
    "supplied evidence. Multiple documents may contain the same "
    "information, historical information, or conflicting values - determine "
    "the currently applicable value based on the evidence. Do not invent "
    "missing values. Return only structured JSON, with no commentary and no "
    "hidden reasoning."
)


def _field_defs(fields: list[PromptFieldConfig]) -> str:
    return json.dumps(
        [
            {"field_key": f.field_key, "instruction": f.instruction, "allow_inference": f.allow_inference}
            for f in fields
        ],
        indent=2,
    )


def build_field_screen_prompt(
    screen: str,
    fields: list[PromptFieldConfig],
    evidence: list[RetrievedChunk],
    reporting_period: Optional[str] = None,
) -> str:
    period_clause = (
        f"\nCurrent reporting period: {reporting_period}. Prefer values applicable to this period.\n"
        if reporting_period
        else ""
    )

    return f"""{SYSTEM_PROMPT}

Screen: {screen}
{period_clause}
Field definitions (allow_inference=false means: only return a value if it is
explicitly stated in the evidence, never inferred or guessed):
{_field_defs(fields)}

Evidence from the uploaded documents:
{_format_evidence(evidence)}

For each field_key above, decide independently whether the evidence
supports a value. If it does not (or allow_inference is false and no
explicit value is stated), omit that field_key from the result entirely -
do not include it with a null or empty value.

For each supported field, return:
{{
  "field_key": "string",
  "value": "the extracted value as a string",
  "confidence": 0.0,
  "source_document": "string",
  "source_location": "string",
  "evidence": "the exact supporting text"
}}

Respond with JSON in exactly this shape:
{{"fields": [ <one object per supported field_key, using the shape above> ]}}
If no fields are supported by the evidence, respond with {{"fields": []}}.
"""


def build_grid_prompt(
    grid: PromptGridConfig,
    evidence: list[RetrievedChunk],
    reporting_period: Optional[str] = None,
) -> str:
    period_clause = (
        f"\nCurrent reporting period: {reporting_period}. Only include rows still "
        "applicable in this period unless the evidence indicates otherwise.\n"
        if reporting_period
        else ""
    )

    grid_field_defs = json.dumps([{"field_key": f.field_key, "instruction": f.instruction} for f in grid.fields], indent=2)

    return f"""{SYSTEM_PROMPT}

Grid: {grid.grid_key}
{grid.instruction}
{period_clause}
Column definitions for each row (allow_inference={grid.allow_inference}):
{grid_field_defs}

Evidence from the uploaded documents:
{_format_evidence(evidence)}

Extract every distinct row supported by the evidence. The same row may be
mentioned in multiple documents - merge those into one row, but do NOT merge
rows whose meaning materially differs, even if similar. Within a row, only
include a column key if the evidence supports a value for it - never include
a column with a null or empty value.

For each distinct row, return:
{{
  "values": {{ "<column field_key>": "extracted value", ... }},
  "confidence": 0.0,
  "source_document": "string",
  "source_location": "string",
  "evidence": "the exact supporting text"
}}

Respond with JSON in exactly this shape:
{{"rows": [ <one object per distinct row, using the shape above> ]}}
If no rows are supported by the evidence, respond with {{"rows": []}}.
"""
