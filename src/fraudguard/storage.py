"""Shared SQLite helpers for multi-writer stores (zero-training plan §10, ADR-086).

Archive, reviews, jobs and the shared rate limiter all use short-lived SQLite
connections in WAL mode with ``BEGIN IMMEDIATE`` transactions. Legacy JSON
paths remain migration inputs only and are never deleted.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_SQLITE_SUFFIXES = frozenset({".db", ".sqlite", ".sqlite3"})
BUSY_TIMEOUT_MS = 30_000
_SETUP_RETRY_SECONDS = 15.0


def resolve_store_paths(path: Path | str) -> tuple[Path, Path | None]:
    """Return ``(sqlite_path, legacy_json_path)`` for a configured store path.

    Explicit ``.db``/``.sqlite``/``.sqlite3`` paths are used as-is. Other paths
    (legacy ``.json`` files) keep the configured path as the read-only legacy
    migration input and place the SQLite database next to it with a ``.db``
    suffix.
    """
    configured = Path(path)
    if configured.suffix.lower() in _SQLITE_SUFFIXES:
        return configured, None
    return configured.with_suffix(".db"), configured


def connect_sqlite(db_path: Path) -> sqlite3.Connection:
    """Open a configured SQLite connection, creating parent directories.

    Switching a fresh database to WAL can hit ``SQLITE_BUSY`` before the busy
    handler applies, so connection setup retries briefly on lock/busy errors.
    Existing WAL databases skip the mode switch entirely.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + _SETUP_RETRY_SECONDS
    while True:
        connection = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA foreign_keys=ON")
            mode_row = connection.execute("PRAGMA journal_mode").fetchone()
            mode = str(mode_row[0]).lower() if mode_row is not None else ""
            if mode != "wal":
                connection.execute("PRAGMA journal_mode=WAL")
            return connection
        except sqlite3.OperationalError as exc:
            connection.close()
            message = str(exc).lower()
            if (
                ("locked" not in message and "busy" not in message)
                or time.monotonic() >= deadline
            ):
                raise
            time.sleep(0.02)
        except BaseException:
            connection.close()
            raise


@contextmanager
def immediate_transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a write transaction with a write lock taken up front."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    else:
        connection.execute("COMMIT")


def ensure_migrations_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE IF NOT EXISTS store_migrations ("
        "name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
