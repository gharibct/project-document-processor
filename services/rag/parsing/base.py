"""Shared parser types and the region-to-chunk conversion used by every format-specific parser."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from services.rag.chunking.chunker import split_text_into_token_chunks
from services.rag.chunking.models import DocumentChunk


@dataclass
class LogicalRegion:
    """A structurally-meaningful piece of a document, before token-based chunking."""

    text: str
    page_number: Optional[int] = None
    sheet_name: Optional[str] = None
    cell_range: Optional[str] = None
    heading: Optional[str] = None
    paragraph_range: Optional[str] = None
    timestamp_range: Optional[str] = None
    extraction_method: str = "native"  # "native" or "ocr" (PDF only)


def regions_to_chunks(
    regions: list[LogicalRegion],
    document_id: str,
    document_name: str,
    document_type: str,
    file_type: str,
    target_tokens: int,
    overlap_tokens: int,
    max_tokens: int,
) -> list[DocumentChunk]:
    """Token-chunk every region, preserving its structural metadata on every resulting chunk."""

    chunks: list[DocumentChunk] = []
    for region in regions:
        pieces = split_text_into_token_chunks(region.text, target_tokens, overlap_tokens, max_tokens)
        for piece in pieces:
            chunks.append(
                DocumentChunk(
                    chunk_id=uuid.uuid4().hex,
                    document_id=document_id,
                    document_name=document_name,
                    document_type=document_type,
                    file_type=file_type,
                    text=piece,
                    page_number=region.page_number,
                    sheet_name=region.sheet_name,
                    cell_range=region.cell_range,
                    heading=region.heading,
                    paragraph_range=region.paragraph_range,
                    timestamp_range=region.timestamp_range,
                    metadata={"extraction_method": region.extraction_method},
                )
            )
    return chunks
