"""Retrieves evidence for one collection/grid extraction group, runs the
grouped extraction LLM call, and deduplicates the returned items.
"""

from __future__ import annotations

import logging
from typing import Optional

from models.extraction_models import MergedField
from services.rag.extraction.group_builder import ExtractionGroup
from services.rag.extraction.llm_client import RagLLMClient, RagLLMError
from services.rag.extraction.prompt_builder import (
    build_collection_prompt,
    resolve_evidence_token_budget,
    trim_evidence_to_budget,
)
from services.rag.extraction.schemas import CollectionFieldLLMResult
from services.rag.diagnostics.performance_logger import log_retrieval
from services.rag.reconciliation.duplicate_detector import deduplicate_items
from services.rag.reconciliation.result_reconciler import reconcile_collection_field
from services.rag.retrieval.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)


async def extract_collection_group(
    group: ExtractionGroup,
    retriever: HybridRetriever,
    llm_client: RagLLMClient,
    reporting_period: Optional[str],
    top_k: int,
    max_evidence_tokens: int,
) -> dict[str, MergedField]:
    """Retrieve evidence for a collection group and run one grouped LLM extraction call."""

    all_aliases = [alias for f in group.fields for alias in f.aliases]
    evidence = retriever.retrieve_multi(
        group.retrieval_queries, top_k=top_k, section=group.name, aliases=all_aliases
    )
    log_retrieval(group.name, group.retrieval_queries, evidence)

    if not evidence:
        logger.info("No evidence retrieved for collection group '%s'; skipping LLM call.", group.name)
        return {}

    overhead_prompt = build_collection_prompt(group, [], reporting_period)
    evidence_budget = resolve_evidence_token_budget(overhead_prompt, max_evidence_tokens, llm_client.max_output_tokens)
    evidence = trim_evidence_to_budget(evidence, evidence_budget)
    prompt = build_collection_prompt(group, evidence, reporting_period)

    try:
        result = await llm_client.extract(group.name, prompt, len(evidence))
    except RagLLMError as exc:
        logger.error(str(exc))
        return {}

    parsed = result["parsed"]
    fields_data = parsed.get("fields", []) if isinstance(parsed, dict) else []
    if not isinstance(fields_data, list):
        fields_data = []

    merged_fields: dict[str, MergedField] = {}
    for field_data in fields_data:
        try:
            collection_result = CollectionFieldLLMResult(**field_data)
        except Exception as exc:
            logger.warning("Skipping malformed collection result in group '%s': %s", group.name, exc)
            continue

        deduped_items = deduplicate_items(collection_result.items)
        merged_fields[collection_result.field_key] = reconcile_collection_field(
            collection_result.field_key, deduped_items
        )

    return merged_fields
