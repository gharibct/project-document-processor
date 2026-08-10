"""Temporary in-memory vector store for one processing request.

Uses a flat (brute-force) FAISS index - exact search is plenty fast for the
few hundred chunks typical of one request (10-15 documents), so there is no
need for an approximate index (IVF/HNSW). Embeddings are expected to already
be L2-normalized (EmbeddingService does this), so inner product == cosine
similarity.
"""

from __future__ import annotations

from typing import Optional

import faiss
import numpy as np

from services.rag.chunking.models import DocumentChunk


class InMemoryVectorStore:
    """Maps FAISS vector positions back to the DocumentChunk they came from."""

    def __init__(self) -> None:
        self._index: Optional[faiss.IndexFlatIP] = None
        self._chunks: list[DocumentChunk] = []
        self._dimension: Optional[int] = None

    def add_chunks(self, chunks: list[DocumentChunk], embeddings: np.ndarray) -> None:
        if not chunks:
            return
        if embeddings.shape[0] != len(chunks):
            raise ValueError("Number of embeddings must match number of chunks.")

        if self._index is None:
            self._dimension = embeddings.shape[1]
            self._index = faiss.IndexFlatIP(self._dimension)
        elif embeddings.shape[1] != self._dimension:
            raise ValueError(
                f"Embedding dimension mismatch: index expects {self._dimension}, got {embeddings.shape[1]}"
            )

        self._index.add(np.ascontiguousarray(embeddings, dtype=np.float32))
        self._chunks.extend(chunks)

    def search(self, query_embedding: np.ndarray, top_k: int) -> list[tuple[DocumentChunk, float]]:
        if self._index is None or self._index.ntotal == 0:
            return []

        query = np.ascontiguousarray(query_embedding.reshape(1, -1), dtype=np.float32)
        top_k = min(top_k, self._index.ntotal)
        scores, indices = self._index.search(query, top_k)

        results: list[tuple[DocumentChunk, float]] = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1:
                continue
            results.append((self._chunks[idx], float(score)))
        return results

    def clear(self) -> None:
        self._index = None
        self._chunks = []
        self._dimension = None

    def __len__(self) -> int:
        return len(self._chunks)
