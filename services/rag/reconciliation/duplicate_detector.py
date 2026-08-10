"""Post-LLM near-duplicate detection for collection/grid items (spec section 24).

Never auto-merges items whose meaning materially differs; only merges items
whose text is near-identical. Borderline-similar items are flagged
`requires_review` instead of being silently merged or silently kept as
unrelated duplicates.

Uses max(token_set_ratio, partial_ratio) rather than plain token_sort_ratio:
token_sort_ratio alone scores the spec's own worked example ("Cybersecurity
approval may delay UAT" vs "Delay in cybersecurity approval") at ~45 (would
never be flagged), while the combined metric scores it ~79 (correctly
flagged as review-worthy) without over-triggering on unrelated items.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from services.rag.extraction.schemas import CollectionItemLLMResult, EvidenceSourceRef

MERGE_THRESHOLD = 90.0
REVIEW_THRESHOLD = 75.0


def _similarity(a: str, b: str) -> float:
    return max(fuzz.token_set_ratio(a, b), fuzz.partial_ratio(a, b))


@dataclass
class DedupedItem:
    value: object
    confidence: float
    extraction_type: str
    sources: list[EvidenceSourceRef] = field(default_factory=list)
    possible_duplicate: bool = False
    requires_review: bool = False


def deduplicate_items(items: list[CollectionItemLLMResult]) -> list[DedupedItem]:
    deduped: list[DedupedItem] = []

    for item in items:
        item_text = str(item.value)
        merged_into: DedupedItem | None = None
        review_flag = False

        for existing in deduped:
            similarity = _similarity(item_text, str(existing.value))
            if similarity >= MERGE_THRESHOLD:
                merged_into = existing
                break
            if similarity >= REVIEW_THRESHOLD:
                review_flag = True

        if merged_into is not None:
            merged_into.sources.extend(item.sources)
            merged_into.confidence = max(merged_into.confidence, item.confidence)
            merged_into.possible_duplicate = True
        else:
            deduped.append(
                DedupedItem(
                    value=item.value,
                    confidence=item.confidence,
                    extraction_type=item.extraction_type,
                    sources=list(item.sources),
                    possible_duplicate=False,
                    requires_review=review_flag,
                )
            )

    return deduped
