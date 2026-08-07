"""Writes the final consolidated result to a JSON file in the output folder."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from models.extraction_models import FinalOutput

logger = logging.getLogger(__name__)


def build_output_path(
    output_dir: Path,
    project_id: str,
    processing_type: str,
    reporting_period: Optional[str],
) -> Path:
    if processing_type == "project_reporting":
        filename = f"{project_id}_project_reporting_{reporting_period}.json"
    else:
        filename = f"{project_id}_project_init.json"
    return output_dir / filename


def write_output(output: FinalOutput, output_path: Path) -> None:
    """Write the final output as JSON, creating the output folder if missing."""

    if not output_path.parent.exists():
        logger.info("Output folder '%s' not present, creating it.", output_path.parent)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as f:
        json.dump(output.model_dump(), f, indent=2, ensure_ascii=False, default=str)

    logger.info("Wrote output file: %s", output_path)
