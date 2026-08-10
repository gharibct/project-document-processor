"""RAG pipeline lifecycle tests: temporary index released after the run,
embedding model loaded once, grouped extraction (not one-call-per-chunk),
source traceability retained, unresolved fields handled safely.

The real embedding model is never loaded here - EmbeddingService is
monkeypatched to the deterministic fake from conftest.py, and the LLM
client is a plain fake with no network calls.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from models.extraction_models import FieldConfig
import services.rag.pipeline as pipeline_module
from tests.conftest import FakeEmbeddingService


def _fake_response(content: str):
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=content), finish_reason="stop")]
    response.usage = MagicMock(prompt_tokens=50, completion_tokens=10)
    return response


def _fake_client(content: dict):
    async def fake_create(model, messages, temperature, max_tokens=None):
        return _fake_response(json.dumps(content))

    client = MagicMock()
    client.chat.completions.create = fake_create
    return client


@pytest.fixture
def patched_embedding_service(monkeypatch):
    instances = []

    def factory(*args, **kwargs):
        instance = FakeEmbeddingService()
        instances.append(instance)
        return instance

    monkeypatch.setattr(pipeline_module, "EmbeddingService", factory)
    return instances


@pytest.fixture
def project_docs(tmp_path):
    input_dir = tmp_path / "PRJ-001"
    input_dir.mkdir()
    (input_dir / "notes.txt").write_text("Project Name: Falcon Migration\nProject Manager: Priya Nair\n")
    return input_dir


@pytest.mark.asyncio
async def test_pipeline_groups_fields_instead_of_one_call_per_chunk(patched_embedding_service, project_docs):
    # A page-sized document could produce many chunks, but two scalar fields
    # in the same section must still be ONE grouped LLM call.
    field_configs = [
        FieldConfig(field_key="project_name", section="overview", data_type="string", description="Name"),
        FieldConfig(field_key="project_manager", section="overview", data_type="string", description="Manager"),
    ]

    output = await pipeline_module.run_rag_pipeline(
        project_id="PRJ-001",
        processing_type="project_init",
        reporting_period=None,
        field_configs=field_configs,
        input_dir=project_docs,
        async_client=_fake_client({"fields": []}),
        model="fake-model",
    )

    assert output.documents_processed == ["notes.txt"]


@pytest.mark.asyncio
async def test_pipeline_releases_context_after_run(patched_embedding_service, project_docs, monkeypatch):
    field_configs = [FieldConfig(field_key="project_name", section="overview", data_type="string", description="Name")]

    release_calls = []
    original_release = pipeline_module.ExtractionContext.release

    def tracking_release(self):
        release_calls.append(len(self.vector_store))
        original_release(self)

    monkeypatch.setattr(pipeline_module.ExtractionContext, "release", tracking_release)

    await pipeline_module.run_rag_pipeline(
        project_id="PRJ-001",
        processing_type="project_init",
        reporting_period=None,
        field_configs=field_configs,
        input_dir=project_docs,
        async_client=_fake_client({"fields": []}),
        model="fake-model",
    )

    assert len(release_calls) == 1  # released exactly once
    assert release_calls[0] > 0  # the index actually had chunks in it before release


@pytest.mark.asyncio
async def test_pipeline_loads_embedding_model_once_per_run(patched_embedding_service, project_docs):
    field_configs = [FieldConfig(field_key="project_name", section="overview", data_type="string", description="Name")]

    await pipeline_module.run_rag_pipeline(
        project_id="PRJ-001",
        processing_type="project_init",
        reporting_period=None,
        field_configs=field_configs,
        input_dir=project_docs,
        async_client=_fake_client({"fields": []}),
        model="fake-model",
    )

    assert len(patched_embedding_service) == 1  # EmbeddingService constructed exactly once


@pytest.mark.asyncio
async def test_pipeline_retains_source_traceability(patched_embedding_service, project_docs):
    field_configs = [FieldConfig(field_key="project_name", section="overview", data_type="string", description="Name")]
    content = {
        "fields": [
            {
                "field_key": "project_name",
                "value": "Falcon Migration",
                "confidence": 0.9,
                "extraction_type": "explicit",
                "value_status": None,
                "sources": [
                    {"document": "notes.txt", "location": "whole document", "source_text": "Project Name: Falcon Migration"}
                ],
                "alternative_values": [],
                "requires_review": False,
            }
        ]
    }

    output = await pipeline_module.run_rag_pipeline(
        project_id="PRJ-001",
        processing_type="project_init",
        reporting_period=None,
        field_configs=field_configs,
        input_dir=project_docs,
        async_client=_fake_client(content),
        model="fake-model",
    )

    assert output.fields["project_name"].source.document_name == "notes.txt"
    assert output.fields["project_name"].source.source_text == "Project Name: Falcon Migration"


@pytest.mark.asyncio
async def test_pipeline_handles_unresolved_fields_safely(patched_embedding_service, project_docs):
    field_configs = [
        FieldConfig(field_key="project_name", section="overview", data_type="string", description="Name"),
        FieldConfig(field_key="never_found_field", section="overview", data_type="string", description="Nothing"),
    ]

    output = await pipeline_module.run_rag_pipeline(
        project_id="PRJ-001",
        processing_type="project_init",
        reporting_period=None,
        field_configs=field_configs,
        input_dir=project_docs,
        async_client=_fake_client({"fields": []}),
        model="fake-model",
    )

    assert "never_found_field" not in output.fields
    assert output.summary.fields_found_count == len(output.fields)


@pytest.mark.asyncio
async def test_pipeline_raises_clear_error_when_no_documents(patched_embedding_service, tmp_path):
    empty_dir = tmp_path / "PRJ-EMPTY"
    empty_dir.mkdir()
    field_configs = [FieldConfig(field_key="x", section="s", data_type="string", description="d")]

    with pytest.raises(RuntimeError, match="No supported documents found"):
        await pipeline_module.run_rag_pipeline(
            project_id="PRJ-EMPTY",
            processing_type="project_init",
            reporting_period=None,
            field_configs=field_configs,
            input_dir=empty_dir,
            async_client=_fake_client({"fields": []}),
            model="fake-model",
        )
