"""Lexical relevance scoring: normalized token overlap + fuzzy matching.

Helps retrieve chunks containing exact-value tokens (contract numbers,
dates, project codes) that may not embed strongly semantically (spec
section 13's explicit motivation for hybrid retrieval).
"""

from __future__ import annotations

import re
from typing import Optional

from rapidfuzz import fuzz

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _tokenize(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text)}


def token_overlap_score(query: str, text: str) -> float:
    """Fraction of query tokens also present in text, in [0, 1]."""

    query_tokens = _tokenize(query)
    if not query_tokens:
        return 0.0
    text_tokens = _tokenize(text)
    if not text_tokens:
        return 0.0
    return len(query_tokens & text_tokens) / len(query_tokens)


def fuzzy_score(query: str, text: str) -> float:
    """Fuzzy partial-match ratio, normalized to [0, 1]."""

    if not query or not text:
        return 0.0
    return fuzz.partial_ratio(query, text[:2000]) / 100.0


def lexical_score(query: str, text: str, aliases: Optional[list[str]] = None) -> float:
    """Best lexical match across the query and any configured field aliases."""

    candidates = [query] + (aliases or [])
    best = 0.0
    for candidate in candidates:
        if not candidate:
            continue
        score = max(token_overlap_score(candidate, text), fuzzy_score(candidate, text))
        best = max(best, score)
    return best
