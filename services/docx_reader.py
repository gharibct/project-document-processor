"""Reads Word (.docx) documents into text chunks."""

from __future__ import annotations

import logging
from pathlib import Path

import docx

from services.document_types import DocumentReadResult, split_into_chunks

logger = logging.getLogger(__name__)


def read_docx(path: Path) -> DocumentReadResult:
    """Extract paragraph and table text from a .docx file.

    Word does not expose reliable page numbers outside of a rendering
    engine, so the whole document is treated as a single location
    (page_number=1).
    """

    document_name = path.name

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        logger.error("Failed to open Word document '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    lines: list[str] = []
    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            lines.append(paragraph.text.strip())

    for table in document.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_text:
                lines.append(row_text)

    text = "\n".join(lines).strip()
    if not text:
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks = split_into_chunks(document_name, page_number=1, text=text)
    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=True)
