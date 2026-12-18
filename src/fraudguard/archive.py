"""SQLite-backed pHash archive with one-time legacy JSON migration (ADR-086).

The store uses short-lived WAL connections and ``BEGIN IMMEDIATE`` transactions,
so concurrent threads/processes can append without losing records. When the
configured path is a legacy ``.json`` file, the file is only read once for
migration and left untouched on disk; new data lives in a sibling ``.db`` file.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from fraudguard.imaging import hamming_distance, validate_phash
from fraudguard.schemas import ArchiveEntry, DuplicateCandidate
from fraudguard.storage import (
    connect_sqlite,
    ensure_migrations_table,
    immediate_transaction,
    resolve_store_paths,
)

ARCHIVE_VERSION = 1
_MIGRATION_NAME = "archive_json_v1"
_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS archive_entries (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL,
    phash_hex TEXT NOT NULL,
    filename TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    claim_id TEXT
)
"""


class ArchiveError(ValueError):
    """Raised when the archive store is corrupt or has an unexpected structure."""


class PhashArchive:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._db_path, self._legacy_json_path = resolve_store_paths(path)

    @property
    def path(self) -> Path:
        return self._path

    @property
    def db_path(self) -> Path:
        return self._db_path

    def entries(self) -> list[ArchiveEntry]:
        if not self._db_path.exists() and not self._legacy_exists():
            return []
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            self._migrate_legacy(connection)
            rows = connection.execute(
                "SELECT doc_id, phash_hex, filename, created_at, source, claim_id "
                "FROM archive_entries ORDER BY seq"
            ).fetchall()
            return [self._entry_from_row(row) for row in rows]
        except ArchiveError:
            raise
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ArchiveError(f"cannot read archive {self._db_path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def append(self, entry: ArchiveEntry) -> None:
        connection: sqlite3.Connection | None = None
        try:
            connection = connect_sqlite(self._db_path)
            self._ensure_schema(connection)
            self._migrate_legacy(connection)
            with immediate_transaction(connection):
                self._insert_entry(connection, entry)
        except ArchiveError:
            raise
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ArchiveError(f"cannot write archive {self._db_path}: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def find_similar(
        self,
        phash_hex: str,
        max_distance: int,
        *,
        exclude_claim_id: str | None = None,
    ) -> list[DuplicateCandidate]:
        if not 0 <= max_distance <= 64:
            raise ValueError("max_distance must be between 0 and 64")
        validate_phash(phash_hex)
        candidates = []
        for entry in self.entries():
            if exclude_claim_id and entry.claim_id == exclude_claim_id:
                continue
            distance = hamming_distance(phash_hex, entry.phash_hex)
            if distance <= max_distance:
                candidates.append(
                    DuplicateCandidate(
                        doc_id=entry.doc_id,
                        filename=entry.filename,
                        hamming_distance=distance,
                        created_at=entry.created_at,
                    )
                )
        candidates.sort(key=lambda c: c.hamming_distance)
        return candidates

    def _legacy_exists(self) -> bool:
        return self._legacy_json_path is not None and self._legacy_json_path.is_file()

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        ensure_migrations_table(connection)
        connection.execute(_CREATE_TABLE)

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
            existing = connection.execute(
                "SELECT COUNT(*) FROM archive_entries"
            ).fetchone()[0]
            if existing == 0:
                for entry in self._read_legacy_json(legacy):
                    self._insert_entry(connection, entry)
            connection.execute(
                "INSERT OR REPLACE INTO store_migrations (name, applied_at) "
                "VALUES (?, ?)",
                (_MIGRATION_NAME, datetime.now(UTC).isoformat()),
            )

    def _read_legacy_json(self, path: Path) -> list[ArchiveEntry]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArchiveError(f"cannot read archive {path}: {exc}") from exc
        if (
            not isinstance(data, dict)
            or data.get("version") != ARCHIVE_VERSION
            or not isinstance(data.get("entries"), list)
        ):
            raise ArchiveError(f"unexpected archive structure in {path}")
        try:
            return [ArchiveEntry.model_validate(item) for item in data["entries"]]
        except ValidationError as exc:
            raise ArchiveError(f"invalid archive entry in {path}: {exc}") from exc

    def _insert_entry(
        self, connection: sqlite3.Connection, entry: ArchiveEntry
    ) -> None:
        connection.execute(
            "INSERT INTO archive_entries "
            "(doc_id, phash_hex, filename, created_at, source, claim_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                entry.doc_id,
                entry.phash_hex,
                entry.filename,
                entry.created_at.isoformat(),
                entry.source,
                entry.claim_id,
            ),
        )

    def _entry_from_row(self, row: sqlite3.Row) -> ArchiveEntry:
        try:
            return ArchiveEntry.model_validate(
                {
                    "doc_id": row["doc_id"],
                    "phash_hex": row["phash_hex"],
                    "filename": row["filename"],
                    "created_at": datetime.fromisoformat(row["created_at"]),
                    "source": row["source"],
                    "claim_id": row["claim_id"],
                }
            )
        except (ValidationError, ValueError) as exc:
            raise ArchiveError(
                f"invalid archive entry in {self._db_path}: {exc}"
            ) from exc
