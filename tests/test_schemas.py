"""Contract tests for schemas.py: JSON round-trips, strictness and validators."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from fraudguard.schemas import (
    AnalysisReport,
    AnalysisRequest,
    AnalysisStatus,
    ArchiveEntry,
    AuditCheck,
    CheckStatus,
    DocumentType,
    DuplicateCandidate,
    EvidenceItem,
    EvidenceKind,
    EvidencePackage,
    ExtractedField,
    Finding,
    Hotspot,
    ImageInfo,
    InternalPriority,
    InternalResult,
    InternalVerdict,
    InvoiceExtraction,
    InvoiceItem,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    LayerStatus,
    MetadataState,
    PixelForensicsResult,
    PublicResult,
    PublicStatus,
    ReadStatus,
    ReviewAssessment,
    Severity,
    TimestampAnomaly,
    VerificationStatus,
    VisualAnomaly,
    VLMReviewResult,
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


def _heatmap() -> np.ndarray:
    return np.linspace(0.0, 1.0, 16, dtype=np.float32).reshape(4, 4)


def _hotspot() -> Hotspot:
    return Hotspot(bbox=(10, 20, 30, 40), score=72.5, method="ela")


def test_layer2_report_defaults() -> None:
    report = Layer2Report()
    assert report.status is LayerStatus.OK
    assert report.heatmap_path is None
    assert report.overlay_path is None
    assert report.hotspots == []
    assert report.pixel_risk == 0.0
    assert report.findings == []


def test_layer2_report_round_trip() -> None:
    report = Layer2Report(
        status=LayerStatus.WARNING,
        heatmap_path="artifacts/run-1/heatmap.png",
        overlay_path="artifacts/run-1/overlay.png",
        hotspots=[_hotspot()],
        pixel_risk=64.0,
        findings=[_finding()],
    )
    assert Layer2Report.model_validate_json(report.model_dump_json()) == report


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (Hotspot, {"bbox": (0, 0, 5, 5), "score": 10.0, "method": "ela", "extra": 1}),
        (
            Layer2Report,
            {"pixel_risk": 10.0, "hotspots": [], "unexpected": True},
        ),
        (
            PixelForensicsResult,
            {"method": "ela", "score": 10.0, "heatmap": _heatmap(), "extra": 1},
        ),
    ],
)
def test_layer2_models_reject_extra_fields(model: type, payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


@pytest.mark.parametrize(
    "bbox",
    [(-1, 0, 5, 5), (0, -1, 5, 5), (0, 0, 0, 5), (0, 0, 5, 0), (0, 0, 5)],
)
def test_hotspot_rejects_invalid_bbox(bbox: tuple[int, ...]) -> None:
    with pytest.raises(ValidationError):
        Hotspot.model_validate({"bbox": bbox, "score": 10.0, "method": "ela"})


@pytest.mark.parametrize("score", [-0.1, 100.1])
def test_hotspot_rejects_out_of_range_score(score: float) -> None:
    with pytest.raises(ValidationError):
        Hotspot(bbox=(0, 0, 5, 5), score=score, method="ela")


def test_pixel_forensics_result_serializes_without_heatmap() -> None:
    heatmap = _heatmap()
    result = PixelForensicsResult(method="ela", score=55.0, heatmap=heatmap)

    dumped = result.model_dump_json()
    assert "heatmap" not in dumped
    assert "heatmap" not in repr(result)
    assert result.heatmap is heatmap


def test_pixel_forensics_result_raw_metrics_and_layer2_image_format_validation() -> None:
    heatmap = _heatmap()
    result = PixelForensicsResult(
        method="ela",
        score=55.0,
        heatmap=heatmap,
        raw_metrics={
            "tail_score": 55.0,
            "percentiles": {"p50": 0.1, "p99.5": 0.4},
            "qualities": [75, 90],
        },
    )
    assert result.model_dump()["raw_metrics"]["tail_score"] == 55.0
    assert result.model_dump()["raw_metrics"]["qualities"] == [75, 90]
    for bad_metrics in ({"": 1}, {"tail_score": float("nan")}, {"x": object()}):
        with pytest.raises(ValidationError):
            PixelForensicsResult(
                method="ela", score=10.0, heatmap=heatmap, raw_metrics=bad_metrics
            )

    assert Layer2Report(image_format=" jpeg ").image_format == "JPEG"
    with pytest.raises(ValidationError):
        Layer2Report(image_format="   ")


@pytest.mark.parametrize(
    "heatmap",
    [
        np.zeros((4,), dtype=np.float32),
        np.zeros((4, 4), dtype=np.float64),
        np.zeros((4, 4), dtype=np.uint8),
        np.zeros((0, 0), dtype=np.float32),
        np.full((2, 2), 1.5, dtype=np.float32),
        np.full((2, 2), -0.5, dtype=np.float32),
        np.full((2, 2), np.nan, dtype=np.float32),
        np.full((2, 2), np.inf, dtype=np.float32),
    ],
)
def test_pixel_forensics_result_rejects_invalid_heatmap(heatmap: np.ndarray) -> None:
    with pytest.raises(ValidationError):
        PixelForensicsResult(method="ela", score=10.0, heatmap=heatmap)


def test_pixel_forensics_result_accepts_tolerance_at_bounds() -> None:
    heatmap = np.array([[-1e-7, 1 + 1e-7]], dtype=np.float32)
    result = PixelForensicsResult(method="srm", score=0.0, heatmap=heatmap)
    assert result.score == 0.0


def _extraction() -> InvoiceExtraction:
    return InvoiceExtraction(
        vendor_name="داروخانه نمونه",
        invoice_number="A-123",
        issue_date_raw="1405/09/26",
        items=[
            InvoiceItem(
                description="قرص استامینوفن",
                quantity=Decimal("2"),
                unit_price=Decimal("125000.50"),
                line_total=Decimal("250001.00"),
            )
        ],
        declared_total=Decimal("250001.00"),
        stamps=["مهر داروخانه"],
        handwritten=True,
        field_metadata={
            "payable_total": ExtractedField(
                value_raw="250001.00",
                value_normalized="250001.00",
                bbox_normalized=(0.2, 0.7, 0.5, 0.08),
                read_status=ReadStatus.READABLE,
                lineage_id="vlm-a-extraction",
            )
        },
    )


def test_layer3_report_defaults() -> None:
    report = Layer3Report(model="mock-vlm", mock=True)
    assert report.status is LayerStatus.OK
    assert report.extraction is None
    assert not hasattr(report, "narrative_fa")
    assert report.latency_ms == 0
    assert report.findings == []

    extraction = InvoiceExtraction()
    assert extraction.vendor_name is None
    assert extraction.holder_name is None
    assert extraction.national_id_raw is None
    assert extraction.invoice_number is None
    assert extraction.issue_date_raw is None
    assert extraction.items == []
    assert extraction.declared_total is None
    assert extraction.stamps == []
    assert extraction.handwritten is False
    assert extraction.field_metadata == {}

    item = InvoiceItem(description="خدمت")
    assert item.quantity is None
    assert item.unit_price is None
    assert item.line_total is None


def test_layer3_report_round_trip() -> None:
    report = Layer3Report(
        status=LayerStatus.WARNING,
        extraction=_extraction(),
        model="mock-vlm",
        mock=True,
        latency_ms=42,
        findings=[_finding()],
    )
    restored = Layer3Report.model_validate_json(report.model_dump_json())
    assert restored == report
    assert restored.extraction is not None
    item = restored.extraction.items[0]
    assert item.unit_price == Decimal("125000.50")
    assert restored.extraction.declared_total == Decimal("250001.00")
    metadata = restored.extraction.field_metadata["payable_total"]
    assert metadata.read_status is ReadStatus.READABLE
    assert metadata.bbox_normalized == (0.2, 0.7, 0.5, 0.08)
    assert metadata.lineage_id == "vlm-a-extraction"


def test_layer3_report_accepts_error_without_extraction() -> None:
    report = Layer3Report(status=LayerStatus.ERROR, model="gpt-x", mock=False, latency_ms=10)
    restored = Layer3Report.model_validate_json(report.model_dump_json())
    assert restored.status is LayerStatus.ERROR
    assert restored.extraction is None


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (InvoiceItem, {"description": "x", "extra": 1}),
        (InvoiceExtraction, {"vendor_name": "v", "unexpected": True}),
        (Layer3Report, {"model": "m", "mock": False, "extra": "bad"}),
    ],
)
def test_layer3_models_reject_extra_fields(model: type, payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"description": "x", "quantity": "not-a-number"},
        {"description": "x", "unit_price": "abc"},
        {"description": "x", "line_total": []},
    ],
)
def test_invoice_item_rejects_non_numeric_decimal(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        InvoiceItem.model_validate(kwargs)


def test_invoice_extraction_rejects_non_numeric_total() -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"declared_total": "unknown"})


@pytest.mark.parametrize("latency", [-1, -100])
def test_layer3_report_rejects_negative_latency(latency: int) -> None:
    with pytest.raises(ValidationError):
        Layer3Report(model="mock-vlm", mock=True, latency_ms=latency)


def test_invoice_item_allows_zero_and_negative_values() -> None:
    item = InvoiceItem(
        description="اصلاحیه",
        quantity=Decimal("-1"),
        unit_price=Decimal("0"),
        line_total=Decimal("-1000"),
    )
    assert item.quantity == Decimal("-1")
    assert item.unit_price == Decimal("0")


def test_layer3_report_dump_json_contains_expected_keys() -> None:
    report = Layer3Report(
        extraction=_extraction(),
        model="mock-vlm",
        mock=True,
        latency_ms=5,
    )
    dumped = report.model_dump_json()
    assert '"declared_total":"250001.00"' in dumped
    assert '"field_metadata"' in dumped
    assert '"read_status":"READABLE"' in dumped
    assert '"mock":true' in dumped
    assert '"status":"ok"' in dumped
    assert '"narrative_fa"' not in dumped


def test_extracted_field_round_trip_defaults_and_validation() -> None:
    field = ExtractedField(
        value_raw="250001.00",
        value_normalized="250001.00",
        bbox_normalized=(0.1, 0.2, 0.3, 0.4),
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    restored = ExtractedField.model_validate_json(field.model_dump_json())
    assert restored == field
    assert restored.bbox_normalized == (0.1, 0.2, 0.3, 0.4)

    minimal = ExtractedField(
        read_status=ReadStatus.MISSING,
        lineage_id="vlm-a-extraction",
    )
    assert minimal.value_raw is None
    assert minimal.value_normalized is None
    assert minimal.bbox_normalized is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"read_status": "UNKNOWN"},
        {"lineage_id": "  "},
        {"bbox_normalized": (-0.01, 0.2, 0.3, 0.4)},
        {"bbox_normalized": (0.2, -0.01, 0.3, 0.4)},
        {"bbox_normalized": (0.2, 0.2, 0.0, 0.4)},
        {"bbox_normalized": (0.2, 0.2, 0.3, -0.4)},
        {"bbox_normalized": (0.8, 0.2, 0.3, 0.4)},
        {"bbox_normalized": (0.2, 0.8, 0.3, 0.4)},
        {"bbox_normalized": (float("nan"), 0.2, 0.3, 0.4)},
        {"extra_field": 1},
    ],
)
def test_extracted_field_rejects_invalid_values(overrides: dict[str, object]) -> None:
    payload: dict[str, object] = {
        "value_raw": "x",
        "value_normalized": "x",
        "bbox_normalized": (0.1, 0.2, 0.3, 0.4),
        "read_status": ReadStatus.READABLE,
        "lineage_id": "vlm-a-extraction",
    }
    payload.update(overrides)
    with pytest.raises(ValidationError):
        ExtractedField.model_validate(payload)


def test_invoice_extraction_validates_field_metadata() -> None:
    extraction = InvoiceExtraction.model_validate(
        {
            "field_metadata": {
                "payable_total": {
                    "value_raw": "100",
                    "value_normalized": "100",
                    "bbox_normalized": [0.0, 0.0, 1.0, 1.0],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            }
        }
    )
    assert extraction.field_metadata["payable_total"].read_status is ReadStatus.READABLE
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"field_metadata": {" ": {}}})
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"field_metadata": {"x": {"read_status": "BAD"}}})


def test_extracted_field_clamp_bbox_pixels_rounds_to_image_bounds() -> None:
    field = ExtractedField(
        bbox_normalized=(0.2, 0.5, 0.3, 0.25),
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    assert field.clamp_bbox_pixels(200, 100) == (40, 50, 60, 25)

    edge = ExtractedField(
        bbox_normalized=(0.999, 0.999, 0.001, 0.001),
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    assert edge.clamp_bbox_pixels(100, 100) == (99, 99, 1, 1)

    full = ExtractedField(
        bbox_normalized=(0.0, 0.0, 1.0, 1.0),
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    assert full.clamp_bbox_pixels(360, 260) == (0, 0, 360, 260)

    no_box = ExtractedField(
        read_status=ReadStatus.MISSING, lineage_id="vlm-a-extraction"
    )
    assert no_box.clamp_bbox_pixels(100, 100) is None
    with pytest.raises(ValueError):
        field.clamp_bbox_pixels(0, 100)
    with pytest.raises(ValueError):
        field.clamp_bbox_pixels(100, -1)


def test_extracted_field_padded_bbox_pixels_expands_and_clamps() -> None:
    field = ExtractedField(
        bbox_normalized=(0.25, 0.5, 0.25, 0.25),
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    # exact box on 160x120 is (40, 60, 40, 30); pads: x=16, y=16
    assert field.padded_bbox_pixels(160, 120) == (24, 44, 72, 62)
    assert field.padded_bbox_pixels(
        160, 120, padding_ratio=0.5, min_padding=32
    ) == (8, 28, 104, 92)

    edge = ExtractedField(
        bbox_normalized=(0.0, 0.0, 0.05, 0.05),
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    # exact (0, 0, 5, 5) on 100x100 -> clamped to top-left, no overflow
    assert edge.padded_bbox_pixels(100, 100) == (0, 0, 21, 21)

    no_box = ExtractedField(
        read_status=ReadStatus.MISSING, lineage_id="vlm-a-extraction"
    )
    assert no_box.padded_bbox_pixels(100, 100) is None
    with pytest.raises(ValueError):
        field.padded_bbox_pixels(0, 100)
    with pytest.raises(ValueError):
        field.padded_bbox_pixels(100, 100, padding_ratio=-0.1)
    with pytest.raises(ValueError):
        field.padded_bbox_pixels(100, 100, min_padding=-1)


def test_layer3_report_field_rereads_round_trip_and_rejects_blank_key() -> None:
    reread = ExtractedField(
        value_raw="250001",
        value_normalized="250001.00",
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-crop-reread",
    )
    report = Layer3Report(
        model="mock-vlm", mock=True, field_rereads={"payable_total": reread}
    )
    restored = Layer3Report.model_validate_json(report.model_dump_json())
    assert restored.field_rereads == {"payable_total": reread}
    assert restored.field_rereads["payable_total"].lineage_id == "vlm-a-crop-reread"
    assert restored.field_rereads["payable_total"].bbox_normalized is None
    with pytest.raises(ValidationError):
        Layer3Report(model="m", mock=True, field_rereads={" ": reread})


def _analysis_report(**overrides: object) -> AnalysisReport:
    payload: dict[str, object] = {
        "run_id": "run-1",
        "created_at": datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        "claim_id": "claim-1",
        "layer0": Layer0Report(
            blur_score=12.5, is_blurry=False, phash_hex="0123456789abcdef"
        ),
        "layer1": Layer1Report(metadata_state=MetadataState.INTACT),
        "layer2": Layer2Report(heatmap_path="artifacts/run-1/heatmap.png"),
        "layer3": Layer3Report(
            extraction=_extraction(),
            model="mock-vlm",
            mock=True,
            latency_ms=15,
        ),
        "layer4": Layer4Report(
            math_ok=True,
            subtotal_payable_diff=Decimal("-850000"),
            date_valid=True,
        ),
        "findings": [_finding()],
        "plain_report_fa": "گزارش فارسی ساده.",
        "durations_ms": {"layer0": 3, "layer1": 1, "layer2": 20, "layer3": 15, "layer4": 0},
        "public_result": PublicResult(
            status=PublicStatus.UNDER_REVIEW,
            message_fa="پیام امن.",
            analysis_id="run-1",
        ),
        "internal_result": InternalResult(
            verdict=InternalVerdict.SUSPICIOUS,
            priority=InternalPriority.MEDIUM,
            review_required=True,
            analysis_status=AnalysisStatus.COMPLETE,
            evidence_coverage=1.0,
        ),
    }
    payload.update(overrides)
    return AnalysisReport.model_validate(payload)


def test_layer4_report_defaults() -> None:
    report = Layer4Report()
    assert report.status is LayerStatus.OK
    assert report.math_ok is None
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.date_valid is None
    assert report.findings == []
    assert report.audit_checks == []


def test_check_status_enum_values() -> None:
    assert [status.value for status in CheckStatus] == [
        "passed",
        "found",
        "error",
        "skipped",
        "not_applicable",
    ]
    assert Layer3Report(model="m", mock=True).subcheck_status == {}


def _evidence_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "evidence_id": "ev-ela-001",
        "source": "ela",
        "code": "L2_SUSPICIOUS_REGION",
        "status": CheckStatus.FOUND,
        "severity": Severity.HIGH,
        "summary_fa": "ناهنجاری فشرده‌سازی در ناحیه مبلغ",
        "raw_metrics": {"score": 77.5, "p50": 0.01, "p99_5": 0.42},
        "bbox": (10, 20, 120, 40),
        "image_artifact_path": "artifacts/run-1/heatmap.png",
        "applicable": True,
        "applicability_reason_fa": None,
        "limitations_fa": "ELA به‌تنهایی اثبات تقلب نیست.",
        "evidence_kind": EvidenceKind.CLASSICAL_IMAGE,
        "lineage_id": "pixel:ela",
        "independence_group": "pixel:bbox:(10,20,120,40)",
        "derived_from": [],
        "verification_status": VerificationStatus.NOT_REQUIRED,
    }
    payload.update(overrides)
    return payload


def test_evidence_item_round_trip_and_defaults() -> None:
    item = EvidenceItem.model_validate(_evidence_payload())
    restored = EvidenceItem.model_validate_json(item.model_dump_json(indent=2))
    assert restored == item
    assert restored.raw_metrics["score"] == 77.5
    assert restored.bbox == (10, 20, 120, 40)

    minimal = EvidenceItem(
        evidence_id="ev-1",
        source="metadata",
        code="L1_OK",
        status=CheckStatus.PASSED,
        severity=Severity.INFO,
        summary_fa="بررسی متادیتا انجام شد.",
        evidence_kind=EvidenceKind.FILE_METADATA,
        lineage_id="metadata:file",
        independence_group="metadata:file",
        verification_status=VerificationStatus.NOT_REQUIRED,
    )
    assert minimal.raw_metrics == {}
    assert minimal.bbox is None
    assert minimal.image_artifact_path is None
    assert minimal.applicable is True
    assert minimal.applicability_reason_fa is None
    assert minimal.limitations_fa is None
    assert minimal.derived_from == []
    assert minimal.verification_status is VerificationStatus.NOT_REQUIRED


@pytest.mark.parametrize(
    "overrides",
    [
        {"evidence_id": ""},
        {"source": "  "},
        {"code": ""},
        {"status": "unknown"},
        {"severity": "critical_unknown"},
        {"bbox": (-1, 0, 10, 10)},
        {"bbox": (0, 0, 0, 10)},
        {"bbox": (0, 0, 10, -2)},
        {"evidence_kind": "UNKNOWN"},
        {"lineage_id": "  "},
        {"independence_group": ""},
        {"derived_from": ["ev-1", " "]},
        {"verification_status": "MAYBE"},
    ],
)
def test_evidence_item_rejects_invalid_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EvidenceItem.model_validate(_evidence_payload(**overrides))


def test_evidence_item_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        EvidenceItem.model_validate(_evidence_payload(extra_field="x"))


def test_evidence_item_applicability_consistency() -> None:
    with pytest.raises(ValidationError, match="applicability_reason_fa"):
        EvidenceItem.model_validate(_evidence_payload(applicable=False))
    with pytest.raises(ValidationError, match="NOT_APPLICABLE"):
        EvidenceItem.model_validate(
            _evidence_payload(
                status=CheckStatus.NOT_APPLICABLE,
                applicable=True,
                applicability_reason_fa="تصویر دیجیتال خالص است",
            )
        )
    with pytest.raises(ValidationError, match="applicability_reason_fa"):
        EvidenceItem.model_validate(
            _evidence_payload(status=CheckStatus.NOT_APPLICABLE, applicable=False)
        )
    not_applicable = EvidenceItem.model_validate(
        _evidence_payload(
            status=CheckStatus.NOT_APPLICABLE,
            applicable=False,
            applicability_reason_fa="تصویر دیجیتال خالص است",
        )
    )
    assert not_applicable.applicable is False
    assert not_applicable.status is CheckStatus.NOT_APPLICABLE

    error_item = EvidenceItem.model_validate(
        _evidence_payload(status=CheckStatus.ERROR, severity=Severity.INFO)
    )
    assert error_item.status is CheckStatus.ERROR
    assert error_item.applicable is True


def test_audit_check_round_trip_defaults_and_validation() -> None:
    check = AuditCheck(
        check_name="subtotal_payable",
        actual_value=Decimal("0"),
        expected_value=Decimal("850000"),
        difference=Decimal("-850000"),
        tolerance=Decimal("4250"),
        source_fields=["extraction.payable_total", "extraction.subtotal"],
        status=CheckStatus.FOUND,
        formula="payable_total = subtotal - insurance_share",
    )
    restored = AuditCheck.model_validate_json(check.model_dump_json(indent=2))
    assert restored == check
    assert restored.actual_value == Decimal("0")
    assert restored.difference == Decimal("-850000")
    assert restored.tolerance == Decimal("4250")

    minimal = AuditCheck(check_name="date_valid", status=CheckStatus.NOT_APPLICABLE)
    assert minimal.actual_value is None
    assert minimal.expected_value is None
    assert minimal.difference is None
    assert minimal.tolerance is None
    assert minimal.source_fields == []
    assert minimal.formula is None

    with pytest.raises(ValidationError, match="difference"):
        AuditCheck(
            check_name="bad",
            actual_value=Decimal("10"),
            expected_value=Decimal("5"),
            difference=Decimal("1"),
            status=CheckStatus.FOUND,
        )
    with pytest.raises(ValidationError):
        AuditCheck(check_name="   ", status=CheckStatus.PASSED)
    with pytest.raises(ValidationError):
        AuditCheck(check_name="neg", tolerance=Decimal("-1"), status=CheckStatus.PASSED)
    with pytest.raises(ValidationError):
        AuditCheck(
            check_name="extra",
            status=CheckStatus.PASSED,
            unknown_field="x",
        )


def test_evidence_package_round_trip_defaults_and_validation() -> None:
    package = EvidencePackage.model_validate(
        {
            "analysis_id": "run-1",
            "image_quality": {"blur_score": 250.0, "is_blurry": False},
            "classical_evidence": [_evidence_payload()],
            "extraction": {
                "items": [
                    {
                        "description": "قلم",
                        "quantity": "1",
                        "unit_price": "10",
                        "line_total": "10",
                    }
                ],
                "declared_total": "10",
            },
            "audit_checks": [
                {
                    "check_name": "items_total",
                    "actual_value": "10",
                    "expected_value": "10",
                    "difference": "0",
                    "tolerance": "1",
                    "source_fields": ["extraction.items"],
                    "status": "passed",
                }
            ],
            "missing_checks": ["typography"],
            "analysis_coverage": 0.875,
            "archive_matches": [{"doc_id": "old", "hamming_distance": 3}],
        }
    )
    restored = EvidencePackage.model_validate_json(package.model_dump_json(indent=2))
    assert restored == package
    assert restored.analysis_id == "run-1"
    assert restored.analysis_coverage == 0.875
    assert restored.audit_checks[0].difference == Decimal("0")
    assert restored.extraction is not None
    assert restored.extraction.declared_total == Decimal("10")

    minimal = EvidencePackage(analysis_id="run-min")
    assert minimal.image_quality == {}
    assert minimal.classical_evidence == []
    assert minimal.extraction is None
    assert minimal.audit_checks == []
    assert minimal.missing_checks == []
    assert minimal.analysis_coverage == 0.0
    assert minimal.archive_matches == []

    with pytest.raises(ValidationError):
        EvidencePackage(analysis_id="   ")
    with pytest.raises(ValidationError):
        EvidencePackage(analysis_id="x", analysis_coverage=1.5)
    with pytest.raises(ValidationError):
        EvidencePackage(analysis_id="x", analysis_coverage=-0.1)
    with pytest.raises(ValidationError):
        EvidencePackage(analysis_id="x", unknown_field="y")


def test_pixel_result_applicability_and_layer2_detector_evidence_validation() -> None:
    heat = np.zeros((4, 4), dtype=np.float32)
    default = PixelForensicsResult(method="ela", score=10.0, heatmap=heat)
    assert default.applicable is True
    assert default.applicability_reason_fa is None
    assert default.limitations_fa is None

    with pytest.raises(ValidationError, match="applicability_reason_fa"):
        PixelForensicsResult(
            method="erasure", score=0.0, heatmap=heat, applicable=False
        )
    not_applicable = PixelForensicsResult(
        method="erasure",
        score=0.0,
        heatmap=heat,
        applicable=False,
        applicability_reason_fa="تصویر تخت دیجیتال است",
        limitations_fa="محدودیت روش",
    )
    assert not_applicable.applicable is False
    assert not_applicable.applicability_reason_fa == "تصویر تخت دیجیتال است"
    assert not_applicable.limitations_fa == "محدودیت روش"

    assert Layer2Report().detector_evidence == []
    evidence = EvidenceItem.model_validate(
        _evidence_payload(
            status=CheckStatus.NOT_APPLICABLE,
            applicable=False,
            applicability_reason_fa="تصویر تخت دیجیتال است",
        )
    )
    report = Layer2Report(detector_evidence=[evidence])
    assert Layer2Report.model_validate_json(report.model_dump_json()) == report


def test_layer2_report_detector_scores_defaults_and_validation() -> None:
    report = Layer2Report()
    assert report.detector_scores == {}

    parsed = Layer2Report(pixel_risk=10.0, detector_scores={"ela": 12.5, "erasure": 0.0})
    assert parsed.detector_scores == {"ela": 12.5, "erasure": 0.0}
    assert (
        Layer2Report.model_validate_json(parsed.model_dump_json()).detector_scores
        == parsed.detector_scores
    )

    for bad_scores in (
        {"ela": -1.0},
        {"ela": 100.1},
        {"ela": float("nan")},
        {"   ": 10.0},
    ):
        with pytest.raises(ValidationError):
            Layer2Report(detector_scores=bad_scores)


def test_dual_output_enum_values() -> None:
    assert [status.value for status in PublicStatus] == [
        "RESUBMIT_REQUIRED",
        "UNDER_REVIEW",
        "NO_SIGNIFICANT_SIGNAL",
        "TEMPORARILY_UNAVAILABLE",
    ]
    assert [verdict.value for verdict in InternalVerdict] == [
        "NO_SIGNIFICANT_SIGNAL",
        "SUSPICIOUS",
        "HIGH_SUSPICION",
        "INCONCLUSIVE",
        "ANALYSIS_FAILED",
    ]
    assert [priority.value for priority in InternalPriority] == [
        "LOW",
        "MEDIUM",
        "HIGH",
        "CRITICAL",
    ]
    assert [status.value for status in AnalysisStatus] == [
        "COMPLETE",
        "PARTIAL",
        "INSUFFICIENT",
        "FAILED",
    ]
    assert [assessment.value for assessment in ReviewAssessment] == [
        "NO_SIGNIFICANT_SIGNAL",
        "SUSPICIOUS",
        "HIGH_SUSPICION",
        "INCONCLUSIVE",
    ]


def test_public_and_internal_results_round_trip_and_validation() -> None:
    public = PublicResult(
        status=PublicStatus.UNDER_REVIEW,
        message_fa="سند شما برای بررسی بیشتر ثبت شد.",
        analysis_id="run-1",
    )
    assert PublicResult.model_validate_json(public.model_dump_json()) == public

    review = VLMReviewResult(
        assessment=ReviewAssessment.SUSPICIOUS,
        summary_fa="شواهد ناسازگاری مبلغ وجود دارد.",
        key_evidence_ids=["ev-pixel-ela", "ev-l4-1"],
        conflicts=[{"code": "L4_TOTAL_MISMATCH", "detail": "diff -850000"}],
        missing_evidence=["typography"],
        recommended_public_action=PublicStatus.UNDER_REVIEW,
        recommended_internal_priority=InternalPriority.HIGH,
    )
    internal = InternalResult(
        verdict=InternalVerdict.SUSPICIOUS,
        priority=InternalPriority.HIGH,
        review_required=True,
        analysis_status=AnalysisStatus.PARTIAL,
        evidence_coverage=0.75,
        conflicts=[{"code": "L4_TOTAL_MISMATCH"}],
        vlm_review=review,
    )
    restored = InternalResult.model_validate_json(internal.model_dump_json(indent=2))
    assert restored == internal
    assert restored.vlm_review == review
    assert restored.evidence_coverage == 0.75

    minimal_review = VLMReviewResult(
        assessment=ReviewAssessment.INCONCLUSIVE,
        summary_fa="اطلاعات کافی نیست.",
        recommended_public_action=PublicStatus.RESUBMIT_REQUIRED,
        recommended_internal_priority=InternalPriority.LOW,
    )
    assert minimal_review.key_evidence_ids == []
    assert minimal_review.conflicts == []
    assert minimal_review.missing_evidence == []

    minimal_internal = InternalResult(
        verdict=InternalVerdict.NO_SIGNIFICANT_SIGNAL,
        priority=InternalPriority.LOW,
        review_required=False,
        analysis_status=AnalysisStatus.COMPLETE,
        evidence_coverage=1.0,
    )
    assert minimal_internal.conflicts == []
    assert minimal_internal.vlm_review is None

    with pytest.raises(ValidationError):
        PublicResult(
            status=PublicStatus.UNDER_REVIEW, message_fa="   ", analysis_id="run-1"
        )
    with pytest.raises(ValidationError):
        PublicResult(
            status=PublicStatus.UNDER_REVIEW, message_fa="متن", analysis_id="   "
        )
    with pytest.raises(ValidationError):
        PublicResult.model_validate(
            {"status": "UNDER_REVIEW", "message_fa": "متن", "analysis_id": "a", "x": 1}
        )
    with pytest.raises(ValidationError):
        PublicResult(status="UNKNOWN", message_fa="متن", analysis_id="run-1")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        InternalResult(
            verdict=InternalVerdict.SUSPICIOUS,
            priority=InternalPriority.HIGH,
            review_required=True,
            analysis_status=AnalysisStatus.COMPLETE,
            evidence_coverage=1.5,
        )
    with pytest.raises(ValidationError):
        InternalResult(
            verdict="BOGUS",  # type: ignore[arg-type]
            priority=InternalPriority.HIGH,
            review_required=True,
            analysis_status=AnalysisStatus.COMPLETE,
            evidence_coverage=0.5,
        )
    with pytest.raises(ValidationError):
        VLMReviewResult(
            assessment="ANALYSIS_FAILED",  # type: ignore[arg-type]
            summary_fa="x",
            recommended_public_action=PublicStatus.UNDER_REVIEW,
            recommended_internal_priority=InternalPriority.LOW,
        )


def test_evidence_lineage_enum_values() -> None:
    assert [kind.value for kind in EvidenceKind] == [
        "CLASSICAL_IMAGE",
        "FILE_METADATA",
        "VLM_EXTRACTION",
        "VLM_VISUAL",
        "DETERMINISTIC_AUDIT",
        "ARCHIVE_MATCH",
        "VLM_REVIEW",
    ]
    assert [status.value for status in VerificationStatus] == [
        "UNVERIFIED",
        "CONFIRMED",
        "CONTRADICTED",
        "NOT_REQUIRED",
    ]


def test_document_type_enum_values() -> None:
    assert [doc_type.value for doc_type in DocumentType] == [
        "medical_prescription",
        "hospital_bill",
        "medical_certificate",
        "auto_repair",
        "police_report",
        "general_invoice",
        "unknown",
    ]


def test_raw_identity_fields_round_trip_and_strictness() -> None:
    extraction = InvoiceExtraction(
        holder_name="سارا محمدی",
        national_id_raw="۰۴۹۹۳۷۰۸۹۹",
        invoice_number="RX-1405-001",
        issue_date_raw="1405/09/26",
    )
    restored = InvoiceExtraction.model_validate_json(extraction.model_dump_json())
    assert restored == extraction
    assert restored.holder_name == "سارا محمدی"
    assert restored.national_id_raw == "۰۴۹۹۳۷۰۸۹۹"

    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"national_id_raw": 123456789})
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"holder_name": ["bad"]})


def test_extended_invoice_models_defaults_and_round_trip() -> None:
    default_extraction = InvoiceExtraction()
    assert default_extraction.document_type is DocumentType.GENERAL_INVOICE
    assert default_extraction.subtotal is None
    assert default_extraction.discount is None
    assert default_extraction.tax_and_fees is None
    assert default_extraction.insurance_share is None
    assert default_extraction.patient_copay is None
    assert default_extraction.non_covered_total is None
    assert default_extraction.payable_total is None
    default_item = InvoiceItem(description="x")
    assert default_item.insurance_share is None
    assert default_item.patient_share is None

    extraction = InvoiceExtraction(
        document_type=DocumentType.MEDICAL_PRESCRIPTION,
        items=[
            InvoiceItem(
                description="قرص",
                quantity=Decimal("2"),
                unit_price=Decimal("100000"),
                line_total=Decimal("200000"),
                insurance_share=Decimal("140000"),
                patient_share=Decimal("60000"),
            )
        ],
        subtotal=Decimal("200000"),
        discount=Decimal("0"),
        tax_and_fees=Decimal("10000"),
        insurance_share=Decimal("100000"),
        patient_copay=Decimal("30000"),
        non_covered_total=Decimal("70000"),
        payable_total=Decimal("110000"),
        declared_total=Decimal("200000"),
    )
    restored = InvoiceExtraction.model_validate_json(extraction.model_dump_json())
    assert restored == extraction
    assert restored.document_type is DocumentType.MEDICAL_PRESCRIPTION
    assert restored.items[0].patient_share == Decimal("60000")
    assert restored.patient_copay == Decimal("30000")
    assert restored.non_covered_total == Decimal("70000")


@pytest.mark.parametrize(
    "payload",
    [
        {"document_type": "not-a-doc-type"},
        {"payable_total": "unknown"},
        {"patient_copay": "unknown"},
        {"non_covered_total": "bad"},
        {"items": [{"description": "x", "insurance_share": "bad"}]},
        {"items": [{"description": "x", "patient_share": "bad"}]},
    ],
)
def test_extended_invoice_models_reject_invalid_values(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)


def test_visual_anomaly_round_trip_and_defaults() -> None:
    anomaly = VisualAnomaly(
        code="WHITE_OUT_ERASE",
        severity="high",
        title_fa="لکه سفید پاک‌کن",
        detail_fa="لکه سفید روی رقم دوم دیده می‌شود.",
    )
    assert anomaly.location_hint is None
    restored = VisualAnomaly.model_validate_json(anomaly.model_dump_json())
    assert restored == anomaly

    with_hint = VisualAnomaly(
        code="DIGIT_TAMPERING",
        severity="medium",
        title_fa="اختلاف فونت",
        detail_fa="ضخامت رقم آخر متفاوت است.",
        location_hint="ردیف اول، ستون قیمت کل",
    )
    assert with_hint.location_hint == "ردیف اول، ستون قیمت کل"


@pytest.mark.parametrize(
    "code", ["NAME_FONT_MISMATCH", "NUMERAL_SCRIPT_INCONSISTENCY"]
)
def test_visual_anomaly_accepts_name_font_and_numeral_script_codes(code: str) -> None:
    anomaly = VisualAnomaly(
        code=code,
        severity="high",
        title_fa="عنوان",
        detail_fa="جزئیات",
        location_hint="نام بیمه‌شده",
    )
    assert anomaly.code == code
    assert VisualAnomaly.model_validate_json(anomaly.model_dump_json()) == anomaly


@pytest.mark.parametrize(
    "payload",
    [
        {
            "code": "NOT_A_CODE",
            "severity": "high",
            "title_fa": "x",
            "detail_fa": "y",
        },
        {
            "code": "WHITE_OUT_ERASE",
            "severity": "critical",
            "title_fa": "x",
            "detail_fa": "y",
        },
        {
            "code": "WHITE_OUT_ERASE",
            "severity": "high",
            "title_fa": "x",
            "detail_fa": "y",
            "extra": 1,
        },
    ],
)
def test_visual_anomaly_rejects_invalid_payload(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        VisualAnomaly.model_validate(payload)


def test_analysis_report_round_trip() -> None:
    report = _analysis_report()
    restored = AnalysisReport.model_validate_json(report.model_dump_json(indent=2))
    assert restored == report
    assert restored.layer4.subtotal_payable_diff == Decimal("-850000")
    assert restored.layer4.items_subtotal_diff is None
    assert restored.layer4.claim_document_diff is None
    assert restored.created_at == datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    assert restored.durations_ms["layer3"] == 15


def test_analysis_report_created_at_defaults_to_utc_aware() -> None:
    report = _analysis_report()
    report = AnalysisReport.model_validate(
        {**report.model_dump(exclude={"created_at"}), "layer3": report.layer3}
    )
    assert report.created_at.tzinfo is UTC


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (Layer4Report, {"risk_score": 10.0}),
        (Layer4Report, {"weight_used": {}, "extra": 1}),
        (AnalysisReport, {"run_id": "r", "unexpected": True}),
    ],
)
def test_layer4_models_reject_extra_fields(model: type, payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_analysis_report_rejects_legacy_decision_fields() -> None:
    with pytest.raises(ValidationError):
        _analysis_report(decision="approve")
    with pytest.raises(ValidationError):
        _analysis_report(risk_score=10.0)
    with pytest.raises(ValidationError):
        _analysis_report(risk_level="low")
    with pytest.raises(ValidationError):
        _analysis_report(public_result=None)
    with pytest.raises(ValidationError):
        _analysis_report(internal_result=None)


def test_analysis_report_rejects_negative_duration() -> None:
    with pytest.raises(ValidationError):
        _analysis_report(durations_ms={"layer0": -1})


def test_analysis_report_rejects_empty_run_id() -> None:
    with pytest.raises(ValidationError):
        _analysis_report(run_id="")
