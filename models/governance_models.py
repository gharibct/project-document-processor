"""Models for the governance-publishing path: the config shape loaded from
config/project_prompts.json, and the suggestion objects built from its
extraction results, shaped to drop directly into the ProjectGovernance
backend's ai-suggestions / ai-row-suggestions ingest payloads (see
services/governance_publisher.py).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field


class PromptFieldConfig(BaseModel):
    """One normal (scalar) field from project_prompts.json."""

    field_key: str
    section: str
    instruction: str
    rag_query: str
    allow_inference: bool = False


class PromptGridFieldConfig(BaseModel):
    """One column definition inside a grid entry."""

    field_key: str
    instruction: str


class PromptGridConfig(BaseModel):
    """One grid (row-producing) entry from project_prompts.json."""

    grid_key: str
    section: str
    instruction: str
    rag_query: str
    allow_inference: bool = False
    fields: list[PromptGridFieldConfig]


class PromptConfig(BaseModel):
    fields: list[PromptFieldConfig] = Field(default_factory=list)
    grids: list[PromptGridConfig] = Field(default_factory=list)


class ConfigurationError(RuntimeError):
    """Raised when config/project_prompts.json is missing or invalid."""


def load_prompt_config(path: Path) -> PromptConfig:
    if not path.exists():
        raise ConfigurationError(f"Prompt configuration file not found: {path}")

    try:
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"Invalid JSON in configuration file '{path}': {exc}") from exc

    try:
        return PromptConfig(**raw)
    except Exception as exc:
        raise ConfigurationError(f"Invalid prompt configuration in '{path}': {exc}") from exc


class FieldSuggestion(BaseModel):
    """One AiFieldSuggestionIn-shaped result, ready to post to
    POST /projects/{project_id}/ai-suggestions."""

    field_key: str
    value: str
    confidence: float = Field(ge=0.0, le=1.0)
    source_document: Optional[str] = None
    source_location: Optional[str] = None
    evidence: Optional[str] = None


class RowSuggestion(BaseModel):
    """One AiRowSuggestionIn-shaped result, ready to post to
    POST /projects/{project_id}/ai-row-suggestions."""

    values: dict[str, str]
    match_key: Optional[str] = None
    confidence: float = Field(ge=0.0, le=1.0)
    source_document: Optional[str] = None
    source_location: Optional[str] = None
    evidence: Optional[str] = None


class GovernanceExtractionResult(BaseModel):
    """Suggestions grouped by target screen, ready for governance_publisher."""

    field_suggestions: dict[str, list[FieldSuggestion]] = Field(default_factory=dict)
    row_suggestions: dict[str, list[RowSuggestion]] = Field(default_factory=dict)
