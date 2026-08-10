"""RAG pipeline orchestration: parse -> chunk -> embed -> index -> retrieve ->
extract -> reconcile -> validate -> release (spec section 1's target architecture).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from openai import AsyncOpenAI

from models.extraction_models import FieldConfig, FinalOutput, MergedField, Summary, UnprocessedDocument
from services.document_reader import find_input_files
from services.rag.context import ExtractionContext
from services.rag.diagnostics.performance_logger import RunStats, print_run_summary
from services.rag.embeddings.embedding_service import EmbeddingService
from services.rag.extraction.collection_extractor import extract_collection_group
from services.rag.extraction.group_builder import ExtractionGroup, build_extraction_groups
from services.rag.extraction.llm_client import RagLLMClient
from services.rag.extraction.scalar_extractor import extract_scalar_group
from services.rag.parsing.parser_dispatch import parse_document
from services.rag.retrieval.hybrid_retriever import HybridRetriever
from services.rag.validation.result_validator import compute_application_confidence, validate_merged_field
from services.result_merger import build_sections

logger = logging.getLogger(__name__)


def _chunking_config() -> tuple[int, int, int]:
    return (
        int(os.getenv("CHUNK_TARGET_TOKENS", "400")),
        int(os.getenv("CHUNK_OVERLAP_TOKENS", "50")),
        int(os.getenv("CHUNK_MAX_TOKENS", "480")),
    )


async def run_rag_pipeline(
    project_id: str,
    processing_type: str,
    reporting_period: Optional[str],
    field_configs: list[FieldConfig],
    input_dir: Path,
    async_client: AsyncOpenAI,
    model: str,
) -> tuple[FinalOutput, RunStats]:
    """Run the full RAG extraction pipeline for one request and return a
    FinalOutput compatible with the legacy pipeline's output shape, along
    with the run's RunStats."""

    run_start = time.perf_counter()
    stats = RunStats()
    context = ExtractionContext()

    try:
        input_files = find_input_files(input_dir)
        if not input_files:
            raise RuntimeError(f"No supported documents found in: {input_dir}")

        target_tokens, overlap_tokens, max_tokens = _chunking_config()

        # 1-2. Parse + chunk every document.
        stage_start = time.perf_counter()
        documents_processed: list[str] = []
        unprocessed_documents: list[UnprocessedDocument] = []

        for doc_index, path in enumerate(input_files):
            document_id = f"doc-{doc_index}"
            doc_start = time.perf_counter()
            try:
                chunks = parse_document(path, document_id, target_tokens, overlap_tokens, max_tokens)
            except Exception as exc:
                logger.error("Failed to parse '%s': %s", path.name, exc)
                unprocessed_documents.append(UnprocessedDocument(document_name=path.name, reason=str(exc)))
                continue

            if not chunks:
                unprocessed_documents.append(
                    UnprocessedDocument(document_name=path.name, reason="No extractable text found")
                )
                continue

            context.chunks.extend(chunks)
            documents_processed.append(path.name)
            logger.info(
                "[TIMER] Parse '%s': %.2fs (%d chunks)", path.name, time.perf_counter() - doc_start, len(chunks)
            )

        stats.documents_processed = len(documents_processed)
        stats.chunks_created = len(context.chunks)
        stats.parse_time = time.perf_counter() - stage_start
        logger.info("[TIMER] Parse + chunk all documents: %.2fs", stats.parse_time)

        if not context.chunks:
            raise RuntimeError("No text could be extracted from any uploaded document.")

        # 3-4. Embed all chunks (batched, model loaded once), build the temporary vector index.
        stage_start = time.perf_counter()
        embedding_service = EmbeddingService()
        embeddings = embedding_service.embed_documents([c.text for c in context.chunks])
        stats.embeddings_generated = len(context.chunks)

        context.vector_store.add_chunks(context.chunks, embeddings)
        stats.vector_index_size = len(context.vector_store)
        stats.embedding_time = time.perf_counter() - stage_start
        logger.info(
            "[TIMER] Embed %d chunks + build vector index: %.2fs", stats.embeddings_generated, stats.embedding_time
        )

        # 5. Build extraction groups from field configuration (dynamic, by `section`).
        groups: list[ExtractionGroup] = build_extraction_groups(field_configs, reporting_period)
        stats.retrieval_groups = len(groups)

        # 6-8. Retrieve evidence per group, run grouped extraction + in-call
        # reconciliation concurrently (bounded by RagLLMClient's semaphore).
        retriever = HybridRetriever(context.vector_store, embedding_service, query_cache=context.query_cache)
        rag_llm_client = RagLLMClient(async_client, model)
        top_k = int(os.getenv("RETRIEVAL_TOP_K", "8"))
        max_evidence_tokens = int(os.getenv("LLM_MAX_EVIDENCE_TOKENS", "10000"))
        # Collections retrieve from a multi-query union and typically need to
        # see more distinct items at once - allow a larger evidence budget
        # (spec section 28).
        max_evidence_tokens_collection = max_evidence_tokens * 2

        async def run_group(group: ExtractionGroup) -> dict[str, MergedField]:
            group_start = time.perf_counter()
            if group.is_collection:
                result = await extract_collection_group(
                    group, retriever, rag_llm_client, reporting_period, top_k, max_evidence_tokens_collection
                )
            else:
                result = await extract_scalar_group(
                    group, retriever, rag_llm_client, reporting_period, top_k, max_evidence_tokens
                )
            logger.info(
                "[TIMER] Group '%s' (%s): %.2fs wall-clock",
                group.name,
                "collection" if group.is_collection else "scalar",
                time.perf_counter() - group_start,
            )
            return result

        stage_start = time.perf_counter()
        max_concurrent = int(os.getenv("LLM_MAX_CONCURRENT_REQUESTS", "2"))
        logger.info(
            "[TIMER] Starting retrieval + extraction for %d groups (max %d concurrent LLM calls)",
            len(groups),
            max_concurrent,
        )
        group_results = await asyncio.gather(*(run_group(g) for g in groups))
        stats.extraction_phase_time = time.perf_counter() - stage_start

        merged_fields: dict[str, MergedField] = {}
        for result in group_results:
            merged_fields.update(result)

        stats.llm_calls = rag_llm_client.call_count
        stats.llm_input_tokens = rag_llm_client.total_input_tokens
        stats.llm_output_tokens = rag_llm_client.total_output_tokens
        stats.llm_total_time = rag_llm_client.total_latency
        logger.info(
            "[TIMER] Retrieval + extraction phase: %.2fs wall-clock (sum of individual LLM call latencies: %.2fs "
            "across %d calls - a gap between these means the calls serialized rather than overlapping)",
            stats.extraction_phase_time,
            stats.llm_total_time,
            stats.llm_calls,
        )

        # 9. Validate (placeholder rejection + application-side confidence).
        stage_start = time.perf_counter()
        for key, merged_field in list(merged_fields.items()):
            merged_field = validate_merged_field(merged_field)
            source_count = (
                len(merged_field.selected_value)
                if isinstance(merged_field.selected_value, list)
                else len(merged_field.alternate_values) + 1
            )
            merged_field.application_confidence = compute_application_confidence(merged_field, source_count)
            merged_fields[key] = merged_field

        stats.fields_extracted = len(merged_fields)
        stats.fields_unresolved = max(0, len(field_configs) - len(merged_fields))
        stats.conflicts = sum(1 for f in merged_fields.values() if f.conflict)
        stats.manual_review = sum(1 for f in merged_fields.values() if f.manual_review_required)

        # 10. Group into sections using plain Python (reuses the legacy pipeline's
        # existing section-grouping logic - no extra AI call).
        sections = build_sections(merged_fields, field_configs)
        stats.validation_time = time.perf_counter() - stage_start
        logger.info("[TIMER] Validate + build sections: %.2fs", stats.validation_time)

        summary = Summary(
            documents_processed_count=len(documents_processed),
            fields_found_count=len(merged_fields),
            conflict_count=stats.conflicts,
            manual_review_count=stats.manual_review,
        )

        output = FinalOutput(
            project_id=project_id,
            processing_type=processing_type,
            reporting_period=reporting_period if processing_type == "project_reporting" else None,
            generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            documents_processed=documents_processed,
            unprocessed_documents=unprocessed_documents,
            summary=summary,
            sections=sections,
            fields=merged_fields,
        )

        stats.total_runtime = time.perf_counter() - run_start
        print_run_summary(stats)

        return output, stats
    finally:
        # Explicitly release the temporary index/caches (spec sections 12, 33).
        context.release()
