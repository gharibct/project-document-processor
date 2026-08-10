"""Structure-aware Word (.docx) parsing: preserves true paragraph/table document order.

python-docx's `document.paragraphs` and `document.tables` lose the original
interleaving, so this iterates the raw XML body in document order instead.
Chunks are section-oriented, keyed by the nearest preceding Heading style.
Tables are kept whole within their section rather than split mid-table.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from services.rag.parsing.base import LogicalRegion
from services.rag.parsing.doc_type_classifier import classify_document_type

logger = logging.getLogger(__name__)


def _iter_block_items(document: Document):
    """Yield Paragraph/Table objects in true document order."""

    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield Table(child, document)


def _table_to_text(table: Table) -> Optional[str]:
    lines = ["TABLE:"]
    for row in table.rows:
        row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
        if row_text:
            lines.append(row_text)
    return "\n".join(lines) if len(lines) > 1 else None


def parse_docx(path: Path, document_id: str) -> tuple[list[LogicalRegion], str]:
    document_name = path.name

    try:
        document = Document(str(path))
    except Exception as exc:
        logger.error("Failed to open Word document '%s': %s", document_name, exc)
        return [], "unknown"

    regions: list[LogicalRegion] = []
    sample_parts: list[str] = []
    current_heading: Optional[str] = None
    current_lines: list[str] = []

    def flush() -> None:
        if not current_lines:
            return
        text = "\n\n".join(current_lines)
        header = f"SECTION: {current_heading}\n\n" if current_heading else ""
        regions.append(LogicalRegion(text=header + text, heading=current_heading))
        if len(" ".join(sample_parts)) < 2000:
            sample_parts.append(text[:500])

    for block in _iter_block_items(document):
        if isinstance(block, Paragraph):
            style_name = block.style.name if block.style else ""
            is_heading = bool(style_name) and style_name.lower().startswith("heading")
            if is_heading and block.text.strip():
                flush()
                current_heading = block.text.strip()
                current_lines = []
                continue
            if block.text.strip():
                current_lines.append(block.text.strip())
        elif isinstance(block, Table):
            table_text = _table_to_text(block)
            if table_text:
                current_lines.append(table_text)

    flush()

    document_type = classify_document_type(document_name, " ".join(sample_parts))
    return regions, document_type
