"""Reads standalone scanned image files (e.g. a scanned page saved as .png/.jpg) via OCR."""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from services import ocr_reader
from services.document_types import DocumentReadResult, split_into_chunks

logger = logging.getLogger(__name__)


def read_image(path: Path) -> DocumentReadResult:
    """OCR a standalone image file into a single text chunk (page_number=1)."""

    document_name = path.name

    if not ocr_reader.is_ocr_available():
        return DocumentReadResult(
            document_name=document_name,
            chunks=[],
            has_text=False,
            reason="OCR unavailable (Tesseract not installed)",
        )

    try:
        image = Image.open(path).convert("RGB")
    except Exception as exc:
        logger.error("Failed to open image '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    text = ocr_reader.ocr_image(image)
    if not text:
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks = split_into_chunks(document_name, page_number=1, text=text, extraction_method="ocr")
    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=True)
