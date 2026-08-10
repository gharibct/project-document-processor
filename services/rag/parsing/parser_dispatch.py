"""Dispatches to the right structure-aware parser (or the legacy-reader fallback) by file extension."""

from __future__ import annotations

from pathlib import Path

from services.rag.chunking.models import DocumentChunk
from services.rag.parsing.base import LogicalRegion, regions_to_chunks
from services.rag.parsing.docx_parser import parse_docx
from services.rag.parsing.excel_parser import parse_excel
from services.rag.parsing.legacy_fallback import parse_via_legacy_reader
from services.rag.parsing.pdf_parser import parse_pdf
from services.rag.parsing.text_parser import parse_text


def parse_to_regions(path: Path, document_id: str) -> tuple[list[LogicalRegion], str]:
    """Parse one file into logical regions + a classified document_type.

    Uses a dedicated structure-aware parser for .xlsx/.docx/.pdf/.txt; falls
    back to the existing legacy reader (flattened text) for every other
    currently-supported format (.xls, .pptx, .csv, .eml/.msg, images), so
    nothing regresses. (.xls is routed to the legacy xlrd-based reader
    rather than openpyxl, which cannot open the legacy binary format.)
    """

    suffix = path.suffix.lower()

    if suffix == ".xlsx":
        return parse_excel(path, document_id)
    if suffix == ".docx":
        return parse_docx(path, document_id)
    if suffix == ".pdf":
        return parse_pdf(path, document_id)
    if suffix == ".txt":
        return parse_text(path, document_id)

    return parse_via_legacy_reader(path, document_id)


def parse_document(
    path: Path,
    document_id: str,
    target_tokens: int,
    overlap_tokens: int,
    max_tokens: int,
) -> list[DocumentChunk]:
    """Parse one file and token-chunk it into DocumentChunk objects."""

    regions, document_type = parse_to_regions(path, document_id)
    file_type = path.suffix.lower().lstrip(".")
    return regions_to_chunks(
        regions=regions,
        document_id=document_id,
        document_name=path.name,
        document_type=document_type,
        file_type=file_type,
        target_tokens=target_tokens,
        overlap_tokens=overlap_tokens,
        max_tokens=max_tokens,
    )
