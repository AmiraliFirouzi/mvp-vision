"""Tests for archive.py: SQLite pHash archive + legacy JSON migration (ADR-086)."""

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fraudguard.archive import ARCHIVE_VERSION, ArchiveError, PhashArchive
from fraudguard.schemas import ArchiveEntry, DuplicateCandidate

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
ZERO = "0000000000000000"
ONE = "0000000000000001"
FOUR = "000000000000000f"
ALL_ONES = "ffffffffffffffff"


def _entry(doc_id: str = "doc-1", phash_hex: str = ZERO, filename: str = "a.jpg") -> ArchiveEntry:
    return ArchiveEntry(
        doc_id=doc_id,
        phash_hex=phash_hex,
        filename=filename,
        created_at=NOW,
        source="test",
    )


def test_missing_file_is_empty_and_not_created(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "archive.json"
    archive = PhashArchive(path)

    assert archive.db_path == tmp_path / "nested" / "archive.db"
    assert archive.entries() == []
    assert archive.find_similar(ZERO, 8) == []
    assert not path.exists()
    assert not archive.db_path.exists()


def test_archive_entry_claim_id_is_optional_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "archive.json"
    archive = PhashArchive(path)
    entry = ArchiveEntry(
        doc_id="doc-1",
        phash_hex=ZERO,
        filename="a.jpg",
        created_at=NOW,
        source="test",
        claim_id="CLM-1",
    )

    archive.append(entry)

    entries = PhashArchive(path).entries()
    assert entries == [entry]
    assert entries[0].claim_id == "CLM-1"
    assert not path.exists()


def test_legacy_json_migrates_once_into_sqlite_and_is_not_deleted(tmp_path: Path) -> None:
    path = tmp_path / "archive.json"
    legacy_entry = _entry(
        doc_id="old-doc", phash_hex=ONE, filename="old.jpg"
    ).model_copy(update={"source": "ui"})
    payload = {
        "version": ARCHIVE_VERSION,
        "entries": [
            {
                "doc_id": "old-doc",
                "phash_hex": ONE,
                "filename": "old.jpg",
                "created_at": NOW.isoformat(),
                "source": "ui",
            }
        ],
    }
    original_json = json.dumps(payload)
    path.write_text(original_json, encoding="utf-8")
    archive = PhashArchive(path)

    entries = archive.entries()

    assert len(entries) == 1
    assert entries[0].doc_id == "old-doc"
    assert entries[0].claim_id is None
    assert path.exists()
    assert path.read_text(encoding="utf-8") == original_json
    assert archive.db_path.is_file()
    canonical = _entry(doc_id="new-doc", phash_hex=ZERO, filename="new.jpg")
    archive.append(canonical)
    reopened = PhashArchive(path)
    assert reopened.entries() == [legacy_entry, canonical]
    assert reopened.entries() == [legacy_entry, canonical]
    assert path.read_text(encoding="utf-8") == original_json


def test_find_similar_excludes_same_claim_id(tmp_path: Path) -> None:
    archive = PhashArchive(tmp_path / "archive.json")
    archive.append(
        ArchiveEntry(
            doc_id="same-claim",
            phash_hex=ZERO,
            filename="a.jpg",
            created_at=NOW,
            source="test",
            claim_id="CLM-1",
        )
    )
    archive.append(
        ArchiveEntry(
            doc_id="other-claim",
            phash_hex=ZERO,
            filename="b.jpg",
            created_at=NOW,
            source="test",
            claim_id="CLM-2",
        )
    )
    archive.append(_entry(doc_id="no-claim", phash_hex=ZERO, filename="c.jpg"))

    excluded = archive.find_similar(ZERO, 0, exclude_claim_id="CLM-1")
    assert [candidate.doc_id for candidate in excluded] == ["other-claim", "no-claim"]
    all_candidates = archive.find_similar(ZERO, 0)
    assert [candidate.doc_id for candidate in all_candidates] == [
        "same-claim",
        "other-claim",
        "no-claim",
    ]


def test_append_creates_sqlite_store_and_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "archive.json"
    archive = PhashArchive(path)
    entry = _entry()

    archive.append(entry)

    assert not path.exists()
    assert archive.db_path.is_file()
    with sqlite3.connect(archive.db_path) as connection:
        rows = connection.execute(
            "SELECT doc_id, phash_hex FROM archive_entries ORDER BY seq"
        ).fetchall()
    assert rows == [("doc-1", ZERO)]
    assert PhashArchive(path).entries() == [entry]


def test_find_similar_sorts_and_filters(tmp_path: Path) -> None:
    archive = PhashArchive(tmp_path / "archive.json")
    for doc_id, phash, filename in [
        ("doc-a", ZERO, "a.jpg"),
        ("doc-b", ONE, "b.jpg"),
        ("doc-c", FOUR, "c.jpg"),
        ("doc-d", ALL_ONES, "d.jpg"),
    ]:
        archive.append(_entry(doc_id=doc_id, phash_hex=phash, filename=filename))

    candidates = archive.find_similar(ZERO, max_distance=4)

    assert [c.doc_id for c in candidates] == ["doc-a", "doc-b", "doc-c"]
    assert [c.hamming_distance for c in candidates] == [0, 1, 4]
    assert all(isinstance(c, DuplicateCandidate) for c in candidates)
    assert candidates[1].filename == "b.jpg"
    assert candidates[1].created_at == NOW


def test_find_similar_exact_threshold(tmp_path: Path) -> None:
    archive = PhashArchive(tmp_path / "archive.json")
    archive.append(_entry(doc_id="doc-a", phash_hex=ZERO))
    archive.append(_entry(doc_id="doc-b", phash_hex=ONE))

    assert [c.doc_id for c in archive.find_similar(ZERO, max_distance=0)] == ["doc-a"]


def test_find_similar_rejects_invalid_inputs(tmp_path: Path) -> None:
    archive = PhashArchive(tmp_path / "archive.json")

    with pytest.raises(ValueError):
        archive.find_similar("not-a-phash", max_distance=8)
    with pytest.raises(ValueError):
        archive.find_similar(ZERO, max_distance=-1)
    with pytest.raises(ValueError):
        archive.find_similar(ZERO, max_distance=65)


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        json.dumps({"version": 99, "entries": []}),
        json.dumps({"version": 1, "entries": [{"doc_id": "x"}]}),
        json.dumps(["not", "an", "object"]),
    ],
)
def test_corrupt_legacy_archive_raises(tmp_path: Path, content: str) -> None:
    path = tmp_path / "archive.json"
    path.write_text(content, encoding="utf-8")
    archive = PhashArchive(path)

    with pytest.raises(ArchiveError):
        archive.entries()
    with pytest.raises(ArchiveError):
        archive.append(_entry())


def test_corrupt_sqlite_archive_raises(tmp_path: Path) -> None:
    path = tmp_path / "archive.db"
    path.write_bytes(b"not a sqlite database")
    archive = PhashArchive(path)

    with pytest.raises(ArchiveError):
        archive.entries()
    with pytest.raises(ArchiveError):
        archive.append(_entry())


def test_no_temp_files_left_behind(tmp_path: Path) -> None:
    path = tmp_path / "archive.json"
    archive = PhashArchive(path)

    archive.append(_entry())

    assert not path.exists()
    assert [p.name for p in tmp_path.iterdir()] == ["archive.db"]


def test_concurrent_appends_from_separate_instances_preserve_all_entries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "archive.json"
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            PhashArchive(path).append(
                _entry(doc_id=f"doc-{index}", phash_hex=ZERO, filename=f"{index}.jpg")
            )
        except BaseException as exc:  # pragma: no cover - assertion helper
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    doc_ids = {entry.doc_id for entry in PhashArchive(path).entries()}
    assert doc_ids == {f"doc-{i}" for i in range(16)}
