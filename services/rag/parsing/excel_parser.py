"""Structure-aware Excel (.xlsx/.xls) parsing: cell-coordinate and merged-cell aware.

Does not assume "label = cell to the right". Detects contiguous populated-row
regions per sheet, resolves merged cells to their represented value + range,
and preserves exact cell references so the LLM can infer label/value
relationships itself instead of us guessing them.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.utils import get_column_letter

from services.rag.parsing.base import LogicalRegion
from services.rag.parsing.doc_type_classifier import classify_document_type

logger = logging.getLogger(__name__)

# A row-region larger than this is split into row-batch sub-regions rather
# than dropped (e.g. a large lookup/reference table).
MAX_ROWS_PER_REGION = 40


def _build_merge_map(sheet) -> dict[tuple[int, int], dict]:
    merge_map: dict[tuple[int, int], dict] = {}
    for merged_range in sheet.merged_cells.ranges:
        top_left_coord = (merged_range.min_row, merged_range.min_col)
        top_left_value = sheet.cell(row=merged_range.min_row, column=merged_range.min_col).value
        range_str = str(merged_range)
        for row in range(merged_range.min_row, merged_range.max_row + 1):
            for col in range(merged_range.min_col, merged_range.max_col + 1):
                merge_map[(row, col)] = {
                    "value": top_left_value,
                    "range": range_str,
                    "is_top_left": (row, col) == top_left_coord,
                }
    return merge_map


def _row_to_text(sheet, row_index: int, max_col: int, merge_map: dict) -> str:
    lines: list[str] = []
    for col_index in range(1, max_col + 1):
        coord = (row_index, col_index)
        merge_info = merge_map.get(coord)

        if merge_info is not None:
            if not merge_info["is_top_left"]:
                continue
            value = merge_info["value"]
            suffix = f" (merged {merge_info['range']})"
        else:
            value = sheet.cell(row=row_index, column=col_index).value
            suffix = ""

        if value is None or str(value).strip() == "":
            continue

        cell_ref = f"{get_column_letter(col_index)}{row_index}"
        lines.append(f"{cell_ref} = {value!r}{suffix}")

    return "\n".join(lines)


def _row_has_content(sheet, row_index: int, max_col: int) -> bool:
    for col_index in range(1, max_col + 1):
        value = sheet.cell(row=row_index, column=col_index).value
        if value is not None and str(value).strip() != "":
            return True
    return False


def _detect_row_regions(sheet, max_row: int, max_col: int) -> list[tuple[int, int]]:
    """Group consecutive non-empty rows into (start_row, end_row) regions."""

    regions: list[tuple[int, int]] = []
    region_start: Optional[int] = None

    for row_index in range(1, max_row + 1):
        has_content = _row_has_content(sheet, row_index, max_col)
        if has_content and region_start is None:
            region_start = row_index
        elif not has_content and region_start is not None:
            regions.append((region_start, row_index - 1))
            region_start = None

    if region_start is not None:
        regions.append((region_start, max_row))

    return regions


def _split_large_region(start_row: int, end_row: int) -> list[tuple[int, int]]:
    sub_regions: list[tuple[int, int]] = []
    row = start_row
    while row <= end_row:
        sub_end = min(row + MAX_ROWS_PER_REGION - 1, end_row)
        sub_regions.append((row, sub_end))
        row = sub_end + 1
    return sub_regions


def parse_excel(path: Path, document_id: str) -> tuple[list[LogicalRegion], str]:
    """Parse an Excel workbook into structure-aware logical regions.

    Returns (regions, document_type). Hidden/very-hidden sheets are skipped.
    """

    document_name = path.name

    try:
        workbook = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:
        logger.error("Failed to open Excel workbook '%s': %s", document_name, exc)
        return [], "unknown"

    regions: list[LogicalRegion] = []
    sample_parts: list[str] = []

    for sheet in workbook.worksheets:
        if sheet.sheet_state != "visible":
            continue

        max_row = sheet.max_row or 0
        max_col = sheet.max_column or 0
        if max_row == 0 or max_col == 0:
            continue

        merge_map = _build_merge_map(sheet)
        row_regions = _detect_row_regions(sheet, max_row, max_col)

        for start_row, end_row in row_regions:
            for sub_start, sub_end in _split_large_region(start_row, end_row):
                row_texts = []
                for row_index in range(sub_start, sub_end + 1):
                    row_text = _row_to_text(sheet, row_index, max_col, merge_map)
                    if row_text:
                        row_texts.append(f"ROW {row_index}\n{row_text}")

                if not row_texts:
                    continue

                cell_range = f"A{sub_start}:{get_column_letter(max_col)}{sub_end}"
                header = f"SHEET: {sheet.title}\nRANGE: {cell_range}\n\n"
                text = header + "\n\n".join(row_texts)

                regions.append(LogicalRegion(text=text, sheet_name=sheet.title, cell_range=cell_range))
                if len(" ".join(sample_parts)) < 2000:
                    sample_parts.append(text[:500])

    workbook.close()

    document_type = classify_document_type(document_name, " ".join(sample_parts))
    return regions, document_type
