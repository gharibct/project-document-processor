"""Shared token-budget text splitter used by every structure-aware parser.

Prefers paragraph boundaries over arbitrary character splitting: whole
paragraphs are packed together up to ~target_tokens; a paragraph that alone
exceeds max_tokens is split further (by sentence, then by raw character
count as a last resort). Consecutive pieces overlap by ~overlap_tokens so
context near a chunk boundary isn't lost.
"""

from __future__ import annotations

import re

from services.rag.chunking.token_utils import estimate_tokens

_PARAGRAPH_SPLIT_RE = re.compile(r"\n\s*\n")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _split_paragraphs(text: str) -> list[str]:
    paragraphs = _PARAGRAPH_SPLIT_RE.split(text.strip())
    return [p.strip() for p in paragraphs if p.strip()]


def _split_oversized_paragraph(paragraph: str, max_tokens: int) -> list[str]:
    sentences = _SENTENCE_SPLIT_RE.split(paragraph)
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        candidate = f"{current} {sentence}".strip() if current else sentence
        if estimate_tokens(candidate) > max_tokens and current:
            pieces.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        pieces.append(current)

    max_chars = max_tokens * 4
    final_pieces: list[str] = []
    for piece in pieces:
        if estimate_tokens(piece) <= max_tokens:
            final_pieces.append(piece)
            continue
        for start in range(0, len(piece), max_chars):
            final_pieces.append(piece[start : start + max_chars])
    return final_pieces


def split_text_into_token_chunks(
    text: str,
    target_tokens: int,
    overlap_tokens: int,
    max_tokens: int,
) -> list[str]:
    """Split text into token-budgeted pieces, preferring structural boundaries."""

    text = text.strip()
    if not text:
        return []

    paragraphs = _split_paragraphs(text)
    pieces: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if estimate_tokens(paragraph) > max_tokens:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(_split_oversized_paragraph(paragraph, max_tokens))
            continue

        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if estimate_tokens(candidate) > target_tokens and current:
            pieces.append(current)
            current = paragraph
        else:
            current = candidate

    if current:
        pieces.append(current)

    if not pieces or overlap_tokens <= 0 or len(pieces) < 2:
        return pieces

    overlap_chars = overlap_tokens * 4
    overlapped: list[str] = [pieces[0]]
    for i in range(1, len(pieces)):
        tail = overlapped[i - 1][-overlap_chars:]
        overlapped.append(f"{tail}\n\n{pieces[i]}" if tail else pieces[i])
    return overlapped
