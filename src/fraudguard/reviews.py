"""Team review records for future training (zero-training plan §14, ADR-086).

Document tampering (``DocumentVerdict``) and claim fraud (``FraudVerdict``) are
separate labels; both are required with no healthy default so an unreviewed
analysis can never be recorded as authentic/not-fraud. Records are appended to
a SQLite store keyed by ``analysis_id`` and keep a source document id (image
SHA-256 when available) to prevent train/test leakage. Legacy JSON files are
migrated once and left untouched.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator

from fraudguard.schemas import AnalysisReport, StrictModel
from fraudguard.storage import (
    connect_sqlite,
    ensure_migrations_table,
    immediate_transaction,
    resolve_store_paths,
)

REVIEWS_VERSION = 1
_MIGRATION_NAME = "reviews_json_v1"
_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id TEXT NOT NULL,
    analysis_id TEXT NOT NULL,
    payload TEXT NOT NULL
)
"""
_CREATE_INDEX = (
    "CREATE INDEX IF NOT EXISTS idx_reviews_analysis_id ON reviews(analysis_id, seq)"
)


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
    """Raised when the reviews store is corrupt or has an unexpected structure."""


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
    """SQLite list of review records with one-time legacy JSON migration."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._db_path, self._legacy_json_path = resolve_store_paths(path)

    @property
    def path(self) -> Path:
        return self._path

    @property
    def db_path(self) -> Path:
        return self._db_path

    def entries(self) -> list[ReviewRecord]:
        if not self._db_path.exists() and not self._legacy_exists():
            return []
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            self._migrate_legacy(connection)
            rows = connection.execute(
                "SELECT payload FROM reviews ORDER BY seq"
            ).fetchall()
            return [self._record_from_payload(row["payload"]) for row in rows]
        except ReviewStoreError:
            raise
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ReviewStoreError(f"cannot read reviews {self._db_path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def for_analysis(self, analysis_id: str) -> list[ReviewRecord]:
        if not self._db_path.exists() and not self._legacy_exists():
            return []
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            self._migrate_legacy(connection)
            rows = connection.execute(
                "SELECT payload FROM reviews WHERE analysis_id = ? ORDER BY seq",
                (analysis_id,),
            ).fetchall()
            return [self._record_from_payload(row["payload"]) for row in rows]
        except ReviewStoreError:
            raise
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ReviewStoreError(f"cannot read reviews {self._db_path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def append(self, record: ReviewRecord) -> None:
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            self._migrate_legacy(connection)
            with immediate_transaction(connection):
                connection.execute(
                    "INSERT INTO reviews (review_id, analysis_id, payload) VALUES (?, ?, ?)",
                    (
                        record.review_id,
                        record.analysis_id,
                        record.model_dump_json(),
                    ),
                )
        except ReviewStoreError:
            raise
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ReviewStoreError(f"cannot write reviews {self._db_path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def _legacy_exists(self) -> bool:
        return self._legacy_json_path is not None and self._legacy_json_path.is_file()

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        ensure_migrations_table(connection)
        connection.execute(_CREATE_TABLE)
        connection.execute(_CREATE_INDEX)

    def _migrate_legacy(self, connection: sqlite3.Connection) -> None:
        legacy = self._legacy_json_path
        if legacy is None or not legacy.is_file():
            return
        with immediate_transaction(connection):
            marker = connection.execute(
                "SELECT 1 FROM store_migrations WHERE name = ?",
                (_MIGRATION_NAME,),
            ).fetchone()
            if marker is not None:
                return
            existing = connection.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
            if existing == 0:
                for record in self._read_legacy_json(legacy):
                    connection.execute(
                        "INSERT INTO reviews (review_id, analysis_id, payload) VALUES (?, ?, ?)",
                        (
                            record.review_id,
                            record.analysis_id,
                            record.model_dump_json(),
                        ),
                    )
            connection.execute(
                "INSERT OR REPLACE INTO store_migrations (name, applied_at) VALUES (?, ?)",
                (_MIGRATION_NAME, datetime.now(UTC).isoformat()),
            )

    def _read_legacy_json(self, path: Path) -> list[ReviewRecord]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ReviewStoreError(f"cannot read reviews {path}: {exc}") from exc
        if (
            not isinstance(data, dict)
            or data.get("version") != REVIEWS_VERSION
            or not isinstance(data.get("reviews"), list)
        ):
            raise ReviewStoreError(f"unexpected reviews structure in {path}")
        try:
            return [ReviewRecord.model_validate(item) for item in data["reviews"]]
        except ValidationError as exc:
            raise ReviewStoreError(f"invalid review entry in {path}: {exc}") from exc

    def _record_from_payload(self, payload: str) -> ReviewRecord:
        try:
            return ReviewRecord.model_validate_json(payload)
        except ValidationError as exc:
            raise ReviewStoreError(
                f"invalid review entry in {self._db_path}: {exc}"
            ) from exc
