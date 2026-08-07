"""Shared data structures and text-chunking helpers used by every document reader."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Maximum characters sent to the LLM per chunk. Large pages/sheets/slides are
# split further; this keeps prompts a predictable size without needing a
# tokenizer dependency.
MAX_CHUNK_CHARS = 4000


@dataclass
class PageChunk:
    """A piece of extractable text tied to one location within a document.

    `page_number` means different things per format: PDF page number, Excel
    sheet number, PowerPoint slide number, or simply 1 for single-location
    formats (Word, CSV, plain text, email).
    """

    document_name: str
    page_number: int
    chunk_index: int
    text: str
    extraction_method: str = "native"  # "native" or "ocr"


@dataclass
class DocumentReadResult:
    document_name: str
    chunks: list[PageChunk] = field(default_factory=list)
    has_text: bool = False
    reason: Optional[str] = None  # populated when has_text is False, if known


def split_into_chunks(
    document_name: str, page_number: int, text: str, extraction_method: str = "native"
) -> list[PageChunk]:
    """Split one location's text (page/sheet/slide/whole file) into manageable chunks."""

    if len(text) <= MAX_CHUNK_CHARS:
        return [
            PageChunk(
                document_name=document_name,
                page_number=page_number,
                chunk_index=0,
                text=text,
                extraction_method=extraction_method,
            )
        ]

    chunks: list[PageChunk] = []
    start = 0
    chunk_index = 0
    while start < len(text):
        end = start + MAX_CHUNK_CHARS
        chunks.append(
            PageChunk(
                document_name=document_name,
                page_number=page_number,
                chunk_index=chunk_index,
                text=text[start:end],
                extraction_method=extraction_method,
            )
        )
        start = end
        chunk_index += 1
    return chunks
