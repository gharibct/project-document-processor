"""The common internal chunk representation used across all RAG parsers/retrieval/extraction."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class DocumentChunk:
    """A logical, source-traceable piece of text from one uploaded document.

    Only the fields relevant to a given source format are populated (e.g. a
    DOCX chunk sets `heading`, an Excel chunk sets `sheet_name`/`cell_range`,
    a transcript chunk sets `timestamp_range`).
    """

    chunk_id: str
    document_id: str
    document_name: str
    document_type: str
    file_type: str
    text: str

    page_number: Optional[int] = None
    sheet_name: Optional[str] = None
    cell_range: Optional[str] = None
    heading: Optional[str] = None
    paragraph_range: Optional[str] = None
    timestamp_range: Optional[str] = None

    metadata: dict[str, Any] = field(default_factory=dict)
