"""Pydantic models shared across the extraction pipeline."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class FieldConfig(BaseModel):
    """A single configurable field definition loaded from the config JSON files."""

    field_key: str
    section: str
    data_type: str
    description: str
    multiple: bool = False
    allow_inference: bool = False


class ExtractedField(BaseModel):
    """A single field value extracted by the LLM from one document chunk."""

    field_key: str
    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    extraction_type: str  # "explicit" or "inferred"
    value_status: Optional[str] = None  # tentative/proposed/approved/revised/cancelled/rejected
    source_text: str


class ChunkExtractionResult(BaseModel):
    """All fields extracted from a single document chunk (one page or part of a page)."""

    document_name: str
    page_number: int
    fields: list[ExtractedField] = Field(default_factory=list)


class SourceRef(BaseModel):
    document_name: str
    page_number: int
    source_text: str


class AlternateValue(BaseModel):
    value: Any
    document_name: str
    page_number: int
    confidence: float


class MergedField(BaseModel):
    """The result of merging every candidate value found for one field_key."""

    field_key: str
    selected_value: Any
    confidence: float
    conflict: bool
    manual_review_required: bool
    selection_reason: str
    source: SourceRef
    alternate_values: list[AlternateValue] = Field(default_factory=list)


class UnprocessedDocument(BaseModel):
    document_name: str
    reason: str


class Summary(BaseModel):
    documents_processed_count: int
    fields_found_count: int
    conflict_count: int
    manual_review_count: int


class FinalOutput(BaseModel):
    """The complete consolidated result written to the output JSON file."""

    project_id: str
    processing_type: str
    reporting_period: Optional[str] = None
    generated_at: str
    documents_processed: list[str]
    unprocessed_documents: list[UnprocessedDocument]
    summary: Summary
    sections: dict[str, dict[str, MergedField]]
    fields: dict[str, MergedField]
