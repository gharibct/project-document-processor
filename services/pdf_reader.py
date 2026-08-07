"""Reads PDF files page by page and splits the text into manageable chunks."""

from __future__ import annotations

import logging
from pathlib import Path

import fitz  # PyMuPDF

from services import ocr_reader
from services.document_types import DocumentReadResult, PageChunk, split_into_chunks

logger = logging.getLogger(__name__)


def read_pdf(pdf_path: Path) -> DocumentReadResult:
    """Extract text from every page of a PDF, skipping empty pages.

    When a page has no native text layer (e.g. a scanned page), falls back to
    OCR via services.ocr_reader if the Tesseract binary is available. Returns
    a DocumentReadResult with has_text=False when the PDF cannot be opened or
    contains no extractable text at all, even after the OCR fallback.
    """

    document_name = pdf_path.name

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        logger.error("Failed to open PDF '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks: list[PageChunk] = []
    try:
        for page_index in range(len(doc)):
            page_number = page_index + 1
            try:
                page = doc.load_page(page_index)
                text = (page.get_text("text") or "").strip()
            except Exception as exc:
                logger.warning(
                    "Failed to read page %s of '%s': %s", page_number, document_name, exc
                )
                continue

            extraction_method = "native"
            if not text and ocr_reader.is_ocr_available():
                logger.info(
                    "Page %s of '%s' has no text layer, attempting OCR.", page_number, document_name
                )
                text = ocr_reader.ocr_page(page)
                extraction_method = "ocr"

            if not text:
                logger.debug("Skipping empty page %s in '%s'", page_number, document_name)
                continue

            chunks.extend(split_into_chunks(document_name, page_number, text, extraction_method))
    finally:
        doc.close()

    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=len(chunks) > 0)
