"""CLI entry point: extract project information from project documents into a consolidated JSON file.

Example usage:

    python main.py --project-id PRJ-001 --processing-type project_init

    python main.py --project-id PRJ-001 --processing-type project_reporting \
        --reporting-period 2026-07
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from models.extraction_models import (
    ChunkExtractionResult,
    FieldConfig,
    FinalOutput,
    Summary,
    UnprocessedDocument,
)
from services.field_extractor import (
    LLMConfigError,
    LLMExtractionError,
    build_client,
    extract_fields_from_chunk,
    get_model_name,
)
from services.document_reader import find_input_files, read_document
from services.json_writer import build_output_path, write_output
from services.result_merger import build_sections, merge_all_fields

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"

VALID_PROCESSING_TYPES = {"project_init", "project_reporting"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")


class ConfigurationError(RuntimeError):
    """Raised when a field configuration file is missing or invalid."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract project information from project documents into a consolidated JSON file."
    )
    parser.add_argument("--project-id", required=True, help="Project identifier, e.g. PRJ-001")
    parser.add_argument(
        "--processing-type",
        required=True,
        choices=sorted(VALID_PROCESSING_TYPES),
        help="Processing mode: project_init or project_reporting",
    )
    parser.add_argument(
        "--reporting-period",
        required=False,
        default=None,
        help=(
            "Reporting period, required when --processing-type is project_reporting "
            "(e.g. 2026-07, 2026-Q2, 2026-W31)"
        ),
    )
    return parser.parse_args()


def load_field_config(processing_type: str) -> list[FieldConfig]:
    config_filename = (
        "project_init_fields.json" if processing_type == "project_init" else "project_reporting_fields.json"
    )
    config_path = CONFIG_DIR / config_filename

    if not config_path.exists():
        raise ConfigurationError(f"Field configuration file not found: {config_path}")

    try:
        with config_path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"Invalid JSON in configuration file '{config_path}': {exc}") from exc

    if not isinstance(raw, list):
        raise ConfigurationError(f"Configuration file '{config_path}' must contain a JSON array.")

    try:
        return [FieldConfig(**item) for item in raw]
    except Exception as exc:
        raise ConfigurationError(f"Invalid field configuration in '{config_path}': {exc}") from exc


def process_documents(
    input_files: list[Path],
    field_configs_dicts: list[dict],
    processing_type: str,
    reporting_period: Optional[str],
    client,
    model: str,
) -> tuple[list[str], list[UnprocessedDocument], list[ChunkExtractionResult]]:
    """Read and extract every input document, continuing when an individual document fails."""

    documents_processed: list[str] = []
    unprocessed_documents: list[UnprocessedDocument] = []
    chunk_results: list[ChunkExtractionResult] = []

    read_time_total = 0.0
    llm_time_total = 0.0
    llm_call_count = 0

    for doc_path in input_files:
        document_name = doc_path.name
        logger.info("Reading document: %s", document_name)

        read_start = time.perf_counter()
        read_result = read_document(doc_path)
        read_time_total += time.perf_counter() - read_start

        if not read_result.has_text:
            reason = read_result.reason or "No extractable text found"
            logger.warning("No extractable text found in '%s' (%s)", document_name, reason)
            unprocessed_documents.append(UnprocessedDocument(document_name=document_name, reason=reason))
            continue

        document_had_success = False
        for chunk in read_result.chunks:
            llm_start = time.perf_counter()
            try:
                result = extract_fields_from_chunk(
                    client=client,
                    model=model,
                    chunk=chunk,
                    field_configs=field_configs_dicts,
                    processing_type=processing_type,
                    reporting_period=reporting_period,
                )
                chunk_results.append(result)
                document_had_success = True
            except LLMExtractionError as exc:
                logger.error(str(exc))
                continue
            finally:
                llm_time_total += time.perf_counter() - llm_start
                llm_call_count += 1

        if document_had_success:
            documents_processed.append(document_name)
        else:
            unprocessed_documents.append(
                UnprocessedDocument(document_name=document_name, reason="LLM extraction failed for all chunks")
            )

    print(f"[TIMER] Document reading (all files): {read_time_total:.2f}s total")
    if llm_call_count:
        print(
            f"[TIMER] LLM extraction: {llm_time_total:.2f}s total across {llm_call_count} call(s) "
            f"({llm_time_total / llm_call_count:.2f}s avg/call)"
        )
    else:
        print("[TIMER] LLM extraction: 0 calls made")

    return documents_processed, unprocessed_documents, chunk_results


def main() -> int:
    run_start = time.perf_counter()
    load_dotenv()
    args = parse_args()

    project_id: str = args.project_id
    processing_type: str = args.processing_type
    reporting_period: Optional[str] = args.reporting_period

    if processing_type not in VALID_PROCESSING_TYPES:
        logger.error("Invalid processing type: %s", processing_type)
        return 1

    if processing_type == "project_reporting" and not reporting_period:
        logger.error("--reporting-period is required when --processing-type is project_reporting")
        return 1

    t0 = time.perf_counter()
    try:
        field_configs = load_field_config(processing_type)
    except ConfigurationError as exc:
        logger.error(str(exc))
        return 1
    print(f"[TIMER] Load field config: {time.perf_counter() - t0:.2f}s")

    project_input_dir = INPUT_DIR / project_id
    if not project_input_dir.exists() or not project_input_dir.is_dir():
        logger.error("Input folder not found: %s", project_input_dir)
        return 1

    t0 = time.perf_counter()
    input_files = find_input_files(project_input_dir)
    print(f"[TIMER] Find input files: {time.perf_counter() - t0:.2f}s")
    if not input_files:
        logger.error("No supported documents found in: %s", project_input_dir)
        return 1

    try:
        client = build_client()
        model = get_model_name()
    except LLMConfigError as exc:
        logger.error(str(exc))
        return 1

    field_configs_dicts = [fc.model_dump() for fc in field_configs]

    documents_processed, unprocessed_documents, chunk_results = process_documents(
        input_files=input_files,
        field_configs_dicts=field_configs_dicts,
        processing_type=processing_type,
        reporting_period=reporting_period,
        client=client,
        model=model,
    )

    t0 = time.perf_counter()
    merged_fields = merge_all_fields(chunk_results)
    print(f"[TIMER] Merge fields: {time.perf_counter() - t0:.2f}s")

    t0 = time.perf_counter()
    sections = build_sections(merged_fields, field_configs)
    print(f"[TIMER] Build sections: {time.perf_counter() - t0:.2f}s")

    conflict_count = sum(1 for f in merged_fields.values() if f.conflict)
    manual_review_count = sum(1 for f in merged_fields.values() if f.manual_review_required)

    summary = Summary(
        documents_processed_count=len(documents_processed),
        fields_found_count=len(merged_fields),
        conflict_count=conflict_count,
        manual_review_count=manual_review_count,
    )

    output = FinalOutput(
        project_id=project_id,
        processing_type=processing_type,
        reporting_period=reporting_period if processing_type == "project_reporting" else None,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        documents_processed=documents_processed,
        unprocessed_documents=unprocessed_documents,
        summary=summary,
        sections=sections,
        fields=merged_fields,
    )

    output_path = build_output_path(OUTPUT_DIR, project_id, processing_type, reporting_period)
    t0 = time.perf_counter()
    write_output(output, output_path)
    print(f"[TIMER] Write output JSON: {time.perf_counter() - t0:.2f}s")
    print(f"[TIMER] Total run time: {time.perf_counter() - run_start:.2f}s")

    print()
    print(f"Project ID: {project_id}")
    print(f"Processing Type: {processing_type}")
    if processing_type == "project_reporting":
        print(f"Reporting Period: {reporting_period}")
    print(f"Documents found: {len(input_files)}")
    print(f"Documents processed: {len(documents_processed)}")
    print(f"Documents failed: {len(unprocessed_documents)}")
    print(f"Fields extracted: {len(merged_fields)}")
    print(f"Conflicts found: {conflict_count}")
    print(f"Manual review required: {manual_review_count}")
    print(f"Output: {output_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
