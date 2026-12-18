"""Tests for the standalone classical/VLM-free pipeline (ADR-096)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from pydantic import ValidationError

from fraudguard.archive import ARCHIVE_VERSION, PhashArchive
from fraudguard.imaging import UnreadableImageError
from fraudguard.layers import layer1_metadata, layer2_pixel
from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_schemas import (
    OfflineAnalysisRequest,
    OfflineAnalysisStatus,
    OfflinePriority,
    OfflinePublicStatus,
    OfflineVerdict,
)
from fraudguard.pixel import line_consistency
from fraudguard.schemas import CheckStatus, EvidenceKind, LayerStatus, Severity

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
_FORBIDDEN_HEALTHY_CLAIMS = (
    "بدون نشانه تقلب",
    "تأیید سالم",
    "سند سالم",
    "بدون نشانهٔ تقلب",
)


def _font(size: int = 28) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _doc_png(*, tamper: bool = False) -> bytes:
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    for index, text in enumerate(_TEXTS):
        if tamper and index == 1:
            rng = np.random.default_rng(1)
            patch = np.full((56, 700, 3), 255, dtype=np.float64)
            patch = np.clip(patch + rng.normal(0, 9, size=patch.shape), 0, 255)
            image.paste(Image.fromarray(patch.astype(np.uint8)), (35, y - 8))
            draw = ImageDraw.Draw(image)
            draw.text((45, y), text, font=_font(42), fill=(10, 40, 150))
        else:
            draw.text((45, y), text, font=_font(28), fill=(20, 20, 20))
        y += 68
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _editor_jpeg() -> bytes:
    image = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(5):
        y = 55 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
    exif = Image.Exif()
    exif[305] = "Adobe Photoshop 2024"
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95, exif=exif)
    return buffer.getvalue()


def _flat_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (360, 260), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _settings(tmp_path: Path) -> OfflineSettings:
    return OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )


def test_clean_document_is_screened_conservatively_with_isolated_artifacts(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    raw = _doc_png(tamper=False)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=raw, claim_id="CLM-1"),
        settings=settings,
        run_id="off-clean",
        source="offline_ui",
    )

    assert report.analysis_id == "off-clean"
    assert report.claim_id == "CLM-1"
    assert report.content_checked is False
    assert report.public_result.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert report.internal_result.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert report.internal_result.content_checked is False
    assert report.internal_result.review_required is True
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.analysis_status is OfflineAnalysisStatus.CLASSICAL_COMPLETE
    assert report.internal_result.classical_coverage == 1.0
    assert report.errors == []
    assert report.policy_version == "offline-policy-v1"
    assert set(report.durations_ms) == {"layer0", "layer1", "layer2", "line_consistency"}
    assert all(value >= 0 for value in report.durations_ms.values())
    assert report.line_consistency_candidates == []
    assert report.layer0.phash_hex and len(report.layer0.phash_hex) == 16
    assert report.layer2.heatmap_path and report.layer2.overlay_path

    package = report.evidence_package
    assert package.content_checked is False
    assert set(package.check_statuses) == {
        "layer0_quality",
        "layer1_metadata",
        "layer2_pixel",
        "line_consistency",
    }
    assert package.missing_checks == []
    assert package.classical_evidence
    assert all(item.limitations_fa for item in package.classical_evidence)
    assert all(
        "VLM" not in item.summary_fa
        and "VLM" not in (item.limitations_fa or "")
        for item in package.classical_evidence
    )
    assert all(
        "VLM" not in finding.title_fa and "VLM" not in finding.detail_fa
        for finding in report.findings
    )
    assert "VLM-B" not in report.plain_report_fa and "VLM-A" not in report.plain_report_fa
    assert report.limitations_fa
    assert "محتوا" in report.limitations_fa[0]
    assert "محتوای سند" in report.public_result.message_fa
    assert "بررسی نشده" in report.public_result.message_fa

    assert "محتوا" in report.plain_report_fa
    assert "بررسی محتوایی" in report.plain_report_fa
    for claim in _FORBIDDEN_HEALTHY_CLAIMS:
        assert claim not in report.plain_report_fa
        assert claim not in report.public_result.message_fa

    payload = report.model_dump(mode="json")
    assert set(payload).isdisjoint({"layer3", "layer4", "vlm_review", "evidence_package_vlm"})
    assert not any("vlm" in key.lower() for key in payload)

    run_dir = tmp_path / "artifacts" / "off-clean"
    assert (run_dir / "report.json").is_file()
    assert (run_dir / "document.png").read_bytes() == raw
    assert (run_dir / "heatmap.png").is_file()
    assert (run_dir / "overlay.png").is_file()
    stored = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert stored["content_checked"] is False
    assert stored["analysis_id"] == "off-clean"
    assert "layer3" not in stored and "layer4" not in stored

    archive = PhashArchive(settings.archive_path)
    entries = archive.entries()
    assert len(entries) == 1
    assert entries[0].doc_id == "off-clean"
    assert entries[0].filename == "upload"
    assert entries[0].claim_id == "CLM-1"
    assert entries[0].source == "offline_ui"


def test_tampered_line_candidate_is_auxiliary_and_not_strong(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_png(tamper=True)),
        settings=settings,
        run_id="off-tamper",
    )

    assert report.line_consistency_candidates
    candidate = report.line_consistency_candidates[0]
    assert candidate.code == "L2_LINE_CONSISTENCY"
    assert candidate.status is CheckStatus.FOUND
    assert candidate.severity is Severity.MEDIUM
    assert candidate.evidence_kind is EvidenceKind.CLASSICAL_IMAGE
    assert candidate.bbox is not None
    assert len(candidate.raw_metrics.get("flagged_metrics", [])) >= 3
    assert candidate.limitations_fa and "کالیبره" in candidate.limitations_fa
    assert any(finding.code == "L2_LINE_CONSISTENCY" for finding in report.findings)
    assert candidate.evidence_id in report.internal_result.weak_evidence_ids

    strong_ids = {
        eid
        for group in report.internal_result.strong_evidence_groups
        for eid in group
    }
    assert candidate.evidence_id not in strong_ids
    assert report.internal_result.review_required is True
    assert report.content_checked is False
    if report.internal_result.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED:
        assert report.public_result.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert report.public_result.message_fa != ""


def test_editor_marker_is_strong_classical_evidence_requiring_review(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_editor_jpeg()),
        settings=settings,
        run_id="off-editor",
    )

    codes = {finding.code for finding in report.findings}
    assert "L1_EDITOR_MARKERS" in codes
    assert report.internal_result.verdict is OfflineVerdict.CLASSICAL_SUSPICION
    assert report.public_result.status is OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED
    assert report.internal_result.priority is OfflinePriority.MEDIUM
    assert len(report.internal_result.strong_evidence_groups) == 1
    assert report.internal_result.strong_evidence_groups[0] == ["ev-l1-1"]
    assert report.content_checked is False
    assert "محتوای سند" in report.public_result.message_fa
    assert "بررسی نشده" in report.public_result.message_fa


def test_two_independent_strong_groups_raise_high_suspicion(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    raw = _editor_jpeg()
    first = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=raw), settings=settings, run_id="off-first"
    )
    second = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=raw), settings=settings, run_id="off-second"
    )

    assert first.internal_result.verdict is OfflineVerdict.CLASSICAL_SUSPICION
    assert second.internal_result.verdict is OfflineVerdict.CLASSICAL_HIGH_SUSPICION
    assert second.internal_result.priority is OfflinePriority.HIGH
    assert second.public_result.status is OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED
    assert len(second.internal_result.strong_evidence_groups) >= 2
    assert "L0_DUPLICATE_CANDIDATE" in {finding.code for finding in second.findings}
    assert second.evidence_package.archive_matches
    assert second.content_checked is False


def test_blurry_flat_image_requires_resubmit_and_never_claims_healthy(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_flat_png()),
        settings=settings,
        run_id="off-flat",
    )

    assert report.layer0.is_blurry is True
    assert report.internal_result.verdict is OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT
    assert report.public_result.status is OfflinePublicStatus.RESUBMIT_REQUIRED
    assert report.internal_result.priority is OfflinePriority.LOW
    assert report.internal_result.strong_evidence_groups == []
    assert "blurry_without_strong_evidence" in report.internal_result.notes
    assert "محتوای سند" in report.public_result.message_fa
    for claim in _FORBIDDEN_HEALTHY_CLAIMS:
        assert claim not in report.public_result.message_fa
        assert claim not in report.plain_report_fa


def test_invalid_inputs_raise_without_artifacts(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with pytest.raises(UnreadableImageError):
        run_offline_analysis(
            OfflineAnalysisRequest(file_bytes=b"not-an-image"),
            settings=settings,
            run_id="off-bad",
        )
    assert not (tmp_path / "artifacts" / "off-bad").exists()
    assert not (tmp_path / "data" / "archive.json").exists()
    assert not (tmp_path / "data" / "archive.db").exists()

    with pytest.raises(ValueError, match="run_id"):
        run_offline_analysis(
            OfflineAnalysisRequest(file_bytes=_flat_png()),
            settings=settings,
            run_id="../escape",
        )
    assert not (tmp_path / "artifacts").exists()

    with pytest.raises(ValidationError):
        OfflineAnalysisRequest()
    with pytest.raises(ValidationError):
        OfflineAnalysisRequest(file_bytes=b"x", file_path=Path("a.jpg"))


def test_layer_failures_degrade_softly_and_stay_conservative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    raw = _doc_png(tamper=False)

    def _broken_layer1(*args, **kwargs):
        raise RuntimeError("metadata boom")

    monkeypatch.setattr(layer1_metadata, "analyze", _broken_layer1)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=raw), settings=settings, run_id="off-l1fail"
    )
    assert report.layer1.status is LayerStatus.ERROR
    assert report.errors == ["layer1_failed"]
    assert report.evidence_package.check_statuses["layer1_metadata"] is CheckStatus.ERROR
    assert "layer1_metadata" in report.evidence_package.missing_checks
    assert report.internal_result.analysis_status is OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT
    assert report.internal_result.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert report.internal_result.verdict is not OfflineVerdict.ANALYSIS_FAILED
    assert "layer_checks_incomplete" in report.internal_result.notes
    assert "محتوای سند" in report.public_result.message_fa
    assert "متادیتا" in report.plain_report_fa


def test_layer2_failure_is_explicit_and_is_not_archived(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)

    def _broken_layer2(*args, **kwargs):
        raise RuntimeError("pixel boom")

    monkeypatch.setattr(layer2_pixel, "analyze", _broken_layer2)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_flat_png()),
        settings=settings,
        run_id="off-l2fail",
    )
    assert report.layer2.status is LayerStatus.ERROR
    assert report.errors == ["layer2_failed"]
    assert "layer2_pixel" in report.evidence_package.missing_checks
    assert report.internal_result.analysis_status is OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT
    assert report.layer2.heatmap_path is None and report.layer2.overlay_path is None
    assert report.content_checked is False
    assert (tmp_path / "artifacts" / "off-l2fail" / "report.json").is_file()
    assert PhashArchive(settings.archive_path).entries() == []


def test_line_consistency_failure_marks_partial_without_breaking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)

    def _broken_lines(*args, **kwargs):
        raise RuntimeError("line boom")

    monkeypatch.setattr(line_consistency, "analyze_document_lines", _broken_lines)
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_png(tamper=False)),
        settings=settings,
        run_id="off-linefail",
    )
    assert report.errors == ["line_consistency_failed"]
    assert report.evidence_package.check_statuses["line_consistency"] is CheckStatus.ERROR
    assert report.internal_result.analysis_status is OfflineAnalysisStatus.CLASSICAL_PARTIAL
    assert report.internal_result.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert "خطوط" in report.plain_report_fa


def test_offline_pipeline_uses_existing_sqlite_archive_and_migrates_legacy_json(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    legacy_payload = {
        "version": ARCHIVE_VERSION,
        "entries": [
            {
                "doc_id": "legacy-doc",
                "phash_hex": "0" * 16,
                "filename": "old.jpg",
                "created_at": "2026-01-01T00:00:00+00:00",
                "source": "ui",
                "claim_id": None,
            }
        ],
    }
    legacy_text = json.dumps(legacy_payload, ensure_ascii=False)
    (data_dir / "archive.json").write_text(legacy_text, encoding="utf-8")

    run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_png(tamper=False)),
        settings=settings,
        run_id="off-archive",
    )

    assert (data_dir / "archive.json").read_text(encoding="utf-8") == legacy_text
    archive = PhashArchive(settings.archive_path)
    assert archive.db_path.is_file()
    entries = archive.entries()
    assert [entry.doc_id for entry in entries] == ["legacy-doc", "off-archive"]
    assert entries[1].source == "offline"


def test_offline_pipeline_enables_extreme_geometry_candidate_on_font_mismatch_demo(
    tmp_path: Path,
) -> None:
    sample = (
        Path(__file__).resolve().parents[1]
        / "samples"
        / "08_medical_certificate_font_mismatch.jpg"
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=sample.read_bytes()),
        settings=_settings(tmp_path),
        run_id="off-font-demo",
        source="offline_test",
    )

    items = [
        item
        for item in report.line_consistency_candidates
        if item.source == "pixel_line_consistency"
    ]
    assert items
    assert any(
        item.raw_metrics.get("extreme_geometry_outlier") is True for item in items
    )
    package_items = [
        item
        for item in report.evidence_package.classical_evidence
        if item.source == "pixel_line_consistency"
    ]
    assert package_items
    strong_ids = {
        evidence_id
        for group in report.internal_result.strong_evidence_groups
        for evidence_id in group
    }
    assert all(item.evidence_id not in strong_ids for item in items)
    assert all(item.evidence_id not in strong_ids for item in package_items)
    assert report.internal_result.content_checked is False
    assert any(finding.code == "L2_LINE_CONSISTENCY" for finding in report.findings)
    overlay = np.asarray(
        Image.open(tmp_path / "artifacts" / "off-font-demo" / "overlay.png").convert(
            "RGB"
        )
    )
    amber_rgb = (255, 200, 0)
    assert any(
        item.bbox is not None
        and tuple(int(channel) for channel in overlay[item.bbox[1], item.bbox[0]])
        == amber_rgb
        for item in items
    )


def test_auxiliary_resampling_candidate_does_not_raise_priority(tmp_path: Path) -> None:
    sample = (
        Path(__file__).resolve().parents[1]
        / "samples"
        / "04_police_report.jpg"
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=sample.read_bytes()),
        settings=_settings(tmp_path),
        run_id="off-clean-aux",
    )

    resampling = next(
        item
        for item in report.evidence_package.classical_evidence
        if item.source == "pixel_resampling"
    )
    assert resampling.status is CheckStatus.FOUND
    assert resampling.raw_metrics.get("auxiliary") is True
    assert "ev-pixel-resampling" in report.internal_result.auxiliary_evidence_ids
    assert "ev-pixel-resampling" not in report.internal_result.weak_evidence_ids
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.priority is OfflinePriority.LOW
    assert report.public_result.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED


def test_metadata_summary_includes_structural_file_structure(tmp_path: Path) -> None:
    jpeg_settings = _settings(tmp_path / "jpeg")
    jpeg_raw = _editor_jpeg()
    jpeg_report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=jpeg_raw),
        settings=jpeg_settings,
        run_id="off-structure-jpeg",
    )
    jpeg_structure = jpeg_report.metadata_summary.file_structure
    assert jpeg_structure["format"] == "JPEG"
    assert jpeg_structure["size_bytes"] == len(jpeg_raw)
    assert jpeg_structure["jpeg"]["eoi_found"] is True
    assert jpeg_structure["jpeg"]["quantization_table_count"] >= 1
    assert "jpeg:app0" in jpeg_structure["jpeg"]["segments"]
    stored_jpeg = json.loads(
        (tmp_path / "jpeg" / "artifacts" / "off-structure-jpeg" / "report.json").read_text(
            encoding="utf-8"
        )
    )
    assert stored_jpeg["metadata_summary"]["file_structure"]["format"] == "JPEG"

    png_settings = _settings(tmp_path / "png")
    png_report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_png(tamper=False)),
        settings=png_settings,
        run_id="off-structure-png",
    )
    png_structure = png_report.metadata_summary.file_structure
    assert png_structure["format"] == "PNG"
    assert png_structure["png"]["iend_found"] is True
    assert png_structure["png"]["chunks"]["IEND"] == 1
    assert png_structure["png"]["chunks"]["IDAT"] >= 1
    assert png_structure["trailing_bytes"] == 0
