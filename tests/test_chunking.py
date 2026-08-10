"""Chunking layer tests: token estimation and the token-budget splitter."""

from __future__ import annotations

from services.rag.chunking.chunker import split_text_into_token_chunks
from services.rag.chunking.token_utils import estimate_tokens


def test_estimate_tokens_empty():
    assert estimate_tokens("") == 0


def test_estimate_tokens_nonzero_for_short_text():
    assert estimate_tokens("hi") >= 1


def test_split_empty_text_returns_no_chunks():
    assert split_text_into_token_chunks("", target_tokens=100, overlap_tokens=10, max_tokens=150) == []


def test_split_packs_paragraphs_up_to_target():
    text = "\n\n".join(f"Paragraph {i}. " + ("word " * 30) for i in range(20))
    chunks = split_text_into_token_chunks(text, target_tokens=100, overlap_tokens=20, max_tokens=150)
    assert len(chunks) > 1
    for chunk in chunks:
        assert estimate_tokens(chunk) <= 150 + 20  # allow overlap padding


def test_split_keeps_oversized_single_paragraph_via_fallback():
    # One giant paragraph (no blank lines) larger than max_tokens must still
    # be split, not silently dropped or returned as one massive chunk.
    big = "word " * 2000
    chunks = split_text_into_token_chunks(big, target_tokens=100, overlap_tokens=10, max_tokens=150)
    assert len(chunks) > 1
    assert "".join(chunks).replace("\n\n", "").strip() != ""


def test_split_applies_overlap_between_consecutive_chunks():
    text = "\n\n".join(f"Paragraph {i}. " + ("word " * 30) for i in range(10))
    no_overlap = split_text_into_token_chunks(text, target_tokens=80, overlap_tokens=0, max_tokens=120)
    with_overlap = split_text_into_token_chunks(text, target_tokens=80, overlap_tokens=30, max_tokens=120)
    # Overlap should make later chunks longer (they carry trailing context
    # from the previous chunk).
    assert len(with_overlap) >= 2
    assert len(with_overlap[1]) > len(no_overlap[1])
