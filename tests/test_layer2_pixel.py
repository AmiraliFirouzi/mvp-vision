"""Tests for the layer 2 pixel forensics pipeline (artifacts, findings, run_id)."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.config import Settings
from fraudguard.layers.layer2_pixel import analyze
from fraudguard.pixel.base import BasePixelForensicsDetector
from fraudguard.schemas import (
    CheckStatus,
    Layer2Report,
    LayerStatus,
    PixelForensicsResult,
    Severity,
)

PATCH = (70, 40, 48, 32)  # x, y, w, h of the pasted noisy patch


def _jpeg_roundtrip(rgb: np.ndarray, quality: int = 90) -> np.ndarray:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    with Image.open(buffer) as img:
        return np.array(img.convert("RGB"), dtype=np.uint8)


def _clean_rgb() -> np.ndarray:
    yy, xx = np.mgrid[0:96, 0:128]
    bg = 220 + 15 * np.sin(xx / 30.0) + 10 * np.cos(yy / 25.0)
    img = np.stack([bg, bg, bg], axis=2).clip(0, 255).astype(np.uint8)
    rng = np.random.default_rng(5)
    noise = rng.normal(0, 2.0, size=img.shape).astype(np.float32)
    noisy = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return _jpeg_roundtrip(noisy)


def _tampered_rgb() -> np.ndarray:
    clean = _clean_rgb()
    x, y, w, h = PATCH
    rng = np.random.default_rng(11)
    patch = rng.integers(0, 255, size=(h, w, 3), dtype=np.uint8)
    tampered = clean.copy()
    tampered[y : y + h, x : x + w] = patch
    return tampered


def _overlaps(bbox: tuple[int, int, int, int], patch: tuple[int, int, int, int]) -> bool:
    x, y, w, h = bbox
    px, py, pw, ph = patch
    return min(x + w, px + pw) > max(x, px) and min(y + h, py + ph) > max(y, py)


class _FixedDetector(BasePixelForensicsDetector):
    def __init__(self, name: str, heatmap: np.ndarray, *, score: float = 0.0) -> None:
        self.name = name
        self._heatmap = heatmap
        self._score = score

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        return PixelForensicsResult(
            method=self.name, score=self._score, heatmap=self._heatmap
        )


class _FailingDetector(BasePixelForensicsDetector):
    name = "resampling"
    auxiliary = True

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        raise RuntimeError("detector exploded")


def test_layer2_records_each_detector_raw_score(tmp_path: Path) -> None:
    rgb = _clean_rgb()
    heat = np.zeros(rgb.shape[:2], dtype=np.float32)
    settings = Settings(artifacts_dir=tmp_path / "artifacts")
    detectors = [
        _FixedDetector("ela", heat, score=12.5),
        _FixedDetector("srm", heat, score=34.25),
        _FixedDetector("erasure", heat, score=56.75),
    ]

    report = analyze(rgb, settings, run_id="scores", detectors=detectors)

    assert report.detector_scores == {"ela": 12.5, "srm": 34.25, "erasure": 56.75}
    evidence = {item.source: item for item in report.detector_evidence}
    assert set(evidence) == {"pixel_ela", "pixel_srm", "pixel_erasure"}
    assert evidence["pixel_ela"].raw_metrics["score"] == 12.5
    assert evidence["pixel_erasure"].raw_metrics["score"] == 56.75
    restored = Layer2Report.model_validate_json(report.model_dump_json())
    assert restored.detector_scores == report.detector_scores
    assert restored.detector_evidence == report.detector_evidence


def test_layer2_detector_evidence_records_limitations_and_applicability(
    tmp_path: Path,
) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_clean_rgb(), settings, run_id="evidence-links")

    items = {item.source: item for item in report.detector_evidence}
    assert set(items) == {
        "pixel_ela",
        "pixel_srm",
        "pixel_erasure",
        "pixel_residual_stats",
        "pixel_color_channels",
        "pixel_copy_move",
        "pixel_resampling",
    }
    for method, item in items.items():
        short = method.removeprefix("pixel_")
        assert item.evidence_id == f"ev-pixel-{short}"
        assert item.code == f"L2_DETECTOR_{short.upper()}"
        assert item.raw_metrics["score"] == report.detector_scores[short]
        assert item.limitations_fa
        assert item.status in {
            CheckStatus.PASSED,
            CheckStatus.FOUND,
            CheckStatus.NOT_APPLICABLE,
        }
        if method in {"pixel_color_channels", "pixel_copy_move"}:
            assert item.applicable is False
            assert item.applicability_reason_fa
        else:
            assert item.applicable is True
        if method == "pixel_resampling":
            assert item.status is CheckStatus.PASSED
            assert item.bbox is None
            assert "resampling" in item.summary_fa
            assert item.raw_metrics["method"] == "alternating_neighbors_em"
    color_item = items["pixel_color_channels"]
    assert color_item.status is CheckStatus.NOT_APPLICABLE
    assert color_item.raw_metrics["blocks_valid"] == 0
    assert color_item.raw_metrics["blocks_excluded"]["low_ink"] == 12
    copy_item = items["pixel_copy_move"]
    assert copy_item.status is CheckStatus.NOT_APPLICABLE
    assert copy_item.raw_metrics["keypoints"] < 20
    assert copy_item.raw_metrics["suspicious_clusters"] == []
    assert set(copy_item.raw_metrics["rejected_counts"]) == {
        "too_few_matches",
        "too_few_inliers",
        "implausible_transform",
        "small_or_collinear",
        "natural_repetition",
        "weak_patch_similarity",
        "near_or_self",
    }
    residual_stats = items["pixel_residual_stats"]
    assert residual_stats.status is CheckStatus.PASSED
    assert residual_stats.severity is Severity.INFO
    assert residual_stats.image_artifact_path is None
    assert residual_stats.raw_metrics["blocks_valid"] > 0
    assert set(residual_stats.raw_metrics["kurtosis"]) == {
        "mean",
        "std",
        "p50",
        "p95",
        "min",
        "max",
    }
    assert "آستانهٔ جعل نیست" in residual_stats.summary_fa


def test_layer2_flat_digital_image_marks_srm_and_erasure_not_applicable(
    tmp_path: Path,
) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")
    flat_rgb = np.full((64, 64, 3), 255, dtype=np.uint8)

    report = analyze(flat_rgb, settings, run_id="flat-digital")

    items = {item.source: item for item in report.detector_evidence}
    for source in (
        "pixel_srm",
        "pixel_erasure",
        "pixel_residual_stats",
        "pixel_color_channels",
        "pixel_copy_move",
        "pixel_resampling",
    ):
        item = items[source]
        assert item.status is CheckStatus.NOT_APPLICABLE
        assert item.applicable is False
        assert item.applicability_reason_fa
        assert item.limitations_fa
        assert item.image_artifact_path is None
    assert items["pixel_ela"].status is CheckStatus.PASSED
    assert items["pixel_ela"].limitations_fa
    assert items["pixel_srm"].raw_metrics["tail_score"] == 0.0
    assert len(items["pixel_srm"].raw_metrics["kernels"]) == 5
    assert items["pixel_residual_stats"].raw_metrics["blocks_valid"] == 0
    assert report.detector_scores["srm"] == 0.0
    assert report.detector_scores["erasure"] == 0.0
    assert report.detector_scores["residual_stats"] == 0.0
    assert report.detector_scores["color_channels"] == 0.0
    assert report.detector_scores["copy_move"] == 0.0
    assert report.detector_scores["resampling"] == 0.0
    assert report.hotspots == []


def test_layer2_evidence_carries_ela_raw_metrics_and_image_format(
    tmp_path: Path,
) -> None:
    settings = Settings(_env_file=None, artifacts_dir=tmp_path / "artifacts")

    report = analyze(
        _clean_rgb(), settings, run_id="ela-stats", image_format="jpeg"
    )

    assert report.image_format == "JPEG"
    ela_item = next(
        item for item in report.detector_evidence if item.source == "pixel_ela"
    )
    metrics = ela_item.raw_metrics
    assert metrics["score"] == report.detector_scores["ela"]
    assert metrics["tail_score"] == pytest.approx(metrics["score"], abs=1e-4)
    assert metrics["qualities"] == [75, 85, 90, 95]
    assert set(metrics["percentiles"]) == {"p50", "p95", "p99", "p99.5"}
    assert metrics["image_format"] == "JPEG"
    assert ela_item.applicable is True
    assert ela_item.limitations_fa
    srm_item = next(
        item for item in report.detector_evidence if item.source == "pixel_srm"
    )
    srm_metrics = srm_item.raw_metrics
    assert srm_metrics["score"] == report.detector_scores["srm"]
    assert srm_metrics["tail_score"] == pytest.approx(srm_metrics["score"], abs=1e-4)
    assert len(srm_metrics["kernels"]) == 5
    assert set(srm_metrics["local_noise"]) == {"32", "64"}
    assert srm_metrics["image_format"] == "JPEG"
    restored = Layer2Report.model_validate_json(report.model_dump_json())
    assert restored == report


def test_layer2_uses_configured_ela_qualities_and_normalizes_format(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        ela_qualities=(80, 95),
    )

    report = analyze(
        _clean_rgb(), settings, run_id="ela-settings", image_format=" png "
    )

    assert report.image_format == "PNG"
    ela_item = next(
        item for item in report.detector_evidence if item.source == "pixel_ela"
    )
    assert ela_item.raw_metrics["qualities"] == [80, 95]
    assert [
        entry["quality"] for entry in ela_item.raw_metrics["quality_results"]
    ] == [80, 95]
    assert ela_item.raw_metrics["image_format"] == "PNG"
    assert all(
        item.raw_metrics["image_format"] == "PNG"
        for item in report.detector_evidence
    )


def test_layer2_auxiliary_summaries_are_distinct_and_explain_high_srm_score(
    tmp_path: Path,
) -> None:
    from PIL import ImageDraw

    settings = Settings(_env_file=None, artifacts_dir=tmp_path / "artifacts")
    image = Image.new("RGB", (160, 128), "white")
    draw = ImageDraw.Draw(image)
    for index in range(4):
        y = 12 + index * 28
        draw.rectangle([10, y, 120, y + 5], fill=(25, 25, 25))
        draw.rectangle([130, y, 150, y + 5], fill=(25, 25, 25))
    rgb = np.asarray(image, dtype=np.uint8)

    report = analyze(rgb, settings, run_id="aux-summary", image_format="JPEG")

    items = {item.source: item for item in report.detector_evidence}
    assert "رنگ جوهر" in items["pixel_color_channels"].summary_fa
    assert "بلوک رنگی/مهر حذف شد" in items["pixel_color_channels"].summary_fa
    assert "شکل توزیع باقی‌مانده" not in items["pixel_color_channels"].summary_fa
    assert "شکل توزیع باقی‌مانده" in items["pixel_residual_stats"].summary_fa

    zeros = np.zeros(rgb.shape[:2], dtype=np.float32)
    high_srm = analyze(
        rgb,
        settings,
        run_id="srm-high",
        detectors=[
            _FixedDetector("ela", zeros, score=21.0),
            _FixedDetector("srm", zeros, score=98.5),
        ],
    )
    srm_item = next(item for item in high_srm.detector_evidence if item.source == "pixel_srm")
    assert srm_item.status is CheckStatus.PASSED
    assert "امتیاز خام توزیع detector بالا بود (98.50)" in srm_item.summary_fa
    assert "آستانهٔ hotspot پیدا نشد" in srm_item.summary_fa


def test_layer2_resampling_evidence_reports_candidate_blocks_as_auxiliary(
    tmp_path: Path,
) -> None:
    import cv2

    rng = np.random.default_rng(2)
    yy, xx = np.mgrid[0:260, 0:340]
    background = 230 + 8 * np.sin(xx / 17.0) + 5 * np.cos(yy / 13.0)
    noisy = np.stack([background, background, background], axis=2) + rng.normal(
        0, 5, size=(260, 340, 3)
    )
    image = Image.fromarray(noisy.clip(0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    for index in range(6):
        y = 15 + index * 28
        draw.rectangle([15, y, 130 + (index % 2) * 40, y + 8], fill=(30, 30, 40))
        draw.rectangle([190, y, 310 - (index % 3) * 30, y + 7], fill=(40, 30, 25))
    draw.text((25, 200), "INVOICE 90210 - COPY DETECT", fill=(20, 20, 20))
    for x in range(30, 310, 20):
        draw.line([(x, 210), (x + 8, 245)], fill=(40, 40, 90), width=2)
    original = np.asarray(image, dtype=np.uint8)
    resized = cv2.resize(
        original,
        (int(original.shape[1] * 1.5), int(original.shape[0] * 1.5)),
        interpolation=cv2.INTER_LINEAR,
    )
    settings = Settings(_env_file=None, artifacts_dir=tmp_path / "artifacts")

    report = analyze(resized, settings, run_id="resampling-evidence", image_format="PNG")

    item = next(
        evidence
        for evidence in report.detector_evidence
        if evidence.source == "pixel_resampling"
    )
    assert item.status is CheckStatus.FOUND
    assert item.severity is Severity.MEDIUM
    assert item.applicable is True
    assert item.image_artifact_path is None
    assert item.raw_metrics["score"] == 0.0
    assert report.detector_scores["resampling"] == 0.0
    assert item.raw_metrics["periodic_blocks"]
    assert item.raw_metrics["regions"]
    assert item.bbox == tuple(item.raw_metrics["regions"][0]["bbox"])
    x, y, w, h = item.bbox
    assert 0 <= x < resized.shape[1]
    assert 0 <= y < resized.shape[0]
    assert w > 0 and h > 0
    assert x + w <= resized.shape[1] and y + h <= resized.shape[0]
    assert item.independence_group == f"pixel:bbox:{item.bbox}"
    assert "resampling" in item.summary_fa
    assert "بلوک تناوبی کاندید" in item.summary_fa
    assert "ناحیهٔ غالب" in item.summary_fa
    assert "آستانهٔ قطعی جعل" in item.summary_fa


def test_layer2_copy_move_evidence_reports_cluster_as_medium_auxiliary(
    tmp_path: Path,
) -> None:
    rng = np.random.default_rng(4)
    base = (235 + rng.normal(0, 4, size=(260, 340, 3))).clip(0, 255).astype(np.uint8)
    image = Image.fromarray(base)
    draw = ImageDraw.Draw(image)
    draw.rectangle([15, 15, 150, 90], outline=(20, 20, 20), width=3)
    for index in range(5):
        draw.line(
            [(20, 25 + index * 12), (140, 22 + index * 12)],
            fill=(30, 30, 60),
            width=3,
        )
    draw.text((28, 48), "INVOICE 90210-XY", fill=(10, 10, 10))
    draw.ellipse([80, 30, 115, 65], outline=(180, 20, 20), width=3)
    base_rgb = np.asarray(image, dtype=np.uint8)
    copied = base_rgb.copy()
    copied[150:225, 190:325] = base_rgb[15:90, 15:150]
    settings = Settings(_env_file=None, artifacts_dir=tmp_path / "artifacts")

    report = analyze(
        copied, settings, run_id="copy-move-evidence", image_format="PNG"
    )

    item = next(
        evidence
        for evidence in report.detector_evidence
        if evidence.source == "pixel_copy_move"
    )
    assert item.status is CheckStatus.FOUND
    assert item.severity is Severity.MEDIUM
    assert item.applicable is True
    assert item.image_artifact_path is None
    assert item.raw_metrics["score"] == 0.0
    assert report.detector_scores["copy_move"] == 0.0
    assert item.raw_metrics["suspicious_clusters"]
    assert item.bbox == tuple(item.raw_metrics["suspicious_clusters"][0]["target_bbox"])
    x, y, w, h = item.bbox
    assert x >= 0 and y >= 0 and w > 0 and h > 0
    assert x + w <= copied.shape[1] and y + h <= copied.shape[0]
    assert item.independence_group == f"pixel:bbox:{item.bbox}"
    assert "Copy-Move" in item.summary_fa
    assert "inlier" in item.summary_fa
    assert "آستانهٔ قطعی جعل" in item.summary_fa


def test_layer2_auxiliary_detector_exception_becomes_error_evidence(
    tmp_path: Path,
) -> None:
    rgb = _clean_rgb()
    heat = np.zeros(rgb.shape[:2], dtype=np.float32)
    settings = Settings(_env_file=None, artifacts_dir=tmp_path / "artifacts")
    detectors = [
        _FixedDetector("ela", heat, score=12.5),
        _FixedDetector("srm", heat, score=34.25),
        _FailingDetector(),
    ]

    report = analyze(rgb, settings, run_id="detector-error", detectors=detectors)

    item = next(
        evidence
        for evidence in report.detector_evidence
        if evidence.source == "pixel_resampling"
    )
    assert item.status is CheckStatus.ERROR
    assert item.severity is Severity.INFO
    assert item.applicable is True
    assert item.bbox is None
    assert item.raw_metrics["error_type"] == "RuntimeError"
    assert item.raw_metrics["score"] == 0.0
    assert report.detector_scores["resampling"] == 0.0
    assert "خطا" in item.summary_fa
    assert "نه شاهد مثبت است و نه شاهد منفی" in item.summary_fa
    assert report.status is LayerStatus.OK
    assert Layer2Report.model_validate_json(report.model_dump_json()) == report


def test_layer2_found_detector_evidence_carries_hotspot_bbox(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_tampered_rgb(), settings, run_id="tamper-evidence")

    found = [
        item for item in report.detector_evidence if item.status is CheckStatus.FOUND
    ]
    assert found
    hotspot_boxes = {hotspot.bbox for hotspot in report.hotspots}
    for item in found:
        assert item.bbox in hotspot_boxes
        assert item.image_artifact_path == report.overlay_path
        assert item.severity in {Severity.HIGH, Severity.MEDIUM}
        assert item.limitations_fa


def test_layer2_clean_image_produces_no_hotspots(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_clean_rgb(), settings, run_id="clean_run")

    assert report.status == LayerStatus.OK
    assert report.hotspots == []
    assert report.findings == []
    assert report.pixel_risk == 0.0
    assert set(report.detector_scores) == {
        "ela",
        "srm",
        "erasure",
        "residual_stats",
        "color_channels",
        "copy_move",
        "resampling",
    }
    assert all(0.0 <= score <= 100.0 for score in report.detector_scores.values())
    assert report.detector_scores["residual_stats"] == 0.0
    assert report.detector_scores["color_channels"] == 0.0
    assert report.detector_scores["copy_move"] == 0.0
    assert report.detector_scores["resampling"] == 0.0
    assert report.heatmap_path == "artifacts/clean_run/heatmap.png"
    assert report.overlay_path == "artifacts/clean_run/overlay.png"
    assert not Path(report.heatmap_path).is_absolute()
    assert "\\" not in report.heatmap_path
    run_dir = tmp_path / "artifacts" / "clean_run"
    for name in ("heatmap.png", "overlay.png"):
        assert (run_dir / name).is_file()
    with Image.open(run_dir / "heatmap.png") as heatmap:
        assert heatmap.size == (128, 96)
    restored = Layer2Report.model_validate_json(report.model_dump_json())
    assert restored == report


def test_layer2_tampered_patch_creates_hotspot_and_finding(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_tampered_rgb(), settings, run_id="run-01")

    assert report.status == LayerStatus.WARNING
    assert report.pixel_risk > 0.0
    assert report.hotspots
    assert any(_overlaps(hotspot.bbox, PATCH) for hotspot in report.hotspots)
    assert len(report.findings) == len(report.hotspots)
    hotspot = report.hotspots[0]
    finding = report.findings[0]
    assert finding.code == "L2_SUSPICIOUS_REGION"
    assert finding.severity == Severity.HIGH
    assert finding.layer == 2
    assert hotspot.score >= 60.0
    assert finding.evidence == {
        "bbox": list(hotspot.bbox),
        "score": hotspot.score,
        "method": hotspot.method,
    }
    assert report.heatmap_path == "artifacts/run-01/heatmap.png"
    created = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert created
    assert all(path.is_relative_to(tmp_path / "artifacts") for path in created)


def test_layer2_overlay_draws_red_box_on_hotspot_border(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_tampered_rgb(), settings, run_id="overlay")

    x, y, w, h = report.hotspots[0].bbox
    overlay_file = tmp_path / "artifacts" / "overlay" / "overlay.png"
    with Image.open(overlay_file) as image:
        overlay = np.array(image.convert("RGB"))
    border_pixels = [
        (x + w // 2, y),
        (x + w // 2, y + h - 1),
        (x, y + h // 2),
        (x + w - 1, y + h // 2),
    ]
    for px, py in border_pixels:
        r, g, b = (int(channel) for channel in overlay[py, px])
        assert r > 200 and g < 80 and b < 80


@pytest.mark.parametrize("run_id", ["../escape", "a/b", "a\\b", "", "run id", "run.1"])
def test_layer2_rejects_invalid_run_id(tmp_path: Path, run_id: str) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    with pytest.raises(ValueError):
        analyze(_clean_rgb(), settings, run_id=run_id)

    assert list(tmp_path.iterdir()) == []


def test_layer2_uses_injected_detectors_and_marks_medium(tmp_path: Path) -> None:
    ela = np.zeros((120, 160), dtype=np.float32)
    ela[20:30, 30:42] = 0.8
    srm = np.zeros((120, 160), dtype=np.float32)
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(
        np.zeros((120, 160, 3), dtype=np.uint8),
        settings,
        run_id="injected",
        detectors=[_FixedDetector("ela", ela), _FixedDetector("srm", srm)],
    )

    assert report.status == LayerStatus.WARNING
    assert [hotspot.method for hotspot in report.hotspots] == ["ela"]
    assert report.hotspots[0].score == pytest.approx(48.0, abs=1e-3)
    assert report.findings[0].severity == Severity.MEDIUM
    assert report.findings[0].code == "L2_SUSPICIOUS_REGION"


def test_layer2_recompressed_patch_keeps_medium_hotspot(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_jpeg_roundtrip(_tampered_rgb()), settings, run_id="recompressed")

    assert report.status == LayerStatus.WARNING
    assert report.hotspots
    assert any(_overlaps(hotspot.bbox, PATCH) for hotspot in report.hotspots)
    assert report.hotspots[0].score < 60.0
    assert report.findings[0].severity == Severity.MEDIUM
    assert report.pixel_risk > 0.0


def _photographed_paper(*, paint_patch: bool = False) -> np.ndarray:
    height, width = 150, 200
    yy, xx = np.mgrid[0:height, 0:width]
    paper = 228 + 12 * np.sin(xx / 60.0) + 8 * np.cos(yy / 45.0)
    base = np.stack([paper, paper * 0.97, paper * 0.92], axis=2)
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 2.5, size=base.shape)
    rgb = np.clip(base + noise, 0, 255).astype(np.uint8)
    if paint_patch:
        rgb[60:75, 80:100] = (250, 250, 248)
    return rgb


def test_layer2_paint_erasure_patch_creates_erasure_hotspot(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(
        _photographed_paper(paint_patch=True), settings, run_id="erasure-run"
    )

    assert report.status == LayerStatus.WARNING
    assert report.pixel_risk > 0.0
    assert report.hotspots
    assert any(
        _overlaps(hotspot.bbox, (80, 60, 20, 15)) and hotspot.method == "erasure"
        for hotspot in report.hotspots
    )
    assert report.findings
    assert report.findings[0].code == "L2_SUSPICIOUS_REGION"
    assert report.findings[0].layer == 2


def test_layer2_clean_photographed_paper_has_zero_risk(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")

    report = analyze(_photographed_paper(), settings, run_id="photo-clean")

    assert report.status == LayerStatus.OK
    assert report.hotspots == []
    assert report.findings == []
    assert report.pixel_risk == 0.0


def test_layer2_requires_ela_and_srm_detectors(tmp_path: Path) -> None:
    settings = Settings(artifacts_dir=tmp_path / "artifacts")
    ela = np.zeros((32, 32), dtype=np.float32)

    with pytest.raises(ValueError):
        analyze(
            np.zeros((32, 32, 3), dtype=np.uint8),
            settings,
            run_id="only_ela",
            detectors=[_FixedDetector("ela", ela)],
        )

    assert not (tmp_path / "artifacts").exists()
