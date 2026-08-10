"""Structure-aware PDF parsing: block-based (not flat page text).

Reuses the existing OCR fallback in services/ocr_reader.py rather than
reimplementing it - only the page/region iteration is new here.
"""

from __future__ import annotations

import logging
from pathlib import Path

import fitz  # PyMuPDF

from services import ocr_reader
from services.rag.parsing.base import LogicalRegion
from services.rag.parsing.doc_type_classifier import classify_document_type

logger = logging.getLogger(__name__)


def parse_pdf(path: Path, document_id: str) -> tuple[list[LogicalRegion], str]:
    document_name = path.name

    try:
        doc = fitz.open(path)
    except Exception as exc:
        logger.error("Failed to open PDF '%s': %s", document_name, exc)
        return [], "unknown"

    regions: list[LogicalRegion] = []
    sample_parts: list[str] = []

    try:
        for page_index in range(len(doc)):
            page_number = page_index + 1
            try:
                page = doc.load_page(page_index)
                blocks = page.get_text("blocks")
            except Exception as exc:
                logger.warning("Failed to read page %s of '%s': %s", page_number, document_name, exc)
                continue

            block_texts = [b[4].strip() for b in blocks if len(b) >= 5 and b[4].strip()]
            extraction_method = "native"

            if not block_texts and ocr_reader.is_ocr_available():
                ocr_text = ocr_reader.ocr_page(page)
                if ocr_text:
                    block_texts = [ocr_text]
                    extraction_method = "ocr"

            if not block_texts:
                continue

            page_text = "\n\n".join(block_texts)
            regions.append(
                LogicalRegion(text=page_text, page_number=page_number, extraction_method=extraction_method)
            )
            if len(" ".join(sample_parts)) < 2000:
                sample_parts.append(page_text[:500])
    finally:
        doc.close()

    document_type = classify_document_type(document_name, " ".join(sample_parts))
    return regions, document_type
