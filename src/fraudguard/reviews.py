"""Team review records for future training (zero-training plan §14).

Document tampering (``DocumentVerdict``) and claim fraud (``FraudVerdict``) are
separate labels; both are required with no healthy default so an unreviewed
analysis can never be recorded as authentic/not-fraud. Records are appended to
an atomic JSON store keyed by ``analysis_id`` and keep a source document id
(image SHA-256 when available) to prevent train/test leakage.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator

from fraudguard.schemas import AnalysisReport, StrictModel

REVIEWS_VERSION = 1

_LOCK = threading.Lock()


class DocumentVerdict(StrEnum):
    AUTHENTIC = "AUTHENTIC"
    TAMPERED = "TAMPERED"
    INCONCLUSIVE = "INCONCLUSIVE"


class FraudVerdict(StrEnum):
    FRAUD = "FRAUD"
    NOT_FRAUD = "NOT_FRAUD"
    UNKNOWN = "UNKNOWN"


class ReviewValidationError(ValueError):
    """Raised when a review references evidence that is not in the analysis."""


class ReviewStoreError(ValueError):
    """Raised when the reviews file is corrupt or has an unexpected structure."""


def _validate_non_blank(value: str, label: str) -> str:
    if not value.strip():
        raise ValueError(f"{label} must not be blank")
    return value.strip()


class ReviewInput(StrictModel):
    """Payload submitted by the review team for one stored analysis."""

    reviewer_id: str
    document_verdict: DocumentVerdict
    fraud_verdict: FraudVerdict
    confirmed_evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    corrected_fields: dict[str, Any] = Field(default_factory=dict)
    review_note: str | None = Field(default=None, max_length=4000)

    @field_validator("reviewer_id")
    @classmethod
    def _reviewer_not_blank(cls, value: str) -> str:
        return _validate_non_blank(value, "reviewer_id")

    @field_validator("confirmed_evidence_ids", "rejected_evidence_ids")
    @classmethod
    def _valid_evidence_list(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            stripped = _validate_non_blank(item, "evidence id")
            if stripped in cleaned:
                raise ValueError("duplicate evidence ids are not allowed")
            cleaned.append(stripped)
        return cleaned

    @field_validator("review_note")
    @classmethod
    def _normalize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("corrected_fields")
    @classmethod
    def _valid_corrected_fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        for key in value:
            if not str(key).strip():
                raise ValueError("corrected_fields keys must not be blank")
        return value


class ReviewRecord(StrictModel):
    """Persisted team review record (plan §14)."""

    review_id: str = Field(min_length=1)
    analysis_id: str = Field(min_length=1)
    source_document_id: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    reviewed_at: datetime
    document_verdict: DocumentVerdict
    fraud_verdict: FraudVerdict
    confirmed_evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    corrected_fields: dict[str, Any] = Field(default_factory=dict)
    review_note: str | None = None

    @field_validator("review_id", "analysis_id", "source_document_id", "reviewer_id")
    @classmethod
    def _non_blank_identifier(cls, value: str) -> str:
        return _validate_non_blank(value, "identifier")

    @field_validator("reviewed_at")
    @classmethod
    def _reviewed_at_has_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("reviewed_at must include a timezone")
        return value


def _reviewable_evidence_ids(report: AnalysisReport) -> set[str]:
    package = report.evidence_package
    if package is None:
        return set()
    ids = {item.evidence_id for item in package.classical_evidence}
    ids.update(check.check_name for check in package.audit_checks)
    return ids


def build_review_record(
    payload: ReviewInput,
    *,
    report: AnalysisReport,
    now: datetime | None = None,
    review_id: str | None = None,
) -> ReviewRecord:
    """Validate a review payload against the stored report and build a record."""
    if set(payload.confirmed_evidence_ids) & set(payload.rejected_evidence_ids):
        raise ReviewValidationError(
            "confirmed_evidence_ids and rejected_evidence_ids must be disjoint"
        )
    known = _reviewable_evidence_ids(report)
    referenced = set(payload.confirmed_evidence_ids) | set(payload.rejected_evidence_ids)
    unknown = sorted(referenced - known)
    if unknown:
        raise ReviewValidationError(
            "unknown evidence ids for analysis: " + ", ".join(unknown)
        )
    reviewed_at = now if now is not None else datetime.now(UTC)
    if reviewed_at.tzinfo is None:
        raise ReviewValidationError("reviewed_at must include a timezone")
    return ReviewRecord(
        review_id=review_id or uuid4().hex,
        analysis_id=report.run_id,
        source_document_id=report.source_document_id or report.run_id,
        reviewer_id=payload.reviewer_id,
        reviewed_at=reviewed_at,
        document_verdict=payload.document_verdict,
        fraud_verdict=payload.fraud_verdict,
        confirmed_evidence_ids=list(payload.confirmed_evidence_ids),
        rejected_evidence_ids=list(payload.rejected_evidence_ids),
        corrected_fields=dict(payload.corrected_fields),
        review_note=payload.review_note,
    )


class ReviewStore:
    """Atomic JSON list of review records at ``path``."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def entries(self) -> list[ReviewRecord]:
        with _LOCK:
            return self._read()

    def for_analysis(self, analysis_id: str) -> list[ReviewRecord]:
        return [record for record in self.entries() if record.analysis_id == analysis_id]

    def append(self, record: ReviewRecord) -> None:
        with _LOCK:
            entries = self._read()
            entries.append(record)
            self._write(entries)

    def _read(self) -> list[ReviewRecord]:
        if not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ReviewStoreError(f"cannot read reviews {self._path}: {exc}") from exc
        if (
            not isinstance(data, dict)
            or data.get("version") != REVIEWS_VERSION
            or not isinstance(data.get("reviews"), list)
        ):
            raise ReviewStoreError(f"unexpected reviews structure in {self._path}")
        try:
            return [ReviewRecord.model_validate(item) for item in data["reviews"]]
        except ValidationError as exc:
            raise ReviewStoreError(f"invalid review entry in {self._path}: {exc}") from exc

    def _write(self, entries: list[ReviewRecord]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": REVIEWS_VERSION,
            "reviews": [entry.model_dump(mode="json") for entry in entries],
        }
        fd, tmp_name = tempfile.mkstemp(
            dir=self._path.parent, prefix=f".{self._path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self._path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
