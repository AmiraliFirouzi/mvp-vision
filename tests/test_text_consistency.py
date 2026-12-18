"""Tests for auxiliary post-extraction field consistency evidence (A3, ADR-090)."""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from fraudguard.config import Settings
from fraudguard.layers import typography
from fraudguard.pipeline import run_analysis
from fraudguard.pixel.text_consistency import (
    CODE,
    LIMITATIONS_FA,
    SOURCE,
    analyze_extracted_fields,
)
from fraudguard.policy import _is_strong_item
from fraudguard.schemas import (
    AnalysisRequest,
    CheckStatus,
    EvidenceKind,
    InvoiceExtraction,
    LayerStatus,
    Severity,
    VerificationStatus,
)
from fraudguard.vlm.base import VLMClient

_TEXTS = [
    "Hospital Invoice",
    "Patient Name: Sara Mohammadi",
    "National ID: 1234567890",
    "Doctor: Ali Rezaei",
    "Service: Visit",
    "Date: 1405/09/26",
    "Total: 250000",
    "Insurance: 200000",
]


def _font(size: int = 28) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _doc_rgb(*, tampered: bool = False) -> np.ndarray:
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    for index, text in enumerate(_TEXTS):
        if tampered and index == 1:
            rng = np.random.default_rng(1)
            patch = np.full((56, 700, 3), 255, dtype=np.float64)
            patch = np.clip(patch + rng.normal(0, 9, size=patch.shape), 0, 255)
            image.paste(Image.fromarray(patch.astype(np.uint8)), (35, y - 8))
            draw = ImageDraw.Draw(image)
            draw.text((45, y), text, font=_font(42), fill=(10, 40, 150))
        else:
            draw.text((45, y), text, font=_font(28), fill=(20, 20, 20))
        y += 68
    return np.asarray(image, dtype=np.uint8)


def _png_bytes(rgb: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="PNG")
    return buffer.getvalue()


def _holder_extraction(
    rgb: np.ndarray,
    *,
    line_index: int = 1,
    read_status: str = "READABLE",
) -> InvoiceExtraction:
    boxes = typography.segment_text_lines(rgb)
    x0, y0, x1, y1 = boxes[line_index]
    height, width = rgb.shape[:2]
    left = max(0, x0 - 4) / width
    top = max(0, y0 - 4) / height
    right = min(width, x1 + 5) / width
    bottom = min(height, y1 + 5) / height
    return InvoiceExtraction.model_validate(
        {
            "holder_name": "Sara Mohammadi",
            "field_metadata": {
                "holder_name": {
                    "value_raw": "Sara Mohammadi",
                    "value_normalized": "Sara Mohammadi",
                    "bbox_normalized": [left, top, right - left, bottom - top],
                    "read_status": read_status,
                    "lineage_id": "vlm-a-extraction",
                }
            },
        }
    )


def test_clean_document_returns_passed_auxiliary_evidence_without_finding() -> None:
    rgb = _doc_rgb()
    extraction = _holder_extraction(rgb)
    height, width = rgb.shape[:2]

    findings, evidence = analyze_extracted_fields(
        rgb, extraction, image_size=(width, height)
    )

    assert findings == []
    assert len(evidence) == 1
    item = evidence[0]
    assert item.source == SOURCE
    assert item.code == CODE
    assert item.status is CheckStatus.PASSED
    assert item.severity is Severity.INFO
    assert item.evidence_kind is EvidenceKind.CLASSICAL_IMAGE
    assert item.verification_status is VerificationStatus.NOT_REQUIRED
    assert item.lineage_id == "pixel:text_fields"
    assert item.bbox is not None and min(item.bbox) > 0
    assert item.limitations_fa == LIMITATIONS_FA
    assert "کالیبره" in LIMITATIONS_FA
    assert _is_strong_item(item) is False
    assert item.raw_metrics["field"] == "holder_name"
    assert item.raw_metrics["candidate"] is False
    assert item.raw_metrics["flagged_metrics"] == []
    assert item.raw_metrics["reference_line_count"] >= 3
    assert "noise_mad" in item.raw_metrics["metrics"]
    assert "blockiness_8x8" in item.raw_metrics["metrics"]
    assert "glyph_width_median" in item.raw_metrics["comparisons"]
    json.dumps(item.raw_metrics, allow_nan=False)


def test_tampered_field_returns_medium_candidate_not_strong() -> None:
    rgb = _doc_rgb(tampered=True)
    extraction = _holder_extraction(rgb)

    findings, evidence = analyze_extracted_fields(rgb, extraction)

    assert len(findings) == 1
    assert len(evidence) == 1
    item = evidence[0]
    finding = findings[0]
    assert item.status is CheckStatus.FOUND
    assert item.severity is Severity.MEDIUM
    assert item.raw_metrics["candidate"] is True
    assert len(item.raw_metrics["flagged_metrics"]) >= 2
    assert _is_strong_item(item) is False
    assert finding.code == CODE
    assert finding.severity is Severity.MEDIUM
    assert finding.layer == 2
    assert finding.evidence["method"] == "text_fields"
    assert finding.evidence["field"] == "holder_name"
    assert finding.evidence["bbox"] == list(item.bbox)
    assert finding.evidence["candidate"] is True
    assert finding.evidence["flagged_metrics"] == item.raw_metrics["flagged_metrics"]
    assert "کالیبره" in finding.detail_fa
    assert "کمکی" in finding.title_fa
    json.dumps(finding.evidence, allow_nan=False)


def test_no_extraction_or_missing_bbox_returns_empty() -> None:
    blank = np.full((64, 64, 3), 255, dtype=np.uint8)
    assert analyze_extracted_fields(blank, None) == ([], [])
    assert analyze_extracted_fields(blank, InvoiceExtraction()) == ([], [])
    with_bbox = InvoiceExtraction.model_validate(
        {
            "field_metadata": {
                "holder_name": {
                    "value_raw": "Ali",
                    "value_normalized": "Ali",
                    "bbox_normalized": [0.2, 0.2, 0.5, 0.1],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            }
        }
    )
    assert analyze_extracted_fields(blank, with_bbox) == ([], [])


@pytest.mark.parametrize("read_status", ["MISSING", "UNREADABLE"])
def test_missing_or_unreadable_fields_are_skipped(read_status: str) -> None:
    rgb = _doc_rgb()
    extraction = _holder_extraction(rgb, read_status=read_status)

    assert analyze_extracted_fields(rgb, extraction) == ([], [])


def test_bbox_without_overlapping_line_is_skipped() -> None:
    rgb = _doc_rgb()
    extraction = InvoiceExtraction.model_validate(
        {
            "holder_name": "Sara Mohammadi",
            "field_metadata": {
                "holder_name": {
                    "value_raw": "Sara Mohammadi",
                    "value_normalized": "Sara Mohammadi",
                    "bbox_normalized": [0.05, 0.95, 0.2, 0.03],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            },
        }
    )

    assert analyze_extracted_fields(rgb, extraction) == ([], [])


def test_invalid_rgb_and_size_mismatch_raise() -> None:
    with pytest.raises(ValueError):
        analyze_extracted_fields(np.zeros((10, 10), dtype=np.uint8), None)
    rgb = _doc_rgb()
    extraction = _holder_extraction(rgb)
    with pytest.raises(ValueError):
        analyze_extracted_fields(rgb, extraction, image_size=(1, 1))


class _ExtractionClient(VLMClient):
    model = "scripted-text-consistency"
    is_mock = False

    def __init__(self, response: str) -> None:
        self._response = response
        self.calls = 0

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.calls += 1
        return self._response


def test_pipeline_merges_auxiliary_field_evidence_and_finding(tmp_path: Path) -> None:
    rgb = _doc_rgb(tampered=True)
    extraction = _holder_extraction(rgb)
    field = extraction.field_metadata["holder_name"]
    payload = json.dumps(
        {
            "extraction": {
                "document_type": "general_invoice",
                "holder_name": "Sara Mohammadi",
                "items": [],
                "field_metadata": {
                    "holder_name": field.model_dump(mode="json"),
                },
            }
        },
        ensure_ascii=False,
    )
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_typography_check=False,
        vlm_review_enabled=False,
    )
    report = run_analysis(
        AnalysisRequest(file_bytes=_png_bytes(rgb)),
        settings=settings,
        client=_ExtractionClient(payload),
        run_id="text-consistency-test",
        today=date(2026, 12, 17),
    )

    assert report.layer2.status is LayerStatus.WARNING
    items = [
        item
        for item in report.layer2.detector_evidence
        if item.source == SOURCE
    ]
    assert len(items) == 1
    assert items[0].status is CheckStatus.FOUND
    assert items[0].severity is Severity.MEDIUM
    assert _is_strong_item(items[0]) is False
    finding = next(
        f for f in report.findings if f.code == CODE and f.severity is Severity.MEDIUM
    )
    assert finding.layer == 2
    package_items = [
        item
        for item in report.evidence_package.classical_evidence
        if item.source == SOURCE
    ]
    assert package_items
    assert all(_is_strong_item(item) is False for item in package_items)
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    from fraudguard.vlm.review_input import collect_review_crops

    crops = collect_review_crops(report.evidence_package, rgb)
    assert any(crop.label == "field:holder_name" for crop in crops)
    assert all(not crop.label.startswith("crop:ev-pixel-text-") for crop in crops)
