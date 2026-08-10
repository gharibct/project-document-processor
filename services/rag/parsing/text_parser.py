"""Structure-aware plain text (.txt) and meeting-transcript parsing.

A file is treated as a transcript when a majority of its non-blank lines
match a "Speaker: text" or "[HH:MM:SS] Speaker: text" pattern; consecutive
lines from the same speaker are grouped into one region, preserving speaker,
timestamp (if present), and chronological order. Otherwise it is treated as
a normal paragraph/heading document.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from services.rag.parsing.base import LogicalRegion
from services.rag.parsing.doc_type_classifier import classify_document_type

logger = logging.getLogger(__name__)

_TRANSCRIPT_LINE_RE = re.compile(
    r"^(?:\[(?P<timestamp>\d{1,2}:\d{2}(?::\d{2})?)\]\s*)?(?P<speaker>[A-Za-z][\w .'-]{0,40}):\s*(?P<text>.+)$"
)
_HEADING_RE = re.compile(r"^[A-Z0-9][A-Z0-9 \-:_/]{3,80}$")
_SEPARATOR_RE = re.compile(r"^[=\-_*~]{3,}$")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")


def _looks_like_transcript(lines: list[str]) -> bool:
    non_blank = [line.strip() for line in lines if line.strip()]
    if not non_blank:
        return False
    matches = sum(1 for line in non_blank if _TRANSCRIPT_LINE_RE.match(line))
    return matches / len(non_blank) > 0.5


def _parse_transcript(lines: list[str]) -> list[LogicalRegion]:
    regions: list[LogicalRegion] = []
    current_speaker: Optional[str] = None
    current_lines: list[str] = []
    current_start_ts: Optional[str] = None
    current_end_ts: Optional[str] = None

    def flush() -> None:
        if not current_lines:
            return
        text = f"{current_speaker}:\n" + "\n".join(current_lines)
        ts_range = None
        if current_start_ts or current_end_ts:
            ts_range = f"{current_start_ts or ''}-{current_end_ts or current_start_ts or ''}"
        regions.append(LogicalRegion(text=text, timestamp_range=ts_range, heading=current_speaker))

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        match = _TRANSCRIPT_LINE_RE.match(stripped)
        if not match:
            if current_lines:
                current_lines.append(stripped)
            continue

        speaker = match.group("speaker").strip()
        timestamp = match.group("timestamp")
        text = match.group("text").strip()

        if speaker != current_speaker:
            flush()
            current_speaker = speaker
            current_lines = []
            current_start_ts = timestamp
        current_end_ts = timestamp or current_end_ts
        if text:
            current_lines.append(text)

    flush()
    return regions


def _parse_plain_text(lines: list[str]) -> list[LogicalRegion]:
    regions: list[LogicalRegion] = []
    current_heading: Optional[str] = None
    current_lines: list[str] = []
    start_line = 1

    def flush(end_line: int) -> None:
        if not current_lines:
            return
        text = "\n".join(current_lines)
        header = f"SECTION: {current_heading}\n\n" if current_heading else ""
        regions.append(
            LogicalRegion(text=header + text, heading=current_heading, paragraph_range=f"{start_line}-{end_line}")
        )

    for line_number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or _SEPARATOR_RE.match(stripped):
            continue
        if _HEADING_RE.match(stripped) and len(stripped.split()) <= 8:
            flush(line_number - 1)
            current_heading = stripped
            current_lines = []
            start_line = line_number + 1
            continue
        current_lines.append(stripped)

    flush(len(lines))
    return regions


def parse_text(path: Path, document_id: str) -> tuple[list[LogicalRegion], str]:
    document_name = path.name

    try:
        raw_text = _read_text(path)
    except Exception as exc:
        logger.error("Failed to read text file '%s': %s", document_name, exc)
        return [], "unknown"

    lines = raw_text.splitlines()
    if not any(line.strip() for line in lines):
        return [], "unknown"

    if _looks_like_transcript(lines):
        regions = _parse_transcript(lines)
        document_type = "transcript"
    else:
        regions = _parse_plain_text(lines)
        sample = " ".join(r.text[:500] for r in regions[:5])
        document_type = classify_document_type(document_name, sample)

    return regions, document_type
