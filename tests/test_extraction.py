"""Extraction group building, and scalar/collection extraction end-to-end
against a fake LLM client (no live endpoint needed).
"""

from __future__ import annotations

import numpy as np
import pytest

from services.rag.extraction.collection_extractor import extract_collection_group
from services.rag.extraction.group_builder import build_extraction_groups
from services.rag.extraction.scalar_extractor import extract_scalar_group
from services.rag.retrieval.hybrid_retriever import HybridRetriever
from services.rag.vector_store.in_memory_faiss import InMemoryVectorStore
from tests.conftest import FakeEmbeddingService, make_chunk, make_field_config


def test_group_builder_groups_by_section_not_hardcoded():
    fields = [
        make_field_config("a", section="custom_section_x"),
        make_field_config("b", section="custom_section_x"),
        make_field_config("c", section="custom_section_y"),
    ]
    groups = build_extraction_groups(fields)
    names = {g.name for g in groups}
    assert "custom_section_x" in names
    assert "custom_section_y" in names


def test_group_builder_splits_scalar_and_collection_in_same_section():
    fields = [
        make_field_config("scalar_field", section="mixed", multiple=False),
        make_field_config("array_field", section="mixed", multiple=True),
    ]
    groups = build_extraction_groups(fields)
    assert len(groups) == 2
    scalar_group = next(g for g in groups if not g.is_collection)
    collection_group = next(g for g in groups if g.is_collection)
    assert scalar_group.fields[0].field_key == "scalar_field"
    assert collection_group.fields[0].field_key == "array_field"


def test_group_builder_does_not_create_one_group_per_field():
    # 5 fields in one section should be ONE group, not 5 (spec section 4).
    fields = [make_field_config(f"f{i}", section="one_section") for i in range(5)]
    groups = build_extraction_groups(fields)
    assert len(groups) == 1
    assert len(groups[0].fields) == 5


class _FakeLLMClient:
    def __init__(self, response: dict):
        self.response = response
        self.calls = []

    async def extract(self, group_name, prompt, retrieved_chunk_count):
        self.calls.append(group_name)
        return {"parsed": self.response, "input_tokens": 10, "output_tokens": 5, "latency": 0.001, "finish_reason": "stop"}


def _retriever_with_one_chunk(text: str) -> HybridRetriever:
    store = InMemoryVectorStore()
    store.add_chunks([make_chunk("c1", text)], FakeEmbeddingService().embed_documents([text]))
    return HybridRetriever(store, FakeEmbeddingService())


@pytest.mark.asyncio
async def test_extract_scalar_group_reconciles_llm_response():
    group = build_extraction_groups([make_field_config("project_name", section="overview")])[0]
    retriever = _retriever_with_one_chunk("Project Name: Falcon Migration")
    llm_client = _FakeLLMClient(
        {
            "fields": [
                {
                    "field_key": "project_name",
                    "value": "Falcon Migration",
                    "confidence": 0.9,
                    "extraction_type": "explicit",
                    "value_status": "approved",
                    "sources": [{"document": "doc.txt", "location": "whole document", "source_text": "Project Name: Falcon Migration"}],
                    "alternative_values": [],
                    "requires_review": False,
                }
            ]
        }
    )

    result = await extract_scalar_group(group, retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert "project_name" in result
    assert result["project_name"].selected_value == "Falcon Migration"
    assert llm_client.calls == [group.name]


@pytest.mark.asyncio
async def test_extract_scalar_group_skips_llm_call_when_no_evidence():
    group = build_extraction_groups([make_field_config("project_name", section="overview")])[0]
    empty_retriever = HybridRetriever(InMemoryVectorStore(), FakeEmbeddingService())
    llm_client = _FakeLLMClient({"fields": []})

    result = await extract_scalar_group(group, empty_retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert result == {}
    assert llm_client.calls == []  # no LLM call made when there's nothing to send


@pytest.mark.asyncio
async def test_extract_collection_group_returns_deduplicated_items():
    group = build_extraction_groups([make_field_config("risks", section="raido", multiple=True)])[0]
    retriever = _retriever_with_one_chunk("Cybersecurity approval may delay UAT")
    llm_client = _FakeLLMClient(
        {
            "fields": [
                {
                    "field_key": "risks",
                    "items": [
                        {"value": "Cybersecurity approval may delay UAT", "confidence": 0.9, "extraction_type": "explicit", "sources": []},
                        {"value": "Data quality issues", "confidence": 0.7, "extraction_type": "explicit", "sources": []},
                    ],
                }
            ]
        }
    )

    result = await extract_collection_group(group, retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert "risks" in result
    assert len(result["risks"].selected_value) == 2
