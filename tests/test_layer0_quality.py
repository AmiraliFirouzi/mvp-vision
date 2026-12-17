"""Tests for layer 0: blur detection, pHash duplicate lookup and archiving."""

from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from fraudguard.archive import PhashArchive
from fraudguard.config import Settings
from fraudguard.imaging import compute_phash
from fraudguard.layers.layer0_quality import analyze
from fraudguard.schemas import ArchiveEntry, LayerStatus, Severity

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


def _sharp_rgb(width: int = 64, height: int = 48) -> np.ndarray:
    rng = np.random.default_rng(7)
    return rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)


def _blurry_rgb(width: int = 64, height: int = 48) -> np.ndarray:
    return np.full((height, width, 3), 128, dtype=np.uint8)


def _archive(tmp_path: Path) -> PhashArchive:
    return PhashArchive(tmp_path / "archive.json")


def test_sharp_image_passes_clean(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    archive = _archive(tmp_path)

    report = analyze(rgb, archive, Settings(), doc_id="doc-1", filename="sharp.jpg")

    assert report.is_blurry is False
    assert report.blur_score >= 100.0
    assert report.phash_hex == compute_phash(rgb)
    assert report.duplicate_candidates == []
    assert report.findings == []
    assert report.status is LayerStatus.OK
    assert report.model_dump_json()  # serializable contract


def test_blurry_image_flags_finding(tmp_path: Path) -> None:
    report = analyze(
        _blurry_rgb(), _archive(tmp_path), Settings(), doc_id="doc-1", filename="blur.jpg"
    )

    assert report.is_blurry is True
    assert report.blur_score == 0.0
    assert report.status is LayerStatus.WARNING
    assert [f.code for f in report.findings] == ["L0_BLURRY"]
    assert report.findings[0].severity is Severity.MEDIUM
    assert report.findings[0].layer == 0


def test_custom_blur_threshold_changes_decision(tmp_path: Path) -> None:
    strict = Settings(blur_threshold=1e9)
    lenient = Settings(blur_threshold=0.0)

    sharp_under_strict = analyze(
        _sharp_rgb(), _archive(tmp_path), strict, doc_id="doc-1", filename="a.jpg"
    )
    flat_under_lenient = analyze(
        _blurry_rgb(), _archive(tmp_path), lenient, doc_id="doc-2", filename="b.jpg"
    )

    assert sharp_under_strict.is_blurry is True
    assert flat_under_lenient.is_blurry is False


def test_entry_is_recorded_with_metadata(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    archive = _archive(tmp_path)

    analyze(
        rgb,
        archive,
        Settings(),
        doc_id="doc-1",
        filename="invoice.jpg",
        source="cli",
        claim_id="CLM-1",
    )

    entries = archive.entries()
    assert len(entries) == 1
    entry = entries[0]
    assert entry.doc_id == "doc-1"
    assert entry.filename == "invoice.jpg"
    assert entry.phash_hex == compute_phash(rgb)
    assert entry.source == "cli"
    assert entry.claim_id == "CLM-1"
    assert entry.created_at.tzinfo is not None


def test_same_claim_reanalysis_is_not_a_duplicate(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    archive = _archive(tmp_path)

    first = analyze(
        rgb, archive, Settings(), doc_id="doc-1", filename="a.jpg", claim_id="CLM-1"
    )
    second = analyze(
        rgb, archive, Settings(), doc_id="doc-2", filename="b.jpg", claim_id="CLM-1"
    )
    third = analyze(
        rgb, archive, Settings(), doc_id="doc-3", filename="c.jpg", claim_id="CLM-2"
    )

    assert first.duplicate_candidates == []
    assert second.duplicate_candidates == []
    assert [(c.doc_id, c.hamming_distance) for c in third.duplicate_candidates] == [
        ("doc-1", 0),
        ("doc-2", 0),
    ]


def test_record_false_does_not_append_archive(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    archive = _archive(tmp_path)

    report = analyze(
        rgb,
        archive,
        Settings(),
        doc_id="doc-1",
        filename="a.jpg",
        claim_id="CLM-1",
        record=False,
    )

    assert report.duplicate_candidates == []
    assert archive.entries() == []


def test_existing_similar_entry_is_reported(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    phash = compute_phash(rgb)
    archive = _archive(tmp_path)
    archive.append(
        ArchiveEntry(
            doc_id="old-doc",
            phash_hex=phash,
            filename="old.jpg",
            created_at=NOW,
            source="test",
        )
    )

    report = analyze(rgb, archive, Settings(), doc_id="doc-new", filename="new.jpg")

    assert [(c.doc_id, c.hamming_distance) for c in report.duplicate_candidates] == [
        ("old-doc", 0)
    ]
    assert report.status is LayerStatus.WARNING
    duplicate_findings = [f for f in report.findings if f.code == "L0_DUPLICATE_CANDIDATE"]
    assert len(duplicate_findings) == 1
    finding = duplicate_findings[0]
    assert finding.severity is Severity.HIGH
    assert finding.layer == 0
    assert finding.evidence["doc_id"] == "old-doc"
    assert finding.evidence["hamming_distance"] == 0
    assert [e.doc_id for e in archive.entries()] == ["old-doc", "doc-new"]


def test_reanalyzing_same_image_matches_previous_record(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    archive = _archive(tmp_path)

    first = analyze(rgb, archive, Settings(), doc_id="doc-1", filename="a.jpg")
    second = analyze(rgb, archive, Settings(), doc_id="doc-2", filename="b.jpg")

    assert first.duplicate_candidates == []
    assert [(c.doc_id, c.hamming_distance) for c in second.duplicate_candidates] == [("doc-1", 0)]
    assert len(archive.entries()) == 2


def test_duplicate_threshold_is_respected(tmp_path: Path) -> None:
    rgb = _sharp_rgb()
    phash = compute_phash(rgb)
    one_bit_apart = f"{int(phash, 16) ^ 1:016x}"
    near = ArchiveEntry(
        doc_id="near-doc",
        phash_hex=one_bit_apart,
        filename="near.jpg",
        created_at=NOW,
        source="test",
    )
    strict_archive = PhashArchive(tmp_path / "strict.json")
    strict_archive.append(near)
    default_archive = PhashArchive(tmp_path / "default.json")
    default_archive.append(near)

    exact_only = analyze(
        rgb,
        strict_archive,
        Settings(phash_duplicate_distance=0),
        doc_id="doc-strict",
        filename="strict.jpg",
    )
    default = analyze(
        rgb, default_archive, Settings(), doc_id="doc-default", filename="default.jpg"
    )

    assert exact_only.duplicate_candidates == []
    assert [(c.doc_id, c.hamming_distance) for c in default.duplicate_candidates] == [
        ("near-doc", 1)
    ]
