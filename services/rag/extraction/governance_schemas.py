"""Raw (pre-filtering) LLM response shapes for the governance-publishing
prompts (services/rag/extraction/governance_prompt_builder.py). Separate
from schemas.py's ScalarLLMResult/CollectionFieldLLMResult, which describe
the legacy FinalOutput-shaped pipeline's results - these describe results
shaped directly for FieldSuggestion/RowSuggestion (models/governance_models.py)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class GovFieldLLMResult(BaseModel):
    field_key: str
    value: Any = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_document: Optional[str] = None
    source_location: Optional[str] = None
    evidence: Optional[str] = None


class GovGridRowLLMResult(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_document: Optional[str] = None
    source_location: Optional[str] = None
    evidence: Optional[str] = None
