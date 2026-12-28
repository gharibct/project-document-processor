"""Governance-publishing extraction: the null-skip rule (never emit a
suggestion with a not-found value) and unknown-key filtering, against a fake
LLM client (no live endpoint needed) - mirrors tests/test_extraction.py's
pattern for the legacy scalar/collection extractors.
"""

from __future__ import annotations

import pytest

from models.governance_models import PromptFieldConfig, PromptGridConfig, PromptGridFieldConfig
from services.rag.extraction.governance_extractor import extract_field_screen, extract_grid
from services.rag.retrieval.hybrid_retriever import HybridRetriever
from services.rag.vector_store.in_memory_faiss import InMemoryVectorStore
from tests.conftest import FakeEmbeddingService, make_chunk


class _FakeLLMClient:
    def __init__(self, response: dict):
        self.response = response
        self.calls = []
        self.max_output_tokens = 2000

    async def extract(self, group_name, prompt, retrieved_chunk_count):
        self.calls.append(group_name)
        return {"parsed": self.response, "input_tokens": 10, "output_tokens": 5, "latency": 0.001, "finish_reason": "stop"}


def _retriever_with_one_chunk(text: str) -> HybridRetriever:
    store = InMemoryVectorStore()
    store.add_chunks([make_chunk("c1", text)], FakeEmbeddingService().embed_documents([text]))
    return HybridRetriever(store, FakeEmbeddingService())


def _field(field_key: str, rag_query: str = "query") -> PromptFieldConfig:
    return PromptFieldConfig(field_key=field_key, section="project_profile", instruction="Extract it.", rag_query=rag_query)


@pytest.mark.asyncio
async def test_extract_field_screen_skips_null_and_empty_values():
    fields = [_field("project_name"), _field("engagement_type")]
    retriever = _retriever_with_one_chunk("Project Name: Falcon Migration")
    llm_client = _FakeLLMClient(
        {
            "fields": [
                {"field_key": "project_name", "value": "Falcon Migration", "confidence": 0.9,
                 "source_document": "doc.txt", "source_location": "p1", "evidence": "Project Name: Falcon Migration"},
                {"field_key": "engagement_type", "value": None, "confidence": 0.0},
            ]
        }
    )

    result = await extract_field_screen("project_profile", fields, retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert [s.field_key for s in result] == ["project_name"]
    assert result[0].value == "Falcon Migration"


@pytest.mark.asyncio
async def test_extract_field_screen_skips_empty_and_literal_null_strings():
    fields = [_field("project_name"), _field("engagement_type"), _field("contract_type")]
    retriever = _retriever_with_one_chunk("Project Name: Falcon Migration")
    llm_client = _FakeLLMClient(
        {
            "fields": [
                {"field_key": "project_name", "value": "Falcon Migration", "confidence": 0.9},
                {"field_key": "engagement_type", "value": "", "confidence": 0.5},
                {"field_key": "contract_type", "value": "null", "confidence": 0.5},
            ]
        }
    )

    result = await extract_field_screen("project_profile", fields, retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert [s.field_key for s in result] == ["project_name"]


@pytest.mark.asyncio
async def test_extract_field_screen_skips_no_value_placeholder_phrases():
    # Observed against the real local model: it sometimes fills an
    # unsupported field with a placeholder phrase instead of omitting it or
    # returning null - these must be filtered exactly like a real null.
    fields = [_field("project_name"), _field("engagement_type"), _field("contract_type"), _field("project_owned")]
    retriever = _retriever_with_one_chunk("Project Name: Falcon Migration")
    llm_client = _FakeLLMClient(
        {
            "fields": [
                {"field_key": "project_name", "value": "Falcon Migration", "confidence": 0.9},
                {"field_key": "engagement_type", "value": "Not specified", "confidence": 0.0},
                {"field_key": "contract_type", "value": "N/A", "confidence": 0.0},
                {"field_key": "project_owned", "value": "Unknown", "confidence": 0.0},
            ]
        }
    )

    result = await extract_field_screen("project_profile", fields, retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert [s.field_key for s in result] == ["project_name"]


@pytest.mark.asyncio
async def test_extract_field_screen_drops_unknown_field_key():
    fields = [_field("project_name")]
    retriever = _retriever_with_one_chunk("Project Name: Falcon Migration")
    llm_client = _FakeLLMClient(
        {"fields": [{"field_key": "not_a_configured_field", "value": "sneaky", "confidence": 0.9}]}
    )

    result = await extract_field_screen("project_profile", fields, retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert result == []


@pytest.mark.asyncio
async def test_extract_field_screen_skips_llm_call_when_no_evidence():
    fields = [_field("project_name")]
    empty_retriever = HybridRetriever(InMemoryVectorStore(), FakeEmbeddingService())
    llm_client = _FakeLLMClient({"fields": []})

    result = await extract_field_screen("project_profile", fields, empty_retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert result == []
    assert llm_client.calls == []


def _grid() -> PromptGridConfig:
    return PromptGridConfig(
        grid_key="risks",
        section="risks",
        instruction="Extract every risk.",
        rag_query="project risks",
        fields=[
            PromptGridFieldConfig(field_key="risk_title", instruction="Extract the title."),
            PromptGridFieldConfig(field_key="risk_category", instruction="Extract the category."),
            PromptGridFieldConfig(field_key="probability", instruction="Extract the probability."),
        ],
    )


@pytest.mark.asyncio
async def test_extract_grid_drops_row_with_no_supported_columns():
    retriever = _retriever_with_one_chunk("Procurement delay is a risk.")
    llm_client = _FakeLLMClient(
        {
            "rows": [
                {"values": {"risk_title": "Procurement Delay", "risk_category": "Operational", "probability": "High"},
                 "confidence": 0.8, "source_document": "doc.txt", "source_location": "p1", "evidence": "..."},
                {"values": {"risk_title": None, "risk_category": None, "probability": None}, "confidence": 0.0},
            ]
        }
    )

    result = await extract_grid(_grid(), retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert len(result) == 1
    assert result[0].values["risk_title"] == "Procurement Delay"


@pytest.mark.asyncio
async def test_extract_grid_keeps_only_supported_columns_and_unknown_keys_within_a_row():
    retriever = _retriever_with_one_chunk("Procurement delay is a risk.")
    llm_client = _FakeLLMClient(
        {
            "rows": [
                {
                    "values": {
                        "risk_title": "Procurement Delay",
                        "risk_category": None,
                        "probability": "High",
                        "risk_status": "Open",  # not a configured column for this grid - must be dropped
                    },
                    "confidence": 0.7,
                }
            ]
        }
    )

    result = await extract_grid(_grid(), retriever, llm_client, None, top_k=5, max_evidence_tokens=1000)

    assert len(result) == 1
    assert result[0].values == {"risk_title": "Procurement Delay", "probability": "High"}
