"""Persistent SQLite job store and background analysis workers (ADR-086).

``POST /v1/analyses`` validates and stores the upload as a ``PENDING`` job; a
daemon worker thread claims it atomically, runs the existing
``pipeline.run_analysis`` with an overall timeout, and records ``COMPLETED`` or
a safe ``FAILED`` error code. Input bytes live in the run directory until the
job reaches a terminal state so pending jobs can be resumed after a restart.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import sqlite3
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import Field, ValidationError, field_validator

from fraudguard.config import Settings
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import AnalysisReport, AnalysisRequest, StrictModel
from fraudguard.storage import (
    connect_sqlite,
    ensure_migrations_table,
    immediate_transaction,
)
from fraudguard.vlm.base import VLMClient

logger = logging.getLogger(__name__)

_ANALYSIS_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_SAFE_ERROR_CODE_RE = re.compile(r"^[a-z_]+$")
_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS jobs (
    analysis_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    error_code TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    request_json TEXT NOT NULL DEFAULT '{}'
)
"""
_CREATE_INDEX = "CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, created_at)"


class JobStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class JobStoreError(ValueError):
    """Raised when the SQLite jobs store fails or is corrupt."""


class JobRecord(StrictModel):
    analysis_id: str = Field(min_length=1)
    status: JobStatus
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_code: str | None = None
    attempts: int = Field(default=0, ge=0)

    @field_validator("analysis_id")
    @classmethod
    def _analysis_id_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("analysis_id must not be blank")
        return value

    @field_validator("error_code")
    @classmethod
    def _safe_error_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _SAFE_ERROR_CODE_RE.fullmatch(value):
            raise ValueError("error_code must be a lowercase safe code")
        return value


class JobAccepted(StrictModel):
    analysis_id: str = Field(min_length=1)
    status: JobStatus = JobStatus.PENDING


class JobStatusResponse(StrictModel):
    analysis_id: str = Field(min_length=1)
    status: JobStatus
    message_fa: str | None = None


@dataclass(frozen=True)
class JobState:
    record: JobRecord
    declared_total: str | None
    declared_date: str | None
    claim_id: str | None


class JobStore:
    """SQLite job table with atomic status transitions and restart recovery."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)

    @property
    def db_path(self) -> Path:
        return self._db_path

    def db_exists(self) -> bool:
        return self._db_path.exists()

    def create(
        self,
        analysis_id: str,
        *,
        declared_total: str | None = None,
        declared_date: str | None = None,
        claim_id: str | None = None,
        now: datetime | None = None,
    ) -> JobRecord:
        timestamp = _utc_now(now)
        record = JobRecord(
            analysis_id=analysis_id,
            status=JobStatus.PENDING,
            created_at=timestamp,
        )
        request_payload = {
            "declared_total": declared_total,
            "declared_date": declared_date,
            "claim_id": claim_id,
        }
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            with immediate_transaction(connection):
                connection.execute(
                    "INSERT INTO jobs "
                    "(analysis_id, status, created_at, request_json) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        record.analysis_id,
                        record.status.value,
                        record.created_at.isoformat(),
                        json.dumps(request_payload, ensure_ascii=False),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise JobStoreError(f"job already exists: {analysis_id}") from exc
        except (sqlite3.Error, OSError) as exc:
            raise JobStoreError(f"cannot create job {self._db_path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()
        return record

    def get(self, analysis_id: str) -> JobState | None:
        if not self._db_path.exists():
            return None
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            row = connection.execute(
                "SELECT * FROM jobs WHERE analysis_id = ?", (analysis_id,)
            ).fetchone()
            return self._state_from_row(row) if row is not None else None
        except JobStoreError:
            raise
        except sqlite3.Error as exc:
            raise JobStoreError(f"cannot read job {analysis_id}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def list_by_status(self, status: JobStatus) -> list[JobState]:
        if not self._db_path.exists():
            return []
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            rows = connection.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at, analysis_id",
                (status.value,),
            ).fetchall()
            return [self._state_from_row(row) for row in rows]
        except JobStoreError:
            raise
        except sqlite3.Error as exc:
            raise JobStoreError(f"cannot list jobs: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def mark_processing(self, analysis_id: str, *, now: datetime | None = None) -> bool:
        timestamp = _utc_now(now).isoformat()
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            with immediate_transaction(connection):
                cursor = connection.execute(
                    "UPDATE jobs SET status = ?, started_at = ?, finished_at = NULL, "
                    "error_code = NULL, attempts = attempts + 1 "
                    "WHERE analysis_id = ? AND status = ?",
                    (
                        JobStatus.PROCESSING.value,
                        timestamp,
                        analysis_id,
                        JobStatus.PENDING.value,
                    ),
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise JobStoreError(f"cannot claim job {analysis_id}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def mark_completed(self, analysis_id: str, *, now: datetime | None = None) -> bool:
        timestamp = _utc_now(now).isoformat()
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            with immediate_transaction(connection):
                cursor = connection.execute(
                    "UPDATE jobs SET status = ?, finished_at = ?, error_code = NULL "
                    "WHERE analysis_id = ? AND status = ?",
                    (
                        JobStatus.COMPLETED.value,
                        timestamp,
                        analysis_id,
                        JobStatus.PROCESSING.value,
                    ),
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise JobStoreError(f"cannot complete job {analysis_id}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def mark_failed(
        self,
        analysis_id: str,
        error_code: str,
        *,
        now: datetime | None = None,
    ) -> bool:
        if not _SAFE_ERROR_CODE_RE.fullmatch(error_code):
            raise ValueError("error_code must be a lowercase safe code")
        timestamp = _utc_now(now).isoformat()
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            with immediate_transaction(connection):
                cursor = connection.execute(
                    "UPDATE jobs SET status = ?, finished_at = ?, error_code = ? "
                    "WHERE analysis_id = ? AND status IN (?, ?)",
                    (
                        JobStatus.FAILED.value,
                        timestamp,
                        error_code,
                        analysis_id,
                        JobStatus.PENDING.value,
                        JobStatus.PROCESSING.value,
                    ),
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise JobStoreError(f"cannot fail job {analysis_id}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def requeue_interrupted(
        self, *, max_attempts: int, now: datetime | None = None
    ) -> None:
        """Requeue crashed ``PROCESSING`` jobs while attempts remain; else fail."""
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if not self._db_path.exists():
            return
        timestamp = _utc_now(now).isoformat()
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            with immediate_transaction(connection):
                rows = connection.execute(
                    "SELECT analysis_id, attempts FROM jobs WHERE status = ?",
                    (JobStatus.PROCESSING.value,),
                ).fetchall()
                for row in rows:
                    if int(row["attempts"]) < max_attempts:
                        connection.execute(
                            "UPDATE jobs SET status = ?, started_at = NULL, "
                            "error_code = NULL WHERE analysis_id = ?",
                            (JobStatus.PENDING.value, row["analysis_id"]),
                        )
                    else:
                        connection.execute(
                            "UPDATE jobs SET status = ?, finished_at = ?, "
                            "error_code = ? WHERE analysis_id = ?",
                            (
                                JobStatus.FAILED.value,
                                timestamp,
                                "interrupted",
                                row["analysis_id"],
                            ),
                        )
        except sqlite3.Error as exc:
            raise JobStoreError(f"cannot recover jobs: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        ensure_migrations_table(connection)
        connection.execute(_CREATE_TABLE)
        connection.execute(_CREATE_INDEX)

    def _state_from_row(self, row: sqlite3.Row) -> JobState:
        try:
            record = JobRecord(
                analysis_id=row["analysis_id"],
                status=JobStatus(row["status"]),
                created_at=datetime.fromisoformat(row["created_at"]),
                started_at=_optional_datetime(row["started_at"]),
                finished_at=_optional_datetime(row["finished_at"]),
                error_code=row["error_code"],
                attempts=int(row["attempts"]),
            )
            payload = json.loads(row["request_json"] or "{}")
        except (ValueError, TypeError, ValidationError) as exc:
            raise JobStoreError(f"invalid job row in {self._db_path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise JobStoreError(f"invalid job payload in {self._db_path}")
        declared_total = payload.get("declared_total")
        declared_date = payload.get("declared_date")
        claim_id = payload.get("claim_id")
        return JobState(
            record=record,
            declared_total=str(declared_total) if declared_total is not None else None,
            declared_date=str(declared_date) if declared_date is not None else None,
            claim_id=str(claim_id) if claim_id is not None else None,
        )


class JobManager:
    """Create jobs, run analysis workers with timeout, and recover pending jobs."""

    def __init__(
        self,
        *,
        settings: Settings,
        client: VLMClient | None,
        store: JobStore | None = None,
        runner: Callable[..., AnalysisReport] | None = None,
        timeout_seconds: float | None = None,
        max_attempts: int | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._store = store if store is not None else JobStore(settings.database_path)
        self._runner = runner if runner is not None else run_analysis
        self._timeout_seconds = float(
            timeout_seconds if timeout_seconds is not None else settings.job_timeout_seconds
        )
        self._max_attempts = int(
            max_attempts if max_attempts is not None else settings.job_max_attempts
        )
        if self._timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        if self._max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self._artifacts_dir = Path(settings.artifacts_dir)

    @property
    def store(self) -> JobStore:
        return self._store

    def input_path(self, analysis_id: str) -> Path:
        if not _ANALYSIS_ID_RE.fullmatch(analysis_id):
            raise ValueError("invalid analysis_id")
        return self._artifacts_dir / analysis_id / ".job_input"

    def submit(
        self,
        analysis_id: str,
        raw_bytes: bytes,
        *,
        declared_total: str | None = None,
        declared_date: str | None = None,
        claim_id: str | None = None,
    ) -> JobRecord:
        """Persist input bytes + PENDING job, then spawn one daemon worker."""
        if not raw_bytes:
            raise ValueError("raw_bytes must not be empty")
        input_path = self.input_path(analysis_id)
        self._write_input(input_path, raw_bytes)
        try:
            record = self._store.create(
                analysis_id,
                declared_total=declared_total,
                declared_date=declared_date,
                claim_id=claim_id,
            )
        except Exception:
            input_path.unlink(missing_ok=True)
            raise
        self._spawn(analysis_id)
        return record

    def recover_pending(self) -> None:
        """Requeue interrupted jobs and spawn workers for pending jobs (startup)."""
        if not self._store.db_exists():
            return
        self._store.requeue_interrupted(max_attempts=self._max_attempts)
        for state in self._store.list_by_status(JobStatus.PENDING):
            analysis_id = state.record.analysis_id
            try:
                input_path = self.input_path(analysis_id)
            except ValueError:
                self._store.mark_failed(analysis_id, "input_missing")
                continue
            if not input_path.is_file():
                self._store.mark_failed(analysis_id, "input_missing")
                continue
            self._spawn(analysis_id)

    def _spawn(self, analysis_id: str) -> None:
        thread = threading.Thread(
            target=self._run_job,
            args=(analysis_id,),
            name=f"fg-job-{analysis_id[:8]}",
            daemon=True,
        )
        thread.start()

    def _run_job(self, analysis_id: str) -> None:
        input_path: Path | None = None
        try:
            if not self._store.mark_processing(analysis_id):
                return
            state = self._store.get(analysis_id)
            input_path = self.input_path(analysis_id)
            if state is None or not input_path.is_file():
                self._store.mark_failed(analysis_id, "input_missing")
                logger.warning(
                    "analysis job missing input analysis_id=%s", analysis_id
                )
                return
            raw_bytes = input_path.read_bytes()
            declared_total = (
                Decimal(state.declared_total)
                if state.declared_total not in (None, "")
                else None
            )
            request = AnalysisRequest(
                file_bytes=raw_bytes,
                declared_total=declared_total,
                declared_date=state.declared_date,
                claim_id=state.claim_id,
            )
            error_code = self._execute_with_timeout(request, analysis_id)
            if error_code == "ok":
                self._store.mark_completed(analysis_id)
            else:
                self._store.mark_failed(analysis_id, error_code)
        except Exception as exc:  # noqa: BLE001 - job failures stay isolated
            logger.error(
                "analysis job failed analysis_id=%s error_type=%s",
                analysis_id,
                type(exc).__name__,
            )
            try:
                self._store.mark_failed(analysis_id, "analysis_failed")
            except Exception:  # noqa: BLE001
                logger.exception("analysis job status update failed analysis_id=%s", analysis_id)
        finally:
            if input_path is not None:
                try:
                    input_path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("job input cleanup failed analysis_id=%s", analysis_id)

    def _execute_with_timeout(
        self, request: AnalysisRequest, analysis_id: str
    ) -> str:
        outcome: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

        def run_pipeline() -> None:
            try:
                report = self._runner(
                    request,
                    settings=self._settings,
                    client=self._client,
                    run_id=analysis_id,
                )
            except Exception as exc:  # noqa: BLE001 - captured as safe error code
                outcome.put(("error", exc))
            else:
                outcome.put(("ok", report))

        worker = threading.Thread(
            target=run_pipeline,
            name=f"fg-pipeline-{analysis_id[:8]}",
            daemon=True,
        )
        worker.start()
        try:
            kind, payload = outcome.get(timeout=self._timeout_seconds)
        except queue.Empty:
            logger.warning("analysis job timed out analysis_id=%s", analysis_id)
            return "timeout"
        if kind == "ok":
            if getattr(payload, "public_result", None) is not None:
                return "ok"
            return "analysis_failed"
        if isinstance(payload, Exception):
            logger.error(
                "analysis job pipeline error analysis_id=%s error_type=%s",
                analysis_id,
                type(payload).__name__,
            )
        return "analysis_failed"

    @staticmethod
    def _write_input(path: Path, raw_bytes: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise


def _utc_now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _optional_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)
