"""Reads email files (.eml and Outlook .msg) into a single text chunk."""

from __future__ import annotations

import email
import logging
from email import policy
from pathlib import Path

import extract_msg

from services.document_types import DocumentReadResult, split_into_chunks

logger = logging.getLogger(__name__)


def _header_block(from_: str, to: str, date: str, subject: str) -> str:
    return "\n".join(
        [
            f"From: {from_}",
            f"To: {to}",
            f"Date: {date}",
            f"Subject: {subject}",
        ]
    )


def _read_eml(path: Path) -> DocumentReadResult:
    document_name = path.name

    try:
        with path.open("rb") as f:
            message = email.message_from_binary_file(f, policy=policy.default)
    except Exception as exc:
        logger.error("Failed to open email file '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    body = ""
    body_part = message.get_body(preferencelist=("plain", "html"))
    if body_part is not None:
        try:
            body = body_part.get_content()
        except Exception as exc:
            logger.warning("Failed to read body of '%s': %s", document_name, exc)

    header = _header_block(
        message.get("From", ""), message.get("To", ""), message.get("Date", ""), message.get("Subject", "")
    )
    text = f"{header}\n\n{body}".strip()

    if not text:
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks = split_into_chunks(document_name, page_number=1, text=text)
    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=True)


def _read_msg(path: Path) -> DocumentReadResult:
    document_name = path.name

    try:
        message = extract_msg.Message(str(path))
    except Exception as exc:
        logger.error("Failed to open Outlook message '%s': %s", document_name, exc)
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    try:
        header = _header_block(
            message.sender or "", message.to or "", str(message.date or ""), message.subject or ""
        )
        body = (message.body or "").strip()
    finally:
        message.close()

    text = f"{header}\n\n{body}".strip()

    if not text:
        return DocumentReadResult(document_name=document_name, chunks=[], has_text=False)

    chunks = split_into_chunks(document_name, page_number=1, text=text)
    return DocumentReadResult(document_name=document_name, chunks=chunks, has_text=True)


def read_email(path: Path) -> DocumentReadResult:
    """Read an .eml or Outlook .msg file as a single text chunk (page_number=1)."""

    if path.suffix.lower() == ".msg":
        return _read_msg(path)
    return _read_eml(path)
