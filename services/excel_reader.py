"""Reads Excel (.xlsx and legacy .xls) workbooks into text chunks, one per sheet."""

from __future__ import annotations

import logging
from pathlib import Path

import openpyxl
import xlrd

from services.document_types import DocumentReadResult, PageChunk, split_into_chunks

logger = logging.getLogger(__name__)


def _rows_to_text(rows: list[list[str]]) -> str:
    lines = []
    for row in rows:
        cells = [cell for cell in row if cell]
        if cells:
            lines.append(" | ".join(cells))
    return "\n".join(lines).strip()


def _read_xlsx(path: Path) -> DocumentReadResult:
    document_name = path.name

    try:
        workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        logger.error("Failed to open Excel workbook '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks: list[PageChunk] = []
    try:
        for sheet_index, sheet in enumerate(workbook.worksheets, start=1):
            rows = [
                [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
                for row in sheet.iter_rows(values_only=True)
            ]
            text = _rows_to_text(rows)
            if not text:
                continue
            chunks.extend(split_into_chunks(document_name, sheet_index, text))
    finally:
        workbook.close()

    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=len(chunks) > 0)


def _read_xls(path: Path) -> DocumentReadResult:
    document_name = path.name

    try:
        workbook = xlrd.open_workbook(str(path))
    except Exception as exc:
        logger.error("Failed to open Excel workbook '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks: list[PageChunk] = []
    for sheet_index in range(workbook.nsheets):
        sheet = workbook.sheet_by_index(sheet_index)
        rows = [
            [str(value).strip() for value in sheet.row_values(row_index) if str(value).strip()]
            for row_index in range(sheet.nrows)
        ]
        text = _rows_to_text(rows)
        if not text:
            continue
        chunks.extend(split_into_chunks(document_name, sheet_index + 1, text))

    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=len(chunks) > 0)


def read_excel(path: Path) -> DocumentReadResult:
    """Read every sheet of an Excel workbook, one chunk-group per sheet."""

    if path.suffix.lower() == ".xls":
        return _read_xls(path)
    return _read_xlsx(path)
