"""OCR fallback for PDF pages with no extractable text layer (e.g. scanned pages)."""

from __future__ import annotations

import logging
import os

import fitz  # PyMuPDF
import pytesseract
from PIL import Image

logger = logging.getLogger(__name__)

# ~216 DPI (72 * 3). A reasonable accuracy/speed default for Tesseract.
OCR_RENDER_MATRIX = fitz.Matrix(3, 3)

_ocr_available: bool | None = None

tesseract_cmd = os.getenv("TESSERACT_CMD")
if tesseract_cmd:
    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd


def is_ocr_available() -> bool:
    """Check once whether the Tesseract binary is reachable, caching the result."""

    global _ocr_available
    if _ocr_available is not None:
        return _ocr_available

    try:
        pytesseract.get_tesseract_version()
        _ocr_available = True
    except Exception as exc:
        logger.warning(
            "OCR unavailable: Tesseract binary not found (%s). Install Tesseract or set "
            "TESSERACT_CMD to its executable path. Scanned pages will be skipped.",
            exc,
        )
        _ocr_available = False

    return _ocr_available


def ocr_image(image: Image.Image) -> str:
    """Run OCR on a PIL image. Returns "" on any failure."""

    try:
        return (pytesseract.image_to_string(image) or "").strip()
    except Exception as exc:
        logger.warning("OCR failed: %s", exc)
        return ""


def ocr_page(page: fitz.Page) -> str:
    """Render a PDF page to an image and run OCR on it. Returns "" on any failure."""

    try:
        pixmap = page.get_pixmap(matrix=OCR_RENDER_MATRIX)
        image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
    except Exception as exc:
        logger.warning("OCR failed for page %s: %s", page.number + 1, exc)
        return ""
    return ocr_image(image)
