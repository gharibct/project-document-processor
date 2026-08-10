"""Fallback parsing for formats without a dedicated structure-aware RAG parser.

Reuses the existing legacy readers (services/document_reader.py) for pptx,
csv, eml/msg, and standalone images, wrapping their flattened per-location
text as logical regions - so every currently supported input format keeps
working under the RAG pipeline too, not just the four formats the RAG spec
explicitly covers (xlsx/docx/pdf/txt).
"""

from __future__ import annotations

from pathlib import Path

from services.document_reader import read_document
from services.rag.parsing.base import LogicalRegion
from services.rag.parsing.doc_type_classifier import classify_document_type


def parse_via_legacy_reader(path: Path, document_id: str) -> tuple[list[LogicalRegion], str]:
    result = read_document(path)
    if not result.has_text:
        return [], "unknown"

    regions = [
        LogicalRegion(
            text=chunk.text,
            page_number=chunk.page_number,
            extraction_method=chunk.extraction_method,
        )
        for chunk in result.chunks
    ]

    sample = " ".join(r.text[:500] for r in regions[:5])
    document_type = classify_document_type(path.name, sample)
    return regions, document_type
