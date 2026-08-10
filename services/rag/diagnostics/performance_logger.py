"""RAG pipeline diagnostics: retrieval debug logging (to file, not console) and
the end-of-run summary (spec sections 29-30).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from services.rag.retrieval.hybrid_retriever import RetrievedChunk

LOG_DIR = Path(__file__).resolve().parent.parent.parent.parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

rag_diagnostics_logger = logging.getLogger("rag_diagnostics")
rag_diagnostics_logger.setLevel(logging.INFO)
rag_diagnostics_logger.propagate = False
if not rag_diagnostics_logger.handlers:
    _handler = logging.FileHandler(LOG_DIR / "rag_calls.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    rag_diagnostics_logger.addHandler(_handler)


def _location_label(chunk) -> str:
    if chunk.page_number is not None:
        return f"page {chunk.page_number}"
    if chunk.sheet_name:
        return f"sheet={chunk.sheet_name}"
    if chunk.heading:
        return f"heading={chunk.heading}"
    if chunk.timestamp_range:
        return f"time={chunk.timestamp_range}"
    return "whole document"


def log_retrieval(group_name: str, queries: list[str], retrieved: list[RetrievedChunk]) -> None:
    """Log the ranked retrieval result for one group. Filename/location/score
    only - never full chunk text, so confidential document content is not
    logged by default (spec section 29).
    """

    lines = [f"FIELD GROUP: {group_name}", "", "Queries:"]
    lines.extend(f"  {q}" for q in queries)
    lines.append("")
    lines.append("Retrieved:")
    for i, item in enumerate(retrieved, start=1):
        chunk = item.chunk
        lines.append(
            f"  {i}. {chunk.document_name} {_location_label(chunk)} "
            f"score={item.final_score:.2f} (semantic={item.semantic_score:.2f}, "
            f"lexical={item.lexical_score:.2f}, metadata={item.metadata_score:.2f})"
        )
    rag_diagnostics_logger.info("\n".join(lines))


@dataclass
class RunStats:
    documents_processed: int = 0
    chunks_created: int = 0
    embeddings_generated: int = 0
    vector_index_size: int = 0
    retrieval_groups: int = 0
    llm_calls: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    llm_total_time: float = 0.0
    fields_extracted: int = 0
    fields_unresolved: int = 0
    conflicts: int = 0
    manual_review: int = 0
    total_runtime: float = 0.0
    # Stage breakdown - see the per-stage [TIMER] log lines in pipeline.py
    # for what's driving each of these.
    parse_time: float = 0.0
    embedding_time: float = 0.0
    extraction_phase_time: float = 0.0
    validation_time: float = 0.0


def print_run_summary(stats: RunStats) -> None:
    """Print the end-of-run summary (spec section 30), capped at a fixed
    number of lines regardless of run size."""

    print()
    print("=== RAG pipeline summary ===")
    print(f"Documents processed: {stats.documents_processed}")
    print(
        f"Chunks created: {stats.chunks_created} | Embeddings generated: {stats.embeddings_generated} | "
        f"Vector index size: {stats.vector_index_size}"
    )
    print(f"Retrieval groups: {stats.retrieval_groups} | LLM calls: {stats.llm_calls}")
    print(
        f"LLM tokens: {stats.llm_input_tokens} in / {stats.llm_output_tokens} out | "
        f"LLM total time: {stats.llm_total_time:.2f}s"
    )
    print(f"Fields extracted: {stats.fields_extracted} | Fields unresolved: {stats.fields_unresolved}")
    print(f"Conflicts: {stats.conflicts} | Manual review required: {stats.manual_review}")
    print(
        f"Stage breakdown: parse={stats.parse_time:.2f}s | embed={stats.embedding_time:.2f}s | "
        f"extract={stats.extraction_phase_time:.2f}s | validate={stats.validation_time:.2f}s"
    )
    print(f"Total runtime: {stats.total_runtime:.2f}s")
