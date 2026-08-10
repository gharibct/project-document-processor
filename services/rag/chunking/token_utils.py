"""Approximate token counting, used only for chunk-sizing and context-budget decisions.

Intentionally avoids a real tokenizer dependency (e.g. tiktoken) - a
characters-per-token heuristic is good enough for sizing decisions and is
not used for anything that requires exact token counts (e.g. billing).
Observed against a real local-model tokenizer, technical/tabular evidence
text can run ~40% denser than plain English, so this leans conservative
(undercounting tokens here means a 400-error at call time, not just a
slightly-off estimate) rather than the commonly-cited ~4 chars/token.
"""

from __future__ import annotations

CHARS_PER_TOKEN = 3


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // CHARS_PER_TOKEN)
