"""Tests for VLM/OCR-free document line-consistency candidate analysis (ADR-091)."""

from __future__ import annotations

import ast
import io
import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from fraudguard.config import Settings
from fraudguard.pipeline import run_analysis
from fraudguard.pixel.line_consistency import (
    CODE,
    LIMITATIONS_FA,
    SOURCE,
    analyze_document_lines,
)
from fraudguard.policy import _is_strong_item
from fraudguard.schemas import (
    AnalysisRequest,
    CheckStatus,
    EvidenceKind,
    LayerStatus,
    Severity,
    VerificationStatus,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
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


def _doc_rgb(*, tamper_index: int | None = 1) -> np.ndarray:
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    for index, text in enumerate(_TEXTS):
        if tamper_index is not None and index == tamper_index:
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


def test_clean_document_returns_no_candidates() -> None:
    rgb = _doc_rgb(tamper_index=None)

    findings, evidence = analyze_document_lines(rgb)

    assert findings == []
    assert evidence == []


def test_tampered_body_line_returns_medium_candidate_not_strong() -> None:
    rgb = _doc_rgb(tamper_index=1)

    findings, evidence = analyze_document_lines(rgb, image_size=(900, 620))

    assert len(findings) == 1
    assert len(evidence) == 1
    item = evidence[0]
    finding = findings[0]
    assert item.source == SOURCE
    assert item.code == CODE
    assert item.status is CheckStatus.FOUND
    assert item.severity is Severity.MEDIUM
    assert item.evidence_kind is EvidenceKind.CLASSICAL_IMAGE
    assert item.verification_status is VerificationStatus.NOT_REQUIRED
    assert item.lineage_id == "pixel:line_consistency"
    assert item.bbox is not None and min(item.bbox) > 0
    assert item.limitations_fa == LIMITATIONS_FA
    assert "کالیبره" in LIMITATIONS_FA
    assert _is_strong_item(item) is False
    assert item.raw_metrics["method"] == "document_line_self_consistency"
    assert item.raw_metrics["candidate"] is True
    assert len(item.raw_metrics["flagged_metrics"]) >= 3
    assert item.raw_metrics["reference_line_count"] >= 3
    assert "noise_mad" in item.raw_metrics["metrics"]
    assert "glyph_width_median" in item.raw_metrics["comparisons"]
    json.dumps(item.raw_metrics, allow_nan=False)
    assert finding.code == CODE
    assert finding.severity is Severity.MEDIUM
    assert finding.layer == 2
    assert finding.evidence["method"] == "line_consistency"
    assert finding.evidence["bbox"] == list(item.bbox)
    assert finding.evidence["flagged_metrics"] == item.raw_metrics["flagged_metrics"]
    assert "کالیبره" in finding.detail_fa
    json.dumps(finding.evidence, allow_nan=False)


def test_top_header_band_is_excluded_from_candidates() -> None:
    rgb = _doc_rgb(tamper_index=0)

    findings, evidence = analyze_document_lines(rgb)

    assert findings == []
    assert evidence == []


def test_flat_image_and_invalid_inputs() -> None:
    blank = np.full((64, 64, 3), 255, dtype=np.uint8)
    assert analyze_document_lines(blank) == ([], [])
    with pytest.raises(ValueError):
        analyze_document_lines(np.zeros((10, 10), dtype=np.uint8))
    rgb = _doc_rgb(tamper_index=1)
    with pytest.raises(ValueError):
        analyze_document_lines(rgb, image_size=(1, 1))


def test_demo_samples_do_not_trigger_line_consistency_candidates() -> None:
    for path in sorted(SAMPLES.glob("*.jpg")):
        rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
        findings, evidence = analyze_document_lines(rgb)
        assert findings == [], path.name
        assert evidence == [], path.name


def test_extreme_geometry_outlier_enables_offline_font_mismatch_candidate() -> None:
    for clean_name in (
        "01_pharmacy_clean.jpg",
        "04_police_report.jpg",
        "05_english_general_invoice_clean.jpg",
    ):
        rgb = np.asarray(
            Image.open(SAMPLES / clean_name).convert("RGB"), dtype=np.uint8
        )
        assert analyze_document_lines(rgb, extreme_geometry_outlier=True) == ([], []), (
            clean_name
        )

    rgb = np.asarray(
        Image.open(SAMPLES / "08_medical_certificate_font_mismatch.jpg").convert(
            "RGB"
        ),
        dtype=np.uint8,
    )
    default_findings, default_evidence = analyze_document_lines(rgb)
    assert default_findings == []
    assert default_evidence == []

    findings, evidence = analyze_document_lines(
        rgb, extreme_geometry_outlier=True
    )

    assert findings
    assert evidence
    assert any(
        item.raw_metrics["candidate_rule"] == "extreme_geometry"
        and item.raw_metrics["extreme_geometry_outlier"] is True
        for item in evidence
    )
    assert all(_is_strong_item(item) is False for item in evidence)
    assert all(finding.severity is Severity.MEDIUM for finding in findings)
    assert any(finding.evidence["extreme_geometry_outlier"] for finding in findings)


def test_min_candidate_line_height_suppresses_low_res_candidate() -> None:
    rgb = _doc_rgb(tamper_index=1)
    small = np.asarray(
        Image.fromarray(rgb).resize((360, 248), Image.Resampling.LANCZOS),
        dtype=np.uint8,
    )

    default_findings, default_evidence = analyze_document_lines(
        small, extreme_geometry_outlier=True
    )
    assert default_findings and default_evidence
    assert max(
        int(item.raw_metrics["metrics"]["line_height"])
        for item in default_evidence
    ) < 16

    findings, evidence = analyze_document_lines(
        small,
        extreme_geometry_outlier=True,
        min_candidate_line_height=16,
    )
    assert findings == []
    assert evidence == []

    with pytest.raises(ValueError):
        analyze_document_lines(small, min_candidate_line_height=-1)
    with pytest.raises(ValueError):
        analyze_document_lines(small, min_candidate_line_height=True)  # type: ignore[arg-type]


def test_pipeline_line_candidate_works_without_vlm(tmp_path: Path) -> None:
    empty_sidecars = tmp_path / "empty_sidecars"
    empty_sidecars.mkdir()
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_mock_mode=True,
        vlm_mock_sidecar_dir=empty_sidecars,
    )
    report = run_analysis(
        AnalysisRequest(file_bytes=_png_bytes(_doc_rgb(tamper_index=1))),
        settings=settings,
        run_id="offline-line-test",
        today=date(2026, 12, 17),
    )

    assert report.layer3.status is LayerStatus.ERROR
    assert report.layer2.status is LayerStatus.WARNING
    finding = next(
        item
        for item in report.findings
        if item.code == CODE and item.severity is Severity.MEDIUM
    )
    assert finding.layer == 2
    items = [
        item
        for item in report.layer2.detector_evidence
        if item.source == SOURCE
    ]
    assert items
    assert all(_is_strong_item(item) is False for item in items)
    package_items = [
        item
        for item in report.evidence_package.classical_evidence
        if item.source == SOURCE
    ]
    assert package_items
    assert all(_is_strong_item(item) is False for item in package_items)
    assert report.internal_result.verdict.value == "INCONCLUSIVE"


def test_offline_pixel_modules_do_not_import_vlm_layers_or_pipeline() -> None:
    forbidden_prefixes = (
        "fraudguard.vlm",
        "fraudguard.layers",
        "fraudguard.pipeline",
    )
    pixel_dir = ROOT / "src" / "fraudguard" / "pixel"
    for filename in ("document_text.py", "line_consistency.py", "text_consistency.py"):
        tree = ast.parse((pixel_dir / filename).read_text(encoding="utf-8"))
        imported: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
        for module in imported:
            assert not module.startswith(forbidden_prefixes), (filename, module)
