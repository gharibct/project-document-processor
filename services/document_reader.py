"""Finds and reads every supported document type in a project's input folder."""

from __future__ import annotations

import logging
from pathlib import Path

from services import csv_reader, docx_reader, email_reader, excel_reader, image_reader, pdf_reader, pptx_reader, text_reader
from services.document_types import DocumentReadResult

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".xlsx",
    ".xls",
    ".pptx",
    ".csv",
    ".txt",
    ".eml",
    ".msg",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".bmp",
}

# Legacy binary formats we recognize but cannot parse without extra system
# tooling (e.g. LibreOffice/antiword). Flagged clearly instead of silently
# ignored or crashing.
UNSUPPORTED_LEGACY_EXTENSIONS = {
    ".doc": "Legacy .doc format is not supported. Convert it to .docx and re-run.",
    ".ppt": "Legacy .ppt format is not supported. Convert it to .pptx and re-run.",
}

_ALL_RECOGNIZED_EXTENSIONS = SUPPORTED_EXTENSIONS | set(UNSUPPORTED_LEGACY_EXTENSIONS)


def find_input_files(input_dir: Path) -> list[Path]:
    """Return every file directly inside input_dir with a recognized extension, sorted by name.

    Files starting with "." (hidden files, e.g. .DS_Store) or "~" (temp/lock
    files created by Word/Excel/PowerPoint while a file is open, e.g.
    ~$report.docx) are ignored.
    """

    return sorted(
        p
        for p in input_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in _ALL_RECOGNIZED_EXTENSIONS
        and not p.name.startswith((".", "~"))
    )


def read_document(path: Path) -> DocumentReadResult:
    """Read one document, dispatching to the appropriate reader by file extension."""

    suffix = path.suffix.lower()
    document_name = path.name

    if suffix in UNSUPPORTED_LEGACY_EXTENSIONS:
        reason = UNSUPPORTED_LEGACY_EXTENSIONS[suffix]
        logger.warning("Skipping '%s': %s", document_name, reason)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False, reason=reason)

    if suffix == ".pdf":
        return pdf_reader.read_pdf(path)
    if suffix == ".docx":
        return docx_reader.read_docx(path)
    if suffix in (".xlsx", ".xls"):
        return excel_reader.read_excel(path)
    if suffix == ".pptx":
        return pptx_reader.read_pptx(path)
    if suffix == ".csv":
        return csv_reader.read_csv(path)
    if suffix == ".txt":
        return text_reader.read_txt(path)
    if suffix in (".eml", ".msg"):
        return email_reader.read_email(path)
    if suffix in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"):
        return image_reader.read_image(path)

    reason = f"Unsupported file type '{suffix}'"
    logger.warning("Skipping '%s': %s", document_name, reason)
    return DocumentReadResult(document_name=document_name, chunks=[], has_text=False, reason=reason)
