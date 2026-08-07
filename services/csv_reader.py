"""Reads CSV files into a single text chunk."""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from services.document_types import DocumentReadResult, split_into_chunks

logger = logging.getLogger(__name__)


def _read_rows(path: Path) -> list[list[str]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f))
    except UnicodeDecodeError:
        with path.open("r", encoding="latin-1", newline="") as f:
            return list(csv.reader(f))


def read_csv(path: Path) -> DocumentReadResult:
    """Read a CSV file, joining non-empty rows into a single text chunk (page_number=1)."""

    document_name = path.name

    try:
        rows = _read_rows(path)
    except Exception as exc:
        logger.error("Failed to read CSV file '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    lines = []
    for row in rows:
        cells = [cell.strip() for cell in row if cell and cell.strip()]
        if cells:
            lines.append(" | ".join(cells))
    text = "\n".join(lines).strip()

    if not text:
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks = split_into_chunks(document_name, page_number=1, text=text)
    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=True)
