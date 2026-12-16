"""Contract tests for schemas.py: JSON round-trips, strictness and validators."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from fraudguard.schemas import (
    AnalysisRequest,
    ArchiveEntry,
    DuplicateCandidate,
    Finding,
    ImageInfo,
    Layer0Report,
    Layer1Report,
    LayerStatus,
    MetadataState,
    Severity,
    TimestampAnomaly,
)

PHASH = "0123456789abcdef"
NOW = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)


def _finding() -> Finding:
    return Finding(
        code="META_EDITOR_MARKER",
        severity=Severity.HIGH,
        title_fa="نشانه نرم‌افزار ویرایش",
        detail_fa="امضای Photoshop در فایل پیدا شد.",
        evidence={"marker": "Photoshop"},
        layer=1,
    )


def test_enum_values_are_stable() -> None:
    assert [s.value for s in LayerStatus] == ["ok", "warning", "error", "skipped"]
    assert [s.value for s in Severity] == ["info", "low", "medium", "high", "critical"]
    assert [s.value for s in MetadataState] == [
        "intact",
        "edited",
        "stripped_messenger",
        "stripped_unknown",
    ]


def test_finding_round_trip() -> None:
    finding = _finding()
    assert Finding.model_validate_json(finding.model_dump_json()) == finding


def test_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Finding.model_validate(
            {
                "code": "X",
                "severity": "low",
                "title_fa": "t",
                "detail_fa": "d",
                "layer": 0,
                "unexpected": 1,
            }
        )


def test_analysis_request_accepts_path_or_bytes() -> None:
    by_path = AnalysisRequest(
        file_path=Path("invoice.jpg"), declared_total=Decimal("125000.50")
    )
    by_bytes = AnalysisRequest(file_bytes=b"jpeg-bytes")

    assert AnalysisRequest.model_validate_json(by_path.model_dump_json()) == by_path
    assert AnalysisRequest.model_validate_json(by_bytes.model_dump_json()) == by_bytes


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"file_path": Path("a.jpg"), "file_bytes": b"x"}],
)
def test_analysis_request_requires_exactly_one_source(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AnalysisRequest.model_validate(kwargs)


def test_analysis_request_preserves_decimal_exactly() -> None:
    request = AnalysisRequest(file_bytes=b"x", declared_total=Decimal("0.1"))
    restored = AnalysisRequest.model_validate_json(request.model_dump_json())
    assert restored.declared_total == Decimal("0.1")


def test_image_info_rejects_non_positive_dimensions() -> None:
    with pytest.raises(ValidationError):
        ImageInfo(width=0, height=10, mode="RGB", format="JPEG", sha256="abc", pixel_count=10)


def test_archive_entry_validates_phash_format() -> None:
    entry = ArchiveEntry(
        doc_id="doc-1", phash_hex=PHASH, filename="a.jpg", created_at=NOW, source="ui"
    )
    assert ArchiveEntry.model_validate_json(entry.model_dump_json()) == entry

    with pytest.raises(ValidationError):
        ArchiveEntry(
            doc_id="doc-2", phash_hex="not-a-phash", filename="b.jpg", created_at=NOW, source="ui"
        )


@pytest.mark.parametrize("distance", [0, 8, 64])
def test_duplicate_candidate_accepts_distance_bounds(distance: int) -> None:
    candidate = DuplicateCandidate(
        doc_id="doc-0", filename="old.jpg", hamming_distance=distance, created_at=NOW
    )
    assert DuplicateCandidate.model_validate_json(candidate.model_dump_json()) == candidate


@pytest.mark.parametrize("distance", [-1, 65])
def test_duplicate_candidate_rejects_out_of_range_distance(distance: int) -> None:
    with pytest.raises(ValidationError):
        DuplicateCandidate(
            doc_id="doc-0", filename="old.jpg", hamming_distance=distance, created_at=NOW
        )


def test_layer0_report_defaults() -> None:
    report = Layer0Report(blur_score=500.0, is_blurry=False, phash_hex=PHASH)
    assert report.status is LayerStatus.OK
    assert report.duplicate_candidates == []
    assert report.findings == []


def test_layer0_report_round_trip() -> None:
    report = Layer0Report(
        status=LayerStatus.WARNING,
        blur_score=12.5,
        is_blurry=True,
        phash_hex=PHASH,
        duplicate_candidates=[
            DuplicateCandidate(
                doc_id="doc-0", filename="old.jpg", hamming_distance=2, created_at=NOW
            )
        ],
        findings=[_finding()],
    )
    assert Layer0Report.model_validate_json(report.model_dump_json()) == report


def test_layer1_report_round_trip() -> None:
    report = Layer1Report(
        metadata_state=MetadataState.EDITED,
        exif={"Software": "Adobe Photoshop 25.0"},
        xmp={"xmp:CreatorTool": "Adobe Photoshop"},
        editor_markers=["Photoshop", "8BIM"],
        timestamp_anomalies=[
            TimestampAnomaly(
                field="DateTime",
                value="2026:12:17 10:00:00",
                reason_fa="زمان ویرایش با زمان عکاسی فاصله زیادی دارد.",
            )
        ],
        findings=[_finding()],
    )
    assert Layer1Report.model_validate_json(report.model_dump_json()) == report


def test_layer1_report_requires_metadata_state() -> None:
    with pytest.raises(ValidationError):
        Layer1Report.model_validate({})
