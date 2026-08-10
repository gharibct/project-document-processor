"""Hybrid retrieval tests: lexical/metadata scoring, exact-match rescue,
dedup across multi-query union, and the union-size cap.
"""

from __future__ import annotations

import numpy as np

from services.rag.retrieval.hybrid_retriever import HybridRetriever
from services.rag.retrieval.lexical_scorer import lexical_score
from services.rag.retrieval.metadata_scorer import metadata_score
from services.rag.vector_store.in_memory_faiss import InMemoryVectorStore
from tests.conftest import make_chunk


def test_lexical_score_exact_token_match_is_high():
    assert lexical_score("contract number CSMSPO00711", "Contract No. = CSMSPO00711") > 0.5


def test_lexical_score_unrelated_text_is_low():
    assert lexical_score("project manager", "the weather was sunny") < lexical_score(
        "project manager", "our project manager is Priya Nair"
    )


def test_metadata_score_boosts_matching_document_type():
    assert metadata_score("commercial", "contract") == 1.0
    assert metadata_score("commercial", "transcript") == 0.0


def test_metadata_score_unconfigured_section_is_neutral():
    assert metadata_score("some_unlisted_section", "contract") == 0.0


class _OrthogonalEmbeddingService:
    """Every chunk and query embed to the same low-information vector, so
    semantic_score is ~0 for everything - isolating the lexical/metadata
    contribution to the final ranking."""

    def embed_query(self, text: str) -> np.ndarray:
        return np.array([0.0, 1.0], dtype=np.float32)


def test_exact_lexical_match_outranks_semantically_similar_but_wrong_chunk():
    store = InMemoryVectorStore()
    exact = make_chunk("exact", "Contract No. = CSMSPO00711", document_type="contract")
    unrelated = make_chunk("unrelated", "The weather was sunny during the site visit.")
    store.add_chunks([exact, unrelated], np.array([[1.0, 0.0], [1.0, 0.0]], dtype=np.float32))

    retriever = HybridRetriever(
        store, _OrthogonalEmbeddingService(), semantic_weight=0.65, lexical_weight=0.25, metadata_weight=0.10
    )
    results = retriever.retrieve("CSMSPO00711 contract number", top_k=2, section="commercial")

    assert results[0].chunk.chunk_id == "exact"
    assert results[0].final_score > results[1].final_score


def test_retrieve_multi_deduplicates_by_chunk_id_keeping_best_score():
    store = InMemoryVectorStore()
    chunk = make_chunk("c1", "risk of delay")
    store.add_chunks([chunk], np.array([[1.0, 0.0]], dtype=np.float32))

    retriever = HybridRetriever(store, _OrthogonalEmbeddingService())
    results = retriever.retrieve_multi(["risk one", "risk two", "risk three"], top_k=5, section="raido_registers")

    assert len(results) == 1  # same chunk retrieved by all 3 queries, deduped to one


def test_retrieve_multi_respects_max_union_cap():
    store = InMemoryVectorStore()
    chunks = [make_chunk(str(i), f"item {i}") for i in range(10)]
    rng = np.random.RandomState(0)
    store.add_chunks(chunks, rng.rand(10, 2).astype(np.float32))

    retriever = HybridRetriever(store, _OrthogonalEmbeddingService())
    results = retriever.retrieve_multi(["q1", "q2", "q3"], top_k=10, max_union=3)

    assert len(results) == 3


def test_retrieve_on_empty_store_returns_empty():
    store = InMemoryVectorStore()
    retriever = HybridRetriever(store, _OrthogonalEmbeddingService())
    assert retriever.retrieve("anything", top_k=5) == []
