"""Governance-publishing RAG pipeline: parse -> chunk -> embed -> index (same
steps as services/rag/pipeline.py) -> extract every field-screen and grid
defined in config/project_prompts.json -> return suggestions grouped by
screen, ready for services/governance_publisher.py.

Kept independent from the legacy FinalOutput pipeline (services/rag/pipeline.py):
project_prompts.json targets a different vocabulary (the ProjectGovernance
DB's screens/columns) than project_init_fields.json/project_reporting_fields.json
target (the FinalOutput JSON file), so this re-parses and re-embeds the same
input documents under its own config rather than sharing pipeline.py's
in-memory index. Simpler and fully independent, at the cost of embedding
each document twice when both pipelines run in the same CLI invocation.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

from openai import AsyncOpenAI

from models.governance_models import GovernanceExtractionResult, PromptConfig
from services.document_reader import find_input_files
from services.rag.context import ExtractionContext
from services.rag.embeddings.embedding_service import EmbeddingService
from services.rag.extraction.governance_extractor import extract_field_screen, extract_grid
from services.rag.extraction.llm_client import RagLLMClient
from services.rag.parsing.parser_dispatch import parse_document
from services.rag.retrieval.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)


def _chunking_config() -> tuple[int, int, int]:
    return (
        int(os.getenv("CHUNK_TARGET_TOKENS", "400")),
        int(os.getenv("CHUNK_OVERLAP_TOKENS", "50")),
        int(os.getenv("CHUNK_MAX_TOKENS", "480")),
    )


def _group_fields_by_section(prompt_config: PromptConfig) -> dict[str, list]:
    sections: dict[str, list] = {}
    for field in prompt_config.fields:
        sections.setdefault(field.section, []).append(field)
    return sections


async def run_governance_pipeline(
    prompt_config: PromptConfig,
    input_dir: Path,
    reporting_period: Optional[str],
    async_client: AsyncOpenAI,
    model: str,
) -> GovernanceExtractionResult:
    """Run RAG extraction for every screen/grid in prompt_config against the
    documents in input_dir, returning suggestions grouped by screen."""

    context = ExtractionContext()
    try:
        input_files = find_input_files(input_dir)
        if not input_files:
            raise RuntimeError(f"No supported documents found in: {input_dir}")

        target_tokens, overlap_tokens, max_tokens = _chunking_config()

        stage_start = time.perf_counter()
        for doc_index, path in enumerate(input_files):
            document_id = f"gov-doc-{doc_index}"
            try:
                chunks = parse_document(path, document_id, target_tokens, overlap_tokens, max_tokens)
            except Exception as exc:
                logger.error("Failed to parse '%s' for governance extraction: %s", path.name, exc)
                continue
            if chunks:
                context.chunks.extend(chunks)
        logger.info("[TIMER] Governance pipeline parse + chunk: %.2fs", time.perf_counter() - stage_start)

        if not context.chunks:
            raise RuntimeError("No text could be extracted from any uploaded document.")

        stage_start = time.perf_counter()
        embedding_service = EmbeddingService()
        embeddings = embedding_service.embed_documents([c.text for c in context.chunks])
        context.vector_store.add_chunks(context.chunks, embeddings)
        logger.info(
            "[TIMER] Governance pipeline embed %d chunks: %.2fs",
            len(context.chunks),
            time.perf_counter() - stage_start,
        )

        retriever = HybridRetriever(context.vector_store, embedding_service, query_cache=context.query_cache)
        rag_llm_client = RagLLMClient(async_client, model)
        top_k = int(os.getenv("RETRIEVAL_TOP_K", "8"))
        max_evidence_tokens = int(os.getenv("LLM_MAX_EVIDENCE_TOKENS", "10000"))
        max_evidence_tokens_grid = max_evidence_tokens * 2

        sections = _group_fields_by_section(prompt_config)

        async def run_screen(screen: str, fields: list) -> tuple[str, list]:
            suggestions = await extract_field_screen(
                screen, fields, retriever, rag_llm_client, reporting_period, top_k, max_evidence_tokens
            )
            return screen, suggestions

        async def run_grid(grid) -> tuple[str, list]:
            suggestions = await extract_grid(
                grid, retriever, rag_llm_client, reporting_period, top_k, max_evidence_tokens_grid
            )
            return grid.grid_key, suggestions

        stage_start = time.perf_counter()
        screen_results, grid_results = await asyncio.gather(
            asyncio.gather(*(run_screen(screen, fields) for screen, fields in sections.items())),
            asyncio.gather(*(run_grid(grid) for grid in prompt_config.grids)),
        )
        logger.info(
            "[TIMER] Governance pipeline extraction (%d screens, %d grids): %.2fs wall-clock, %d LLM calls",
            len(sections),
            len(prompt_config.grids),
            time.perf_counter() - stage_start,
            rag_llm_client.call_count,
        )

        result = GovernanceExtractionResult(
            field_suggestions={screen: suggestions for screen, suggestions in screen_results if suggestions},
            row_suggestions={grid_key: suggestions for grid_key, suggestions in grid_results if suggestions},
        )
        return result
    finally:
        context.release()


def run_governance_pipeline_sync(
    prompt_config: PromptConfig,
    input_dir: Path,
    reporting_period: Optional[str],
    async_client: AsyncOpenAI,
    model: str,
) -> GovernanceExtractionResult:
    return asyncio.run(run_governance_pipeline(prompt_config, input_dir, reporting_period, async_client, model))
