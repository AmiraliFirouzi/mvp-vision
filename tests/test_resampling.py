"""Tests for auxiliary resampling detector (alternating neighbors + EM, ADR-075)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.pixel.resampling import ResamplingDetector

_STAT_KEYS = {"mean", "p50", "p95", "p99"}


def _textured_document(height: int = 260, width: int = 340, *, seed: int = 2) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    background = 230 + 8 * np.sin(xx / 17.0) + 5 * np.cos(yy / 13.0)
    image_array = np.stack([background, background, background], axis=2)
    noisy = image_array + rng.normal(0, 5, size=(height, width, 3))
    image = Image.fromarray(noisy.clip(0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    for index in range(6):
        y = 15 + index * 28
        draw.rectangle([15, y, 130 + (index % 2) * 40, y + 8], fill=(30, 30, 40))
        draw.rectangle([190, y, 310 - (index % 3) * 30, y + 7], fill=(40, 30, 25))
    draw.text((25, 200), "INVOICE 90210 - COPY DETECT", fill=(20, 20, 20))
    for x in range(30, 310, 20):
        draw.line([(x, 210), (x + 8, 245)], fill=(40, 40, 90), width=2)
    return np.asarray(image, dtype=np.uint8)


def _resized_document() -> np.ndarray:
    original = _textured_document()
    return cv2.resize(
        original,
        (int(original.shape[1] * 1.5), int(original.shape[0] * 1.5)),
        interpolation=cv2.INTER_LINEAR,
    )


def _overlaps(bbox: list[int], other: tuple[int, int, int, int]) -> bool:
    x, y, w, h = bbox
    ox, oy, ow, oh = other
    return min(x + w, ox + ow) > max(x, ox) and min(y + h, oy + oh) > max(y, oy)


def test_resampling_detector_reports_em_periodic_blocks_and_regions() -> None:
    rgb = _resized_document()

    result = ResamplingDetector().analyze(rgb)

    assert result.method == "resampling"
    assert result.applicable is True
    assert result.applicability_reason_fa is None
    assert result.score == 0.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert result.heatmap.dtype == np.float32
    assert float(result.heatmap.max()) == 0.0
    assert result.limitations_fa
    assert "Resampling" in result.limitations_fa
    metrics = result.raw_metrics
    assert metrics["method"] == "alternating_neighbors_em"
    assert metrics["block_size"] == 32
    assert metrics["scales"] == [1, 2]
    assert metrics["em_iterations"] == 12
    assert metrics["directions"] == [
        "horizontal",
        "vertical",
        "diagonal",
        "anti_diagonal",
    ]
    assert metrics["median_block_std"] >= 1.5
    assert set(metrics["probability_map_summary"]) == {*_STAT_KEYS, "max"}
    assert len(metrics["configs"]) == 8
    for config in metrics["configs"]:
        assert config["direction"] in metrics["directions"]
        assert config["scale"] in {1, 2}
        em = config["em"]
        assert set(em) == {"pi", "mu", "sigma", "iterations", "converged"}
        assert 0.02 <= em["pi"] <= 0.98
        assert em["mu"][0] <= em["mu"][1]
        assert em["sigma"][0] > 0.0 and em["sigma"][1] > 0.0
        assert set(config["probability_stats"]) == _STAT_KEYS
    assert metrics["blocks_total"] >= metrics["blocks_analyzed"] > 0
    assert metrics["blocks_low_detail"] > 0
    assert metrics["thresholds"]["min_block_probability"] == 0.6
    blocks = metrics["periodic_blocks"]
    assert blocks
    for block in blocks:
        assert set(block) == {
            "bbox",
            "direction",
            "scale",
            "mean_probability",
            "peak_ratio",
            "peak_energy_ratio",
            "dominant_period_px",
            "quality",
            "quality_label",
        }
        assert block["quality_label"] in {"high", "medium", "low"}
        assert block["mean_probability"] >= 0.6
        assert block["peak_ratio"] >= 11.0
        assert block["peak_energy_ratio"] >= 0.042
    assert any(1.8 <= block["dominant_period_px"] <= 4.5 for block in blocks)
    regions = metrics["regions"]
    assert regions
    for region in regions:
        assert set(region) == {
            "bbox",
            "block_count",
            "direction",
            "scale",
            "mean_probability",
            "max_peak_ratio",
            "max_peak_energy_ratio",
            "dominant_period_px",
            "quality",
            "quality_label",
        }
        x, y, w, h = region["bbox"]
        assert x >= 0 and y >= 0 and x + w <= rgb.shape[1] and y + h <= rgb.shape[0]
        assert region["block_count"] >= 1
        assert 0.0 <= region["quality"] <= 1.0


def test_resampling_clean_flat_digital_and_small_images() -> None:
    original = ResamplingDetector().analyze(_textured_document())
    assert original.applicable is True
    assert original.raw_metrics["periodic_blocks"] == []
    assert original.raw_metrics["regions"] == []

    flat = ResamplingDetector().analyze(np.full((96, 96, 3), 250, dtype=np.uint8))
    assert flat.applicable is False
    assert flat.applicability_reason_fa
    assert flat.raw_metrics["periodic_blocks"] == []
    assert flat.score == 0.0
    assert float(flat.heatmap.max()) == 0.0

    invoice = Image.new("RGB", (400, 300), "white")
    draw = ImageDraw.Draw(invoice)
    draw.line([(20, 30), (380, 30)], fill=(20, 20, 20), width=3)
    draw.line([(20, 80), (250, 80)], fill=(20, 20, 20), width=3)
    draw.line([(20, 130), (300, 130)], fill=(20, 20, 20), width=3)
    digital = ResamplingDetector().analyze(np.asarray(invoice, dtype=np.uint8))
    assert digital.applicable is False
    assert digital.applicability_reason_fa
    assert digital.raw_metrics["median_block_std"] == 0.0
    assert "دیجیتال" in digital.applicability_reason_fa

    small = ResamplingDetector().analyze(np.zeros((32, 32, 3), dtype=np.uint8))
    assert small.applicable is False
    assert small.applicability_reason_fa
    assert small.raw_metrics["configs"] == []


def test_resampling_detector_pasted_resampled_patch_is_localized() -> None:
    original = _textured_document()
    base = _textured_document(height=340, width=460, seed=3)
    patch = original[20:100, 15:140]
    upscaled = cv2.resize(
        patch,
        (int(patch.shape[1] * 1.5), int(patch.shape[0] * 1.5)),
        interpolation=cv2.INTER_LINEAR,
    )
    pasted = base.copy()
    pasted[170 : 170 + upscaled.shape[0], 220 : 220 + upscaled.shape[1]] = upscaled
    target_rect = (220, 170, upscaled.shape[1], upscaled.shape[0])

    base_result = ResamplingDetector().analyze(base)
    pasted_result = ResamplingDetector().analyze(pasted)

    assert base_result.applicable is True
    assert base_result.raw_metrics["periodic_blocks"] == []
    assert pasted_result.applicable is True
    blocks = pasted_result.raw_metrics["periodic_blocks"]
    assert blocks
    assert any(_overlaps(block["bbox"], target_rect) for block in blocks)
    assert pasted_result.raw_metrics["regions"]


def test_resampling_detector_is_deterministic_and_validates_inputs() -> None:
    rgb = _resized_document()
    detector = ResamplingDetector()

    first = detector.analyze(rgb)
    second = detector.analyze(rgb)

    assert first.raw_metrics == second.raw_metrics
    assert np.array_equal(first.heatmap, second.heatmap)
    custom = ResamplingDetector(block_size=16, scales=(1,), em_iterations=4).analyze(
        rgb
    )
    assert custom.method == "resampling"
    assert custom.raw_metrics["block_size"] == 16
    assert custom.raw_metrics["scales"] == [1]
    for kwargs in (
        {"block_size": 8},
        {"block_size": True},
        {"em_iterations": 0},
        {"em_iterations": False},
        {"scales": []},
        {"scales": (0,)},
        {"scales": (5,)},
        {"scales": ("1",)},
    ):
        with pytest.raises(ValueError):
            ResamplingDetector(**kwargs)  # type: ignore[arg-type]
    for bad_rgb in (
        np.zeros((16, 16), dtype=np.uint8),
        np.zeros((16, 16, 3), dtype=np.float32),
        np.zeros((16, 16, 4), dtype=np.uint8),
        np.zeros((0, 16, 3), dtype=np.uint8),
    ):
        with pytest.raises(ValueError):
            ResamplingDetector().analyze(bad_rgb)
