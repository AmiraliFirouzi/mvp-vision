"""Atomic JSON archive of pHash entries for duplicate detection.

Single-writer assumption (one Streamlit process); a module-level lock guards
in-process concurrency. Swap for SQLite in production (ADR-008).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from pydantic import ValidationError

from fraudguard.imaging import hamming_distance, validate_phash
from fraudguard.schemas import ArchiveEntry, DuplicateCandidate

ARCHIVE_VERSION = 1

_LOCK = threading.Lock()


class ArchiveError(ValueError):
    """Raised when the archive file is corrupt or has an unexpected structure."""


class PhashArchive:
    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def entries(self) -> list[ArchiveEntry]:
        with _LOCK:
            return self._read()

    def append(self, entry: ArchiveEntry) -> None:
        with _LOCK:
            entries = self._read()
            entries.append(entry)
            self._write(entries)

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

    def _read(self) -> list[ArchiveEntry]:
        if not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArchiveError(f"cannot read archive {self._path}: {exc}") from exc
        if (
            not isinstance(data, dict)
            or data.get("version") != ARCHIVE_VERSION
            or not isinstance(data.get("entries"), list)
        ):
            raise ArchiveError(f"unexpected archive structure in {self._path}")
        try:
            return [ArchiveEntry.model_validate(item) for item in data["entries"]]
        except ValidationError as exc:
            raise ArchiveError(f"invalid archive entry in {self._path}: {exc}") from exc

    def _write(self, entries: list[ArchiveEntry]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": ARCHIVE_VERSION,
            "entries": [entry.model_dump(mode="json") for entry in entries],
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
