"""Reads plain text (.txt) files into a single text chunk."""

from __future__ import annotations

import logging
from pathlib import Path

from services.document_types import DocumentReadResult, split_into_chunks

logger = logging.getLogger(__name__)


def read_txt(path: Path) -> DocumentReadResult:
    """Read a plain text file as a single chunk (page_number=1)."""

    document_name = path.name

    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except UnicodeDecodeError:
        text = path.read_text(encoding="latin-1").strip()
    except Exception as exc:
        logger.error("Failed to read text file '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    if not text:
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks = split_into_chunks(document_name, page_number=1, text=text)
    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=True)
