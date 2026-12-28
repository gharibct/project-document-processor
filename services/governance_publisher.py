"""Publishes GovernanceExtractionResult suggestions to the ProjectGovernance
backend's ai-suggestions / ai-row-suggestions ingest API.

Everything here goes through the backend's own REST API (never a direct DB
write), matching AI-Implementation.md's "AI never writes directly to
business tables" principle - including the project_code/reporting_period/
reference-data lookups below, which read through the same API rather than
querying Postgres directly.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Iterator, Optional

import httpx

from models.governance_models import FieldSuggestion, GovernanceExtractionResult, RowSuggestion

logger = logging.getLogger(__name__)

BASELINE_PERIOD_CODE = "BASELINE"
PAGE_SIZE = 200

# project_profile fields that are FK ids: the extractor produces a
# human-readable name (see config/project_prompts.json's instructions for
# these field_keys), which must resolve to an existing reference-data row's
# UUID before the suggestion is published. Unmatched fields are dropped
# rather than guessed.
FK_REFERENCE_FIELDS: dict[str, tuple[str, str]] = {
    "project_type_id": ("/project-types", "name"),
    "organization_id": ("/organizations", "name"),
    "geo_id": ("/geos", "name"),
    "account_id": ("/accounts", "name"),
    "project_manager_id": ("/users", "full_name"),
}


class GovernancePublishError(RuntimeError):
    """Raised when the extraction result cannot be published (config, lookup, or API failure)."""


class PublishSummary:
    def __init__(self) -> None:
        self.fields_published: dict[str, int] = {}
        self.rows_published: dict[str, int] = {}
        self.fields_dropped_unresolved_fk: list[str] = []
        self.screens_failed: list[str] = []

    def record_fields(self, screen: str, count: int) -> None:
        if count:
            self.fields_published[screen] = count

    def record_rows(self, screen: str, count: int) -> None:
        if count:
            self.rows_published[screen] = count

    def print_summary(self) -> None:
        print()
        print("=== Governance publish summary ===")
        for screen, count in self.fields_published.items():
            print(f"  ai_field_suggestions[{screen}]: {count}")
        for screen, count in self.rows_published.items():
            print(f"  ai_row_suggestions[{screen}]: {count}")
        if self.fields_dropped_unresolved_fk:
            print(f"  Dropped (no matching reference-data row): {', '.join(self.fields_dropped_unresolved_fk)}")
        if self.screens_failed:
            print(f"  FAILED to publish (see log above for details): {', '.join(self.screens_failed)}")
        if not self.fields_published and not self.rows_published:
            print("  Nothing published (no suggestions survived extraction/resolution).")


class GovernanceClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 30.0) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), headers={"X-API-Key": api_key}, timeout=timeout
        )

    def close(self) -> None:
        self._client.close()

    def _post_with_retry(self, path: str, payload: dict, attempts: int = 3) -> httpx.Response:
        """Retries after a short pause on a 5xx (server-side, plausibly
        transient) response OR a transport-level failure (connection reset/
        timeout - observed in practice against this dev server under rapid
        back-to-back requests). Never retries a 4xx, which reflects a real
        problem with the payload/lookup that a retry won't fix."""

        last_exc: Optional[httpx.HTTPError] = None
        for attempt in range(attempts):
            try:
                response = self._client.post(path, json=payload)
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    logger.warning("POST %s failed (%s); retrying.", path, exc)
                    time.sleep(1.5)
                continue

            if response.status_code < 500:
                response.raise_for_status()
                return response

            last_exc = httpx.HTTPStatusError(
                f"Server error '{response.status_code}' for url '{response.request.url}'",
                request=response.request,
                response=response,
            )
            if attempt < attempts - 1:
                logger.warning("POST %s returned %s; retrying.", path, response.status_code)
                time.sleep(1.5)
        raise last_exc  # type: ignore[misc]

    def __enter__(self) -> "GovernanceClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _paginate(self, path: str) -> Iterator[dict]:
        skip = 0
        while True:
            response = self._client.get(path, params={"skip": skip, "limit": PAGE_SIZE})
            response.raise_for_status()
            page = response.json()
            items = page.get("items", [])
            yield from items
            skip += PAGE_SIZE
            if not items or skip >= page.get("total", 0):
                break

    def find_project_id(self, project_code: str) -> Optional[str]:
        for item in self._paginate("/projects"):
            if item.get("project_code") == project_code:
                return item["id"]
        return None

    def find_period_id(self, code: str) -> Optional[str]:
        for item in self._paginate("/reporting-periods"):
            if item.get("code") == code:
                return item["id"]
        return None

    def find_reference_id(self, path: str, name_field: str, name: str) -> Optional[str]:
        target = name.strip().lower()
        for item in self._paginate(path):
            if str(item.get(name_field, "")).strip().lower() == target:
                return item["id"]
        return None

    def post_field_suggestions(self, project_id: str, screen: str, period_id: str, fields: list[FieldSuggestion]) -> None:
        payload = {
            "screen": screen,
            "period_id": period_id,
            "fields": [f.model_dump(exclude_none=True) for f in fields],
        }
        self._post_with_retry(f"/projects/{project_id}/ai-suggestions", payload)

    def post_row_suggestions(self, project_id: str, screen: str, period_id: str, rows: list[RowSuggestion]) -> None:
        payload = {
            "screen": screen,
            "period_id": period_id,
            "rows": [r.model_dump(exclude_none=True) for r in rows],
        }
        self._post_with_retry(f"/projects/{project_id}/ai-row-suggestions", payload)


def _build_client_from_env() -> GovernanceClient:
    base_url = os.getenv("GOVERNANCE_API_BASE_URL")
    api_key = os.getenv("GOVERNANCE_API_KEY")
    if not base_url:
        raise GovernancePublishError("GOVERNANCE_API_BASE_URL environment variable is not set.")
    if not api_key:
        raise GovernancePublishError("GOVERNANCE_API_KEY environment variable is not set.")
    return GovernanceClient(base_url, api_key)


def _resolve_fk_fields(client: GovernanceClient, fields: list[FieldSuggestion], summary: PublishSummary) -> list[FieldSuggestion]:
    resolved: list[FieldSuggestion] = []
    for field in fields:
        reference = FK_REFERENCE_FIELDS.get(field.field_key)
        if reference is None:
            resolved.append(field)
            continue

        path, name_field = reference
        matched_id = client.find_reference_id(path, name_field, field.value)
        if matched_id is None:
            logger.warning(
                "No reference-data match for %s='%s'; dropping this suggestion.", field.field_key, field.value
            )
            summary.fields_dropped_unresolved_fk.append(field.field_key)
            continue

        resolved.append(field.model_copy(update={"value": matched_id}))

    return resolved


def publish_governance_suggestions(
    result: GovernanceExtractionResult,
    project_code: str,
    processing_type: str,
    reporting_period: Optional[str],
) -> PublishSummary:
    """Resolve project_code/reporting_period to their DB UUIDs, resolve
    project_profile's FK-name fields, and POST every non-empty screen's
    batch to the ProjectGovernance ingest API. Raises GovernancePublishError
    on any lookup failure (project/period not found) rather than publishing
    against a guessed id."""

    summary = PublishSummary()

    with _build_client_from_env() as client:
        project_id = client.find_project_id(project_code)
        if project_id is None:
            raise GovernancePublishError(f"No project found with project_code='{project_code}'.")

        period_code = BASELINE_PERIOD_CODE if processing_type == "project_init" else reporting_period
        if not period_code:
            raise GovernancePublishError("No reporting period available to resolve a period_id.")
        period_id = client.find_period_id(period_code)
        if period_id is None:
            raise GovernancePublishError(
                f"No reporting_periods row found with code='{period_code}'. "
                "Create it in ProjectGovernance before publishing."
            )

        for screen, fields in result.field_suggestions.items():
            resolved_fields = _resolve_fk_fields(client, fields, summary) if screen == "project_profile" else fields
            if not resolved_fields:
                continue
            try:
                client.post_field_suggestions(project_id, screen, period_id, resolved_fields)
            except httpx.HTTPError as exc:
                logger.error("Failed to publish field suggestions for screen '%s': %s", screen, exc)
                summary.screens_failed.append(screen)
                continue
            summary.record_fields(screen, len(resolved_fields))

        for screen, rows in result.row_suggestions.items():
            if not rows:
                continue
            try:
                client.post_row_suggestions(project_id, screen, period_id, rows)
            except httpx.HTTPError as exc:
                logger.error("Failed to publish row suggestions for screen '%s': %s", screen, exc)
                summary.screens_failed.append(screen)
                continue
            summary.record_rows(screen, len(rows))

    return summary
