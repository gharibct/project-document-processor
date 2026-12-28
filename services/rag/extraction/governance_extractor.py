"""Runs one grouped RAG extraction call per field-screen (config/project_prompts.json's
`fields`, grouped by `section`) and one call per grid (`grids`), producing
FieldSuggestion/RowSuggestion objects ready for governance_publisher.py.

Enforces the null-skip rule here (not left to the publisher): a field with
no supported value is omitted entirely, never emitted with a null/empty
value; a grid row with no supported columns is dropped entirely, and a row
with some unsupported columns keeps only the supported ones.
"""

from __future__ import annotations

import logging
from typing import Optional

from models.governance_models import (
    FieldSuggestion,
    PromptFieldConfig,
    PromptGridConfig,
    RowSuggestion,
)
from services.rag.extraction.governance_prompt_builder import build_field_screen_prompt, build_grid_prompt
from services.rag.extraction.governance_schemas import GovFieldLLMResult, GovGridRowLLMResult
from services.rag.extraction.llm_client import RagLLMClient, RagLLMError
from services.rag.extraction.prompt_builder import resolve_evidence_token_budget, trim_evidence_to_budget
from services.rag.diagnostics.performance_logger import log_retrieval
from services.rag.retrieval.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)


# Observed in practice: despite the prompt instructing the model to omit
# unsupported fields entirely, it sometimes fills them with a "no value"
# placeholder phrase instead - these must be treated exactly like a real
# null, not inserted as if they were extracted values.
_NO_VALUE_PHRASES = {
    "null", "none", "n/a", "na", "not specified", "not stated", "not mentioned",
    "not provided", "not found", "not applicable", "unknown", "unspecified", "-",
}


def _clean_str(value: object) -> Optional[str]:
    """None/empty-after-stripping/a known "no value" placeholder phrase all
    collapse to None so callers can uniformly treat "not found" as "omit
    this key", regardless of how the model spelled "nothing here"."""

    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower().rstrip(".") in _NO_VALUE_PHRASES:
        return None
    return text


async def extract_field_screen(
    screen: str,
    fields: list[PromptFieldConfig],
    retriever: HybridRetriever,
    llm_client: RagLLMClient,
    reporting_period: Optional[str],
    top_k: int,
    max_evidence_tokens: int,
) -> list[FieldSuggestion]:
    queries = list(dict.fromkeys(f.rag_query for f in fields))
    evidence = retriever.retrieve_multi(queries, top_k=top_k, section=screen)
    log_retrieval(screen, queries, evidence)

    if not evidence:
        logger.info("No evidence retrieved for screen '%s'; skipping LLM call.", screen)
        return []

    overhead_prompt = build_field_screen_prompt(screen, fields, [], reporting_period)
    evidence_budget = resolve_evidence_token_budget(overhead_prompt, max_evidence_tokens, llm_client.max_output_tokens)
    evidence = trim_evidence_to_budget(evidence, evidence_budget)
    prompt = build_field_screen_prompt(screen, fields, evidence, reporting_period)

    try:
        result = await llm_client.extract(screen, prompt, len(evidence))
    except RagLLMError as exc:
        logger.error(str(exc))
        return []

    parsed = result["parsed"]
    fields_data = parsed.get("fields", []) if isinstance(parsed, dict) else []
    if not isinstance(fields_data, list):
        fields_data = []

    known_keys = {f.field_key for f in fields}
    suggestions: list[FieldSuggestion] = []
    for field_data in fields_data:
        try:
            raw = GovFieldLLMResult(**field_data)
        except Exception as exc:
            logger.warning("Skipping malformed field result in screen '%s': %s", screen, exc)
            continue

        if raw.field_key not in known_keys:
            logger.warning("Skipping field '%s' not defined for screen '%s'.", raw.field_key, screen)
            continue

        value = _clean_str(raw.value)
        if value is None:
            continue

        suggestions.append(
            FieldSuggestion(
                field_key=raw.field_key,
                value=value,
                confidence=raw.confidence,
                source_document=raw.source_document,
                source_location=raw.source_location,
                evidence=raw.evidence,
            )
        )

    return suggestions


async def extract_grid(
    grid: PromptGridConfig,
    retriever: HybridRetriever,
    llm_client: RagLLMClient,
    reporting_period: Optional[str],
    top_k: int,
    max_evidence_tokens: int,
) -> list[RowSuggestion]:
    evidence = retriever.retrieve_multi([grid.rag_query], top_k=top_k, section=grid.grid_key)
    log_retrieval(grid.grid_key, [grid.rag_query], evidence)

    if not evidence:
        logger.info("No evidence retrieved for grid '%s'; skipping LLM call.", grid.grid_key)
        return []

    overhead_prompt = build_grid_prompt(grid, [], reporting_period)
    evidence_budget = resolve_evidence_token_budget(overhead_prompt, max_evidence_tokens, llm_client.max_output_tokens)
    evidence = trim_evidence_to_budget(evidence, evidence_budget)
    prompt = build_grid_prompt(grid, evidence, reporting_period)

    try:
        result = await llm_client.extract(grid.grid_key, prompt, len(evidence))
    except RagLLMError as exc:
        logger.error(str(exc))
        return []

    parsed = result["parsed"]
    rows_data = parsed.get("rows", []) if isinstance(parsed, dict) else []
    if not isinstance(rows_data, list):
        rows_data = []

    known_keys = {f.field_key for f in grid.fields}
    suggestions: list[RowSuggestion] = []
    for row_data in rows_data:
        try:
            raw = GovGridRowLLMResult(**row_data)
        except Exception as exc:
            logger.warning("Skipping malformed row result in grid '%s': %s", grid.grid_key, exc)
            continue

        values: dict[str, str] = {}
        for key, value in raw.values.items():
            if key not in known_keys:
                continue
            cleaned = _clean_str(value)
            if cleaned is not None:
                values[key] = cleaned

        if not values:
            continue

        suggestions.append(
            RowSuggestion(
                values=values,
                confidence=raw.confidence,
                source_document=raw.source_document,
                source_location=raw.source_location,
                evidence=raw.evidence,
            )
        )

    return suggestions
