"""Tests for auxiliary ink-color channel analysis detector (ADR-072, stage 4.4)."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.pixel.color import ColorChannelDetector

_STATS_KEYS = {"median", "mad", "p95"}
_FEATURES = {
    "r_minus_g",
    "g_minus_b",
    "r_minus_b",
    "y",
    "cb",
    "cr",
    "delta_r",
    "delta_g",
    "delta_b",
    "delta_y",
    "delta_cb",
    "delta_cr",
}
_REFERENCE_FEATURES = {
    "r_minus_g",
    "g_minus_b",
    "r_minus_b",
    "delta_y",
    "delta_cb",
    "delta_cr",
}


def _document(row_color: tuple[int, int, int] | None = None) -> np.ndarray:
    image = Image.new("RGB", (160, 128), "white")
    draw = ImageDraw.Draw(image)
    for index in range(4):
        y = 12 + index * 28
        color = row_color if index == 2 and row_color is not None else (25, 25, 25)
        draw.rectangle([10, y, 120, y + 5], fill=color)
        draw.rectangle([130, y, 150, y + 5], fill=(25, 25, 25))
    return np.asarray(image, dtype=np.uint8)


def test_color_channel_detector_reports_rgb_ycbcr_stats_and_correlations() -> None:
    rgb = _document()

    result = ColorChannelDetector().analyze(rgb)

    assert result.method == "color_channels"
    assert result.applicable is True
    assert result.applicability_reason_fa is None
    assert result.score == 0.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert result.heatmap.dtype == np.float32
    assert float(result.heatmap.max()) == 0.0
    assert result.limitations_fa
    assert "مهر" in result.limitations_fa
    metrics = result.raw_metrics
    assert metrics["method"] == "ink_local_background_color"
    assert metrics["block_size"] == 32
    assert metrics["blocks_total"] == 20
    assert metrics["blocks_valid"] == 20
    assert metrics["blocks_excluded"] == {
        "low_sample": 0,
        "colored_region": 0,
        "low_ink": 0,
        "high_ink": 0,
        "insufficient_background": 0,
    }
    assert metrics["ink_pixels"] > 0
    assert set(metrics["rgb_differences"]) == {"r_minus_g", "g_minus_b", "r_minus_b"}
    assert set(metrics["ycbcr"]) == {"y", "cb", "cr"}
    assert set(metrics["ink_minus_background_abs"]) == {
        "delta_r",
        "delta_g",
        "delta_b",
        "delta_y",
        "delta_cb",
        "delta_cr",
    }
    for group in ("rgb_differences", "ycbcr", "ink_minus_background_abs"):
        for feature, stats in metrics[group].items():
            assert set(stats) == _STATS_KEYS
            assert feature in _FEATURES
            assert stats["mad"] >= 0.0
    assert metrics["ink_minus_background_abs"]["delta_y"]["median"] > 0.0
    assert set(metrics["correlations"]) == {
        "r_g",
        "g_b",
        "r_b",
        "y_cb",
        "y_cr",
        "cb_cr",
    }
    assert all(-1.0 <= value <= 1.0 for value in metrics["correlations"].values())
    assert set(metrics["reference_medians"]) == _REFERENCE_FEATURES
    assert set(metrics["region_reference_deviation"]) == _REFERENCE_FEATURES
    for stats in metrics["region_reference_deviation"].values():
        assert set(stats) == {"p50", "p95", "max"}
        assert 0.0 <= stats["p50"] <= stats["p95"] <= stats["max"]


def test_color_channel_detector_compares_colored_region_with_document_reference() -> None:
    base = ColorChannelDetector().analyze(_document())
    colored = ColorChannelDetector().analyze(_document(row_color=(20, 20, 95)))

    base_metrics = base.raw_metrics
    colored_metrics = colored.raw_metrics
    assert colored.applicable is True
    assert colored_metrics["blocks_valid"] == base_metrics["blocks_valid"] == 20
    assert colored_metrics["blocks_excluded"]["colored_region"] == 0
    assert (
        colored_metrics["region_reference_deviation"]["g_minus_b"]["max"]
        > base_metrics["region_reference_deviation"]["g_minus_b"]["max"] + 20.0
    )
    assert (
        colored_metrics["region_reference_deviation"]["r_minus_b"]["max"]
        > base_metrics["region_reference_deviation"]["r_minus_b"]["max"] + 20.0
    )
    assert (
        colored_metrics["region_reference_deviation"]["delta_cb"]["max"]
        > base_metrics["region_reference_deviation"]["delta_cb"]["max"] + 10.0
    )


def test_color_channel_detector_excludes_colored_blocks_and_handles_flat_image() -> None:
    blank = ColorChannelDetector().analyze(np.full((128, 160, 3), 255, dtype=np.uint8))
    assert blank.applicable is False
    assert blank.applicability_reason_fa
    assert blank.raw_metrics["blocks_valid"] == 0
    assert blank.raw_metrics["blocks_excluded"]["low_ink"] == 20
    assert blank.raw_metrics["ink_pixels"] == 0
    assert blank.raw_metrics["correlations"]["r_g"] == 0.0

    colored_paper = Image.new("RGB", (160, 128), (245, 235, 180))
    draw = ImageDraw.Draw(colored_paper)
    for index in range(4):
        y = 12 + index * 28
        draw.rectangle([10, y, 120, y + 5], fill=(25, 25, 25))
    colored_paper_result = ColorChannelDetector().analyze(
        np.asarray(colored_paper, dtype=np.uint8)
    )
    assert colored_paper_result.applicable is False
    assert colored_paper_result.applicability_reason_fa
    assert colored_paper_result.raw_metrics["blocks_valid"] == 0
    assert colored_paper_result.raw_metrics["blocks_excluded"]["colored_region"] == 20

    stamped = _document()
    stamped_image = Image.fromarray(stamped)
    ImageDraw.Draw(stamped_image).rectangle([34, 34, 62, 62], fill=(20, 40, 230))
    stamped_result = ColorChannelDetector().analyze(
        np.asarray(stamped_image, dtype=np.uint8)
    )
    assert stamped_result.applicable is True
    assert stamped_result.raw_metrics["blocks_excluded"]["colored_region"] >= 1
    assert stamped_result.raw_metrics["blocks_valid"] >= 2


def test_color_channel_detector_uses_local_background_under_illumination_gradient() -> None:
    width, height = 160, 128
    row = np.linspace(140, 250, width)
    gradient = np.zeros((height, width, 3), dtype=np.uint8)
    for channel in range(3):
        gradient[:, :, channel] = row[None, :].astype(np.uint8)
    image = Image.fromarray(gradient)
    draw = ImageDraw.Draw(image)
    for index in range(4):
        y = 12 + index * 28
        draw.rectangle([10, y, 120, y + 5], fill=(30, 30, 30))
        draw.rectangle([130, y, 150, y + 5], fill=(30, 30, 30))

    result = ColorChannelDetector().analyze(np.asarray(image, dtype=np.uint8))

    assert result.applicable is True
    metrics = result.raw_metrics
    assert metrics["blocks_valid"] == 20
    deltas = metrics["ink_minus_background_abs"]
    assert deltas["delta_y"]["median"] > 100.0
    assert deltas["delta_cb"]["p95"] < 10.0
    assert deltas["delta_cr"]["p95"] < 10.0
    assert metrics["rgb_differences"]["r_minus_g"]["median"] == 0.0
    assert metrics["region_reference_deviation"]["delta_cb"]["max"] < 10.0
    assert metrics["region_reference_deviation"]["delta_cr"]["max"] < 10.0


def test_color_channel_detector_is_deterministic_and_validates_inputs() -> None:
    rgb = _document(row_color=(20, 20, 95))
    detector = ColorChannelDetector()

    first = detector.analyze(rgb)
    second = detector.analyze(rgb)

    assert first.raw_metrics == second.raw_metrics
    assert np.array_equal(first.heatmap, second.heatmap)
    custom = ColorChannelDetector(block_size=16).analyze(_document())
    assert custom.applicable is True
    assert custom.raw_metrics["block_size"] == 16
    assert custom.raw_metrics["blocks_total"] == 8 * 10
    for block_size in (8, 15, True, "32"):
        with pytest.raises(ValueError):
            ColorChannelDetector(block_size=block_size)  # type: ignore[arg-type]
    for bad_rgb in (
        np.zeros((16, 16), dtype=np.uint8),
        np.zeros((16, 16, 3), dtype=np.float32),
        np.zeros((16, 16, 4), dtype=np.uint8),
        np.zeros((0, 16, 3), dtype=np.uint8),
    ):
        with pytest.raises(ValueError):
            ColorChannelDetector().analyze(bad_rgb)
