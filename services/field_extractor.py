"""Sends document chunks to an OpenAI-compatible LLM and parses the field extraction result."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

from openai import AsyncOpenAI, OpenAI

from models.extraction_models import ChunkExtractionResult, ExtractedField
from services.document_types import PageChunk

logger = logging.getLogger(__name__)

# Dedicated file logger for every LLM request/response, kept separate from the
# console logger so console output stays short while the full prompt/response
# text is still available for review.
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

llm_io_logger = logging.getLogger("llm_io")
llm_io_logger.setLevel(logging.INFO)
llm_io_logger.propagate = False
if not llm_io_logger.handlers:
    _handler = logging.FileHandler(LOG_DIR / "llm_calls.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    llm_io_logger.addHandler(_handler)


class LLMConfigError(RuntimeError):
    """Raised when required LLM environment variables are missing."""


class LLMExtractionError(RuntimeError):
    """Raised when a single chunk fails to extract (API failure or invalid JSON)."""


def build_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY")
    base_url = os.getenv("LLM_BASE_URL")

    if not api_key:
        raise LLMConfigError("LLM_API_KEY environment variable is not set.")
    if not base_url:
        raise LLMConfigError("LLM_BASE_URL environment variable is not set.")

    return OpenAI(api_key=api_key, base_url=base_url)


def build_async_client() -> AsyncOpenAI:
    """Same as build_client(), but for the RAG pipeline's concurrent extraction calls."""

    api_key = os.getenv("LLM_API_KEY")
    base_url = os.getenv("LLM_BASE_URL")

    if not api_key:
        raise LLMConfigError("LLM_API_KEY environment variable is not set.")
    if not base_url:
        raise LLMConfigError("LLM_BASE_URL environment variable is not set.")

    return AsyncOpenAI(api_key=api_key, base_url=base_url)


def get_model_name() -> str:
    model = os.getenv("LLM_MODEL")
    if not model:
        raise LLMConfigError("LLM_MODEL environment variable is not set.")
    return model


def _build_prompt(
    chunk: PageChunk,
    field_configs: list[dict[str, Any]],
    processing_type: str,
    reporting_period: Optional[str],
) -> str:
    fields_json = json.dumps(field_configs, indent=2)

    period_instruction = ""
    if processing_type == "project_reporting" and reporting_period:
        period_instruction = (
            f"\nThe requested reporting period is '{reporting_period}'. "
            "Extract only information relevant to this reporting period. "
            "Information from other or older periods may be used only as background "
            "context. Do not present it as the current reporting-period value unless "
            "the document indicates it is still applicable in this period.\n"
        )

    ocr_instruction = ""
    if chunk.extraction_method == "ocr":
        ocr_instruction = (
            "\nNote: This page had no native text layer. The text below was produced by OCR "
            "and may contain recognition errors (misread characters, merged/split words, "
            "garbled punctuation). Lower your confidence score accordingly and do not treat "
            "exact spacing or punctuation in source_text as authoritative.\n"
        )

    return f"""You are an information extraction engine for project management documents.

Extract ONLY information that is explicitly supported by the document text below.
Never invent or guess missing values.
{period_instruction}{ocr_instruction}
Field definitions (extract only these fields, and only when found in the text):
{fields_json}

Instructions:
- Return ONLY valid JSON. No markdown code fences, no commentary, no explanations.
- Return only fields that are actually found in the text below. Omit fields that are not present.
- For each found field, include: field_key, value, confidence (a number between 0 and 1),
  extraction_type ("explicit" or "inferred"), value_status (one of "tentative", "proposed",
  "approved", "revised", "cancelled", "rejected", or null when no such qualifier applies),
  and source_text (the exact quoted text from the document that supports the value).
- Only use extraction_type "inferred" for fields whose configuration has "allow_inference": true.
- Normalize dates to YYYY-MM-DD where possible.
- Normalize percentages into plain numeric values (e.g. 45, not "45%").
- When a field's configuration has "multiple": true, return "value" as a JSON array.
- Preserve the exact source text; do not paraphrase it.
- Do not include any hidden reasoning or chain-of-thought, only the final JSON result.

Document: {chunk.document_name}
Page: {chunk.page_number}

Document text:
\"\"\"
{chunk.text}
\"\"\"

Respond with JSON in exactly this shape:
{{
  "document_name": "{chunk.document_name}",
  "page_number": {chunk.page_number},
  "fields": [
    {{
      "field_key": "string",
      "value": "string, number, or array depending on the field",
      "confidence": 0.0,
      "extraction_type": "explicit",
      "value_status": null,
      "source_text": "string"
    }}
  ]
}}

If no configured fields are found on this page, respond with an empty "fields" array.
"""


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return text.strip()


def extract_fields_from_chunk(
    client: OpenAI,
    model: str,
    chunk: PageChunk,
    field_configs: list[dict[str, Any]],
    processing_type: str,
    reporting_period: Optional[str],
) -> ChunkExtractionResult:
    """Send one chunk to the LLM and return the parsed extraction result.

    Raises LLMExtractionError on API failure or an invalid/unparseable response,
    so the caller can log it and continue with the remaining chunks/documents.
    """

    prompt = _build_prompt(chunk, field_configs, processing_type, reporting_period)
    call_id = f"{chunk.document_name} | page={chunk.page_number} | chunk={chunk.chunk_index}"

    llm_io_logger.info("REQUEST | %s\n%s", call_id, prompt)

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": "You return only valid JSON. No prose, no markdown, no chain-of-thought.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0,
        )
    except Exception as exc:
        llm_io_logger.info("RESPONSE (API ERROR) | %s\n%s", call_id, exc)
        raise LLMExtractionError(
            f"LLM API call failed for '{chunk.document_name}' page {chunk.page_number}: {exc}"
        ) from exc

    raw_content = ""
    try:
        raw_content = response.choices[0].message.content or ""
    except Exception as exc:
        llm_io_logger.info("RESPONSE (UNEXPECTED SHAPE) | %s\n%s", call_id, exc)
        raise LLMExtractionError(
            f"Unexpected LLM response shape for '{chunk.document_name}' page {chunk.page_number}: {exc}"
        ) from exc

    llm_io_logger.info("RESPONSE | %s\n%s", call_id, raw_content)

    raw_content = _strip_code_fences(raw_content)

    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        raise LLMExtractionError(
            f"Invalid JSON returned by model for '{chunk.document_name}' page {chunk.page_number}: {exc}"
        ) from exc

    fields_data = parsed.get("fields", []) if isinstance(parsed, dict) else []
    if not isinstance(fields_data, list):
        fields_data = []

    fields: list[ExtractedField] = []
    for field_data in fields_data:
        try:
            fields.append(ExtractedField(**field_data))
        except Exception as exc:
            logger.warning(
                "Skipping malformed field returned for '%s' page %s: %s",
                chunk.document_name,
                chunk.page_number,
                exc,
            )

    return ChunkExtractionResult(
        document_name=chunk.document_name,
        page_number=chunk.page_number,
        fields=fields,
    )
