"""Per-request processing context: holds everything created for one RAG run
and is explicitly released at the end (spec section 33).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from services.rag.chunking.models import DocumentChunk
from services.rag.vector_store.in_memory_faiss import InMemoryVectorStore


@dataclass
class ExtractionContext:
    chunks: list[DocumentChunk] = field(default_factory=list)
    vector_store: InMemoryVectorStore = field(default_factory=InMemoryVectorStore)
    query_cache: dict[str, Any] = field(default_factory=dict)
    results: dict[str, Any] = field(default_factory=dict)

    def release(self) -> None:
        """Explicitly release the temporary index and caches at the end of a run."""

        self.vector_store.clear()
        self.chunks = []
        self.query_cache = {}
        self.results = {}
