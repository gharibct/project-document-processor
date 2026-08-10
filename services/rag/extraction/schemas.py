"""Pydantic models for the raw (pre-reconciliation) LLM response shapes used by
the grouped scalar/collection extraction prompts (spec sections 22-23)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class EvidenceSourceRef(BaseModel):
    document: str
    location: str = ""
    source_text: str = ""


class ScalarLLMResult(BaseModel):
    field_key: str
    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    extraction_type: str
    value_status: Optional[str] = None
    sources: list[EvidenceSourceRef] = Field(default_factory=list)
    alternative_values: list[dict] = Field(default_factory=list)
    requires_review: bool = False


class CollectionItemLLMResult(BaseModel):
    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    extraction_type: str
    sources: list[EvidenceSourceRef] = Field(default_factory=list)


class CollectionFieldLLMResult(BaseModel):
    field_key: str
    items: list[CollectionItemLLMResult] = Field(default_factory=list)
