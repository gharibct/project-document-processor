"""Combines semantic (FAISS) + lexical (token/fuzzy) + metadata (document-type)
signals into one ranked retrieval result.

Semantic similarity alone misses exact-value tokens like contract numbers
or dates (spec section 13), so every chunk currently in the vector store is
scored both semantically and lexically before ranking - at the scale of one
processing request (a few hundred chunks), this brute-force approach is
cheap and avoids a semantic-only pre-filter silently dropping an exact
lexical match that embedded poorly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from services.rag.chunking.models import DocumentChunk
from services.rag.embeddings.embedding_service import EmbeddingService
from services.rag.retrieval.lexical_scorer import lexical_score
from services.rag.retrieval.metadata_scorer import metadata_score
from services.rag.vector_store.in_memory_faiss import InMemoryVectorStore


@dataclass
class RetrievedChunk:
    chunk: DocumentChunk
    semantic_score: float
    lexical_score: float
    metadata_score: float
    final_score: float


class HybridRetriever:
    def __init__(
        self,
        vector_store: InMemoryVectorStore,
        embedding_service: EmbeddingService,
        query_cache: Optional[dict] = None,
        semantic_weight: Optional[float] = None,
        lexical_weight: Optional[float] = None,
        metadata_weight: Optional[float] = None,
    ) -> None:
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.query_cache: dict = query_cache if query_cache is not None else {}
        self.semantic_weight = (
            semantic_weight if semantic_weight is not None else float(os.getenv("RETRIEVAL_SEMANTIC_WEIGHT", "0.65"))
        )
        self.lexical_weight = (
            lexical_weight if lexical_weight is not None else float(os.getenv("RETRIEVAL_LEXICAL_WEIGHT", "0.25"))
        )
        self.metadata_weight = (
            metadata_weight if metadata_weight is not None else float(os.getenv("RETRIEVAL_METADATA_WEIGHT", "0.10"))
        )

    def _embed_query_cached(self, query: str):
        if query in self.query_cache:
            return self.query_cache[query]
        embedding = self.embedding_service.embed_query(query)
        self.query_cache[query] = embedding
        return embedding

    def retrieve(
        self,
        query: str,
        top_k: int,
        section: str = "",
        aliases: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """Retrieve the top_k chunks for `query`, scored by the weighted hybrid formula."""

        if len(self.vector_store) == 0:
            return []

        query_embedding = self._embed_query_cached(query)
        semantic_hits = self.vector_store.search(query_embedding, top_k=len(self.vector_store))

        scored: list[RetrievedChunk] = []
        for chunk, semantic_similarity in semantic_hits:
            lex_score = lexical_score(query, chunk.text, aliases)
            meta_score = metadata_score(section, chunk.document_type) if section else 0.0
            final = (
                self.semantic_weight * semantic_similarity
                + self.lexical_weight * lex_score
                + self.metadata_weight * meta_score
            )
            scored.append(
                RetrievedChunk(
                    chunk=chunk,
                    semantic_score=semantic_similarity,
                    lexical_score=lex_score,
                    metadata_score=meta_score,
                    final_score=final,
                )
            )

        scored.sort(key=lambda r: r.final_score, reverse=True)
        return scored[:top_k]

    def retrieve_multi(
        self,
        queries: list[str],
        top_k: int,
        section: str = "",
        aliases: Optional[list[str]] = None,
        max_union: Optional[int] = None,
    ) -> list[RetrievedChunk]:
        """Run several queries, union the results, and deduplicate by chunk_id
        (spec section 15) - keeping each chunk's highest-scoring appearance.
        The union is capped at RETRIEVAL_MAX_UNION_CHUNKS (spec section 16),
        so a scalar group's single query and a collection group's multi-query
        union both stay bounded regardless of how many queries were run."""

        best_by_chunk_id: dict[str, RetrievedChunk] = {}
        for query in queries:
            for result in self.retrieve(query, top_k=top_k, section=section, aliases=aliases):
                existing = best_by_chunk_id.get(result.chunk.chunk_id)
                if existing is None or result.final_score > existing.final_score:
                    best_by_chunk_id[result.chunk.chunk_id] = result

        ranked = sorted(best_by_chunk_id.values(), key=lambda r: r.final_score, reverse=True)
        cap = max_union if max_union is not None else int(os.getenv("RETRIEVAL_MAX_UNION_CHUNKS", "20"))
        return ranked[:cap]
