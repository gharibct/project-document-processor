"""CLI entry point: extract project information from project documents into a consolidated JSON file.

Example usage:

    python main.py --project-id PRJ-001 --processing-type project_init

    python main.py --project-id PRJ-001 --processing-type project_reporting \
        --reporting-period 2026-07

The extraction pipeline used is controlled by the EXTRACTION_PIPELINE
environment variable: "legacy" (default, one LLM call per document chunk),
"rag" (temporary in-memory RAG: chunk -> embed -> retrieve -> grouped
extraction, see services/rag/), or "compare" (runs both and reports the
differences).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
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
from models.governance_models import ConfigurationError as PromptConfigError
from models.governance_models import load_prompt_config
from services.document_reader import find_input_files, read_document
from services.field_extractor import (
    LLMConfigError,
    LLMExtractionError,
    build_async_client,
    build_client,
    extract_fields_from_chunk,
    get_model_name,
)
from services.governance_publisher import GovernancePublishError, publish_governance_suggestions
from services.json_writer import build_output_path, write_output
from services.rag.diagnostics.performance_logger import RunStats
from services.rag.governance_pipeline import run_governance_pipeline_sync
from services.rag.pipeline import run_rag_pipeline
from services.result_merger import build_sections, merge_all_fields

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"

VALID_PROCESSING_TYPES = {"project_init", "project_reporting"}
VALID_PIPELINES = {"legacy", "rag", "compare"}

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
) -> tuple[list[str], list[UnprocessedDocument], list[ChunkExtractionResult], int, float]:
    """Read and extract every input document (legacy per-chunk pipeline), continuing
    when an individual document fails. Returns (documents_processed,
    unprocessed_documents, chunk_results, llm_call_count, llm_time_total)."""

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

    return documents_processed, unprocessed_documents, chunk_results, llm_call_count, llm_time_total


def run_legacy_pipeline(
    project_id: str,
    processing_type: str,
    reporting_period: Optional[str],
    field_configs: list[FieldConfig],
    input_files: list[Path],
) -> tuple[FinalOutput, int, float]:
    """Run the legacy one-call-per-chunk pipeline. Returns (output, llm_call_count, llm_time_total)."""

    client = build_client()
    model = get_model_name()

    field_configs_dicts = [fc.model_dump() for fc in field_configs]

    documents_processed, unprocessed_documents, chunk_results, llm_call_count, llm_time_total = process_documents(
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

    return output, llm_call_count, llm_time_total


def run_rag_pipeline_sync(
    project_id: str,
    processing_type: str,
    reporting_period: Optional[str],
    field_configs: list[FieldConfig],
    input_dir: Path,
) -> tuple[FinalOutput, RunStats]:
    """Synchronous wrapper around the async RAG pipeline (services/rag/pipeline.py)."""

    async_client = build_async_client()
    model = get_model_name()

    return asyncio.run(
        run_rag_pipeline(
            project_id=project_id,
            processing_type=processing_type,
            reporting_period=reporting_period,
            field_configs=field_configs,
            input_dir=input_dir,
            async_client=async_client,
            model=model,
        )
    )


def run_governance_publish(
    project_id: str,
    processing_type: str,
    reporting_period: Optional[str],
    project_input_dir: Path,
) -> None:
    """Extract AI suggestions per config/project_prompts.json and publish them
    to the ProjectGovernance ai_field_suggestions/ai_row_suggestions tables -
    additional to, and independent of, the FinalOutput JSON file written
    above. Logs and returns (does not raise) on any failure, so a governance
    publish problem never erases a successfully written local JSON file."""

    prompt_config_path = CONFIG_DIR / "project_prompts.json"
    try:
        prompt_config = load_prompt_config(prompt_config_path)
    except PromptConfigError as exc:
        logger.error(str(exc))
        return

    async_client = build_async_client()
    model = get_model_name()

    t0 = time.perf_counter()
    result = run_governance_pipeline_sync(prompt_config, project_input_dir, reporting_period, async_client, model)
    print(f"[TIMER] Governance extraction: {time.perf_counter() - t0:.2f}s")

    try:
        summary = publish_governance_suggestions(result, project_id, processing_type, reporting_period)
    except GovernancePublishError as exc:
        logger.error("Governance publish failed: %s", exc)
        return

    summary.print_summary()


def _suffixed_path(path: Path, suffix: str) -> Path:
    return path.with_name(f"{path.stem}_{suffix}{path.suffix}")


def print_comparison_report(
    legacy_output: FinalOutput,
    legacy_calls: int,
    legacy_runtime: float,
    rag_output: FinalOutput,
    rag_calls: int,
    rag_runtime: float,
) -> None:
    """Spec section 40: report legacy vs RAG differences without declaring a winner."""

    legacy_fields = set(legacy_output.fields.keys())
    rag_fields = set(rag_output.fields.keys())
    common_fields = legacy_fields & rag_fields
    differing_values = sum(
        1
        for key in common_fields
        if legacy_output.fields[key].selected_value != rag_output.fields[key].selected_value
    )

    print()
    print("=== Legacy vs RAG comparison ===")
    print(f"Legacy calls: {legacy_calls} | RAG calls: {rag_calls}")
    print(f"Legacy runtime: {legacy_runtime:.2f}s | RAG runtime: {rag_runtime:.2f}s")
    print(f"Legacy fields found: {len(legacy_fields)} | RAG fields found: {len(rag_fields)}")
    print(f"Fields only legacy found: {sorted(legacy_fields - rag_fields)}")
    print(f"Fields only RAG found: {sorted(rag_fields - legacy_fields)}")
    print(f"Differing values on fields found by both: {differing_values}")
    print(
        f"Legacy conflicts: {legacy_output.summary.conflict_count} | "
        f"RAG conflicts: {rag_output.summary.conflict_count}"
    )
    print(
        f"Legacy manual review: {legacy_output.summary.manual_review_count} | "
        f"RAG manual review: {rag_output.summary.manual_review_count}"
    )


def _print_summary(project_id: str, processing_type: str, reporting_period: Optional[str], output: FinalOutput, output_path: Path) -> None:
    print()
    print(f"Project ID: {project_id}")
    print(f"Processing Type: {processing_type}")
    if processing_type == "project_reporting":
        print(f"Reporting Period: {reporting_period}")
    print(f"Documents processed: {len(output.documents_processed)}")
    print(f"Documents failed: {len(output.unprocessed_documents)}")
    print(f"Fields extracted: {len(output.fields)}")
    print(f"Conflicts found: {output.summary.conflict_count}")
    print(f"Manual review required: {output.summary.manual_review_count}")
    print(f"Output: {output_path}")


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

    pipeline = os.getenv("EXTRACTION_PIPELINE", "legacy").strip().lower()
    if pipeline not in VALID_PIPELINES:
        logger.error("Invalid EXTRACTION_PIPELINE value: %s (expected legacy, rag, or compare)", pipeline)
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

    print(f"Documents found: {len(input_files)}")

    try:
        if pipeline == "legacy":
            output, _, _ = run_legacy_pipeline(project_id, processing_type, reporting_period, field_configs, input_files)
            output_path = build_output_path(OUTPUT_DIR, project_id, processing_type, reporting_period)
            write_output(output, output_path)
            _print_summary(project_id, processing_type, reporting_period, output, output_path)

        elif pipeline == "rag":
            output, _stats = run_rag_pipeline_sync(project_id, processing_type, reporting_period, field_configs, project_input_dir)
            output_path = build_output_path(OUTPUT_DIR, project_id, processing_type, reporting_period)
            write_output(output, output_path)
            _print_summary(project_id, processing_type, reporting_period, output, output_path)

        else:  # compare
            legacy_start = time.perf_counter()
            legacy_output, legacy_calls, _ = run_legacy_pipeline(
                project_id, processing_type, reporting_period, field_configs, input_files
            )
            legacy_runtime = time.perf_counter() - legacy_start
            legacy_path = _suffixed_path(
                build_output_path(OUTPUT_DIR, project_id, processing_type, reporting_period), "legacy"
            )
            write_output(legacy_output, legacy_path)

            rag_start = time.perf_counter()
            rag_output, rag_stats = run_rag_pipeline_sync(
                project_id, processing_type, reporting_period, field_configs, project_input_dir
            )
            rag_runtime = time.perf_counter() - rag_start
            rag_path = _suffixed_path(
                build_output_path(OUTPUT_DIR, project_id, processing_type, reporting_period), "rag"
            )
            write_output(rag_output, rag_path)

            print_comparison_report(legacy_output, legacy_calls, legacy_runtime, rag_output, rag_stats.llm_calls, rag_runtime)
            print(f"Legacy output: {legacy_path}")
            print(f"RAG output: {rag_path}")

        if os.getenv("GOVERNANCE_PUBLISH", "false").strip().lower() == "true":
            run_governance_publish(project_id, processing_type, reporting_period, project_input_dir)

    except LLMConfigError as exc:
        logger.error(str(exc))
        return 1
    except RuntimeError as exc:
        logger.error(str(exc))
        return 1

    print(f"[TIMER] Total run time: {time.perf_counter() - run_start:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
