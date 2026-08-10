"""AsyncOpenAI wrapper for the RAG extraction pipeline: bounded concurrency,
request/response/perf logging to a dedicated file (kept separate from the
legacy pipeline's logs/llm_calls.log), per spec sections 27, 29, 30.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from openai import AsyncOpenAI

from services.field_extractor import _strip_code_fences

logger = logging.getLogger(__name__)

# Some local models echo non-ASCII characters from source evidence (e.g. a
# non-breaking space copied out of an Excel cell) as a Python-style \xHH
# escape instead of the \u00HH form JSON actually requires, which breaks
# json.loads. Repairing just that one invalid-escape shape is far safer than
# a general "fix the model's JSON" pass.
_INVALID_HEX_ESCAPE_RE = re.compile(r"\\x([0-9a-fA-F]{2})")


def _repair_invalid_hex_escapes(text: str) -> str:
    return _INVALID_HEX_ESCAPE_RE.sub(lambda m: f"\\u00{m.group(1)}", text)

LOG_DIR = Path(__file__).resolve().parent.parent.parent.parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

rag_llm_io_logger = logging.getLogger("rag_llm_io")
rag_llm_io_logger.setLevel(logging.INFO)
rag_llm_io_logger.propagate = False
if not rag_llm_io_logger.handlers:
    _handler = logging.FileHandler(LOG_DIR / "rag_calls.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    rag_llm_io_logger.addHandler(_handler)


class RagLLMError(RuntimeError):
    """Raised when a grouped extraction call fails (API error or invalid JSON)."""


class RagLLMClient:
    """Bounded-concurrency AsyncOpenAI client used by the scalar/collection extractors."""

    def __init__(self, client: AsyncOpenAI, model: str, max_concurrent: Optional[int] = None) -> None:
        self.client = client
        self.model = model
        max_concurrent = max_concurrent or int(os.getenv("LLM_MAX_CONCURRENT_REQUESTS", "2"))
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.max_output_tokens = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "2000"))

        # Cumulative stats across every extract() call on this instance, for
        # the end-of-run diagnostics summary (spec section 30).
        self.call_count = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_latency = 0.0

    async def extract(self, group_name: str, prompt: str, retrieved_chunk_count: int) -> dict[str, Any]:
        """Send one grouped extraction prompt, returning the parsed JSON dict plus perf data.

        Raises RagLLMError on API failure or an invalid/unparseable response.
        """

        async with self.semaphore:
            self.call_count += 1
            rag_llm_io_logger.info("REQUEST | group=%s\n%s", group_name, prompt)

            start = time.perf_counter()
            try:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {
                            "role": "system",
                            "content": "You return only valid JSON. No prose, no markdown, no chain-of-thought.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0,
                    max_tokens=self.max_output_tokens,
                )
            except Exception as exc:
                rag_llm_io_logger.info("RESPONSE (API ERROR) | group=%s\n%s", group_name, exc)
                raise RagLLMError(f"LLM API call failed for group '{group_name}': {exc}") from exc

            latency = time.perf_counter() - start

            try:
                raw_content = response.choices[0].message.content or ""
                finish_reason = response.choices[0].finish_reason
            except Exception as exc:
                rag_llm_io_logger.info("RESPONSE (UNEXPECTED SHAPE) | group=%s\n%s", group_name, exc)
                raise RagLLMError(f"Unexpected LLM response shape for group '{group_name}': {exc}") from exc

            rag_llm_io_logger.info("RESPONSE | group=%s\n%s", group_name, raw_content)

            usage = getattr(response, "usage", None)
            input_tokens = getattr(usage, "prompt_tokens", None)
            output_tokens = getattr(usage, "completion_tokens", None)

            self.total_input_tokens += input_tokens or 0
            self.total_output_tokens += output_tokens or 0
            self.total_latency += latency

            rag_llm_io_logger.info(
                "PERF | group=%s retrieved_chunks=%s input_tokens=%s output_tokens=%s "
                "latency=%.2fs finish_reason=%s",
                group_name,
                retrieved_chunk_count,
                input_tokens,
                output_tokens,
                latency,
                finish_reason,
            )

            content = _strip_code_fences(raw_content)
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                try:
                    parsed = json.loads(_repair_invalid_hex_escapes(content))
                except json.JSONDecodeError as exc:
                    raise RagLLMError(f"Invalid JSON returned by model for group '{group_name}': {exc}") from exc

            return {
                "parsed": parsed,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "latency": latency,
                "finish_reason": finish_reason,
            }
