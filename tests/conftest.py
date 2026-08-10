"""Shared pytest fixtures for the RAG pipeline test suite.

Everything here is fake/deterministic - no real embedding model is loaded
and no live LLM endpoint is contacted, so the suite runs without a GPU,
model download, or network access.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from models.extraction_models import FieldConfig
from services.rag.chunking.models import DocumentChunk

EMBEDDING_DIM = 8


class FakeEmbeddingService:
    """Deterministic, hash-based fake embeddings - no real model load."""

    def __init__(self) -> None:
        self.query_calls = 0

    def _vector(self, text: str) -> np.ndarray:
        digest = hashlib.md5(text.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:4], "little")
        rng = np.random.RandomState(seed)
        vec = rng.rand(EMBEDDING_DIM).astype(np.float32)
        return vec / np.linalg.norm(vec)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
        return np.array([self._vector(t) for t in texts], dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        self.query_calls += 1
        return self._vector(text)


@pytest.fixture
def fake_embedding_service() -> FakeEmbeddingService:
    return FakeEmbeddingService()


def make_chunk(chunk_id: str = "c1", text: str = "sample text", **kwargs) -> DocumentChunk:
    defaults = dict(
        document_id="d1",
        document_name="doc.txt",
        document_type="unknown",
        file_type="txt",
    )
    defaults.update(kwargs)
    return DocumentChunk(chunk_id=chunk_id, text=text, **defaults)


def make_field_config(
    field_key: str = "field_a", section: str = "section_a", multiple: bool = False, **kwargs
) -> FieldConfig:
    defaults = dict(data_type="string", description=f"Description of {field_key}")
    defaults.update(kwargs)
    return FieldConfig(field_key=field_key, section=section, multiple=multiple, **defaults)
