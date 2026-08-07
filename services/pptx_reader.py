"""Reads PowerPoint (.pptx) presentations into text chunks, one per slide."""

from __future__ import annotations

import logging
from pathlib import Path

from pptx import Presentation

from services.document_types import DocumentReadResult, PageChunk, split_into_chunks

logger = logging.getLogger(__name__)


def _slide_text(slide) -> str:
    lines: list[str] = []

    for shape in slide.shapes:
        if shape.has_text_frame:
            for paragraph in shape.text_frame.paragraphs:
                line = "".join(run.text for run in paragraph.runs).strip()
                if line:
                    lines.append(line)
        if shape.has_table:
            for row in shape.table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    lines.append(row_text)

    if slide.has_notes_slide:
        notes = (slide.notes_slide.notes_text_frame.text or "").strip()
        if notes:
            lines.append(f"[Speaker notes] {notes}")

    return "\n".join(lines).strip()


def read_pptx(path: Path) -> DocumentReadResult:
    """Extract slide text (including tables and speaker notes), one chunk-group per slide."""

    document_name = path.name

    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        logger.error("Failed to open PowerPoint file '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks: list[PageChunk] = []
    for slide_index, slide in enumerate(presentation.slides, start=1):
        text = _slide_text(slide)
        if not text:
            continue
        chunks.extend(split_into_chunks(document_name, slide_index, text))

    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=len(chunks) > 0)
