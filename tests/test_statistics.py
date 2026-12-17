"""Tests for auxiliary local residual statistics detector (ADR-071, stage 4.3)."""

from __future__ import annotations

import numpy as np
import pytest

from fraudguard.pixel.statistics import LocalResidualStatisticsDetector

_FEATURE_KEYS = {"mean", "std", "p50", "p95", "min", "max"}


def _noisy_paper(
    height: int = 96,
    width: int = 128,
    *,
    seed: int = 7,
    sigma: float = 4.0,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    background = 200 + 8 * np.sin(xx / 30.0) + 5 * np.cos(yy / 25.0)
    base = np.stack([background, background, background], axis=2)
    noisy = base + rng.normal(0.0, sigma, size=(height, width, 3))
    return noisy.clip(0, 255).astype(np.uint8)


def test_residual_statistics_detector_reports_local_shape_features() -> None:
    rgb = _noisy_paper()

    result = LocalResidualStatisticsDetector().analyze(rgb)

    assert result.method == "residual_stats"
    assert result.applicable is True
    assert result.applicability_reason_fa is None
    assert result.score == 0.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert result.heatmap.dtype == np.float32
    assert float(result.heatmap.max()) == 0.0
    assert result.limitations_fa
    metrics = result.raw_metrics
    assert metrics["residual_method"] == "gaussian_highpass"
    assert metrics["residual_sigma"] == 1.2
    assert metrics["block_size"] == 32
    assert metrics["kurtosis_type"] == "excess_fisher"
    assert metrics["blocks_total"] == 12
    assert metrics["blocks_valid"] == 12
    assert metrics["blocks_excluded_low_sample"] == 0
    assert metrics["blocks_excluded_flat"] == 0
    assert metrics["blocks_excluded_high_gradient"] == 0
    assert metrics["valid_sample_count"] == 12 * 32 * 32
    assert metrics["gradient"]["factor"] == 3.0
    assert metrics["gradient"]["abs_min"] == 40.0
    for feature in ("kurtosis", "skewness", "variance"):
        stats = metrics[feature]
        assert set(stats) == _FEATURE_KEYS
        assert stats["min"] <= stats["p50"] <= stats["p95"] <= stats["max"]
        assert stats["std"] >= 0.0
    assert metrics["variance"]["p50"] > 0.0
    assert abs(metrics["kurtosis"]["p50"]) < 1.0
    assert abs(metrics["skewness"]["p50"]) < 1.0


def test_residual_statistics_detector_is_deterministic() -> None:
    rgb = _noisy_paper(seed=11)
    detector = LocalResidualStatisticsDetector()

    first = detector.analyze(rgb)
    second = detector.analyze(rgb)

    assert first.raw_metrics == second.raw_metrics
    assert np.array_equal(first.heatmap, second.heatmap)


def test_residual_statistics_detector_flat_image_not_applicable() -> None:
    rgb = np.full((64, 64, 3), 255, dtype=np.uint8)

    result = LocalResidualStatisticsDetector().analyze(rgb)

    assert result.applicable is False
    assert result.applicability_reason_fa
    assert result.score == 0.0
    assert float(result.heatmap.max()) == 0.0
    metrics = result.raw_metrics
    assert metrics["blocks_total"] == 4
    assert metrics["blocks_valid"] == 0
    assert metrics["blocks_excluded_flat"] == 4
    assert metrics["valid_sample_count"] == 0
    for feature in ("kurtosis", "skewness", "variance"):
        assert metrics[feature] == {key: 0.0 for key in _FEATURE_KEYS}


def test_residual_statistics_detector_excludes_flat_blocks() -> None:
    rgb = np.full((96, 128, 3), 255, dtype=np.uint8)
    rgb[:, 64:] = _noisy_paper(96, 64, seed=5)

    result = LocalResidualStatisticsDetector().analyze(rgb)

    assert result.applicable is True
    metrics = result.raw_metrics
    assert metrics["blocks_total"] == 12
    assert 0 < metrics["blocks_valid"] < 12
    assert metrics["blocks_excluded_flat"] > 0
    assert metrics["valid_sample_count"] == metrics["blocks_valid"] * 32 * 32
    assert (
        metrics["blocks_valid"]
        + metrics["blocks_excluded_flat"]
        + metrics["blocks_excluded_high_gradient"]
        + metrics["blocks_excluded_low_sample"]
        == metrics["blocks_total"]
    )


def test_residual_statistics_detector_excludes_high_gradient_blocks() -> None:
    base = _noisy_paper(seed=7)
    edged = base.copy()
    checker = ((np.indices((32, 32)).sum(axis=0) // 2) % 2) * 255
    edged[0:32, 0:32, :] = checker[..., None].astype(np.uint8)

    base_result = LocalResidualStatisticsDetector().analyze(base)
    edged_result = LocalResidualStatisticsDetector().analyze(edged)

    base_metrics = base_result.raw_metrics
    edged_metrics = edged_result.raw_metrics
    assert edged_metrics["gradient"]["median_block"] == pytest.approx(
        base_metrics["gradient"]["median_block"], rel=0.1
    )
    assert edged_metrics["blocks_excluded_high_gradient"] >= 1
    assert edged_metrics["blocks_valid"] < base_metrics["blocks_valid"]
    assert edged_metrics["blocks_valid"] + edged_metrics[
        "blocks_excluded_high_gradient"
    ] == base_metrics["blocks_valid"]
    assert edged_metrics["valid_sample_count"] == edged_metrics["blocks_valid"] * 32 * 32


def test_residual_statistics_detector_reports_noisier_region_in_variance() -> None:
    base = _noisy_paper(sigma=2.0, seed=3)
    rng = np.random.default_rng(11)
    patch = rng.normal(0.0, 12.0, size=(32, 32, 3))
    tampered = base.astype(np.float32)
    tampered[32:64, 64:96] += patch
    tampered = tampered.clip(0, 255).astype(np.uint8)

    base_metrics = LocalResidualStatisticsDetector().analyze(base).raw_metrics
    tampered_metrics = LocalResidualStatisticsDetector().analyze(tampered).raw_metrics

    assert base_metrics["blocks_valid"] == tampered_metrics["blocks_valid"] == 12
    assert tampered_metrics["variance"]["max"] > 5 * base_metrics["variance"]["max"]
    assert tampered_metrics["variance"]["std"] > base_metrics["variance"]["std"]


@pytest.mark.parametrize(
    "rgb",
    [
        np.zeros((16, 16), dtype=np.uint8),
        np.zeros((16, 16, 3), dtype=np.float32),
        np.zeros((16, 16, 4), dtype=np.uint8),
        np.zeros((0, 16, 3), dtype=np.uint8),
    ],
)
def test_residual_statistics_detector_rejects_invalid_rgb(rgb: np.ndarray) -> None:
    with pytest.raises(ValueError):
        LocalResidualStatisticsDetector().analyze(rgb)


@pytest.mark.parametrize("block_size", [8, 15, True, "32"])
def test_residual_statistics_detector_validates_block_size(block_size: object) -> None:
    with pytest.raises(ValueError):
        LocalResidualStatisticsDetector(block_size=block_size)  # type: ignore[arg-type]


def test_residual_statistics_detector_supports_custom_block_size() -> None:
    result = LocalResidualStatisticsDetector(block_size=16).analyze(_noisy_paper())

    assert result.applicable is True
    assert result.raw_metrics["block_size"] == 16
    assert result.raw_metrics["blocks_total"] == 6 * 8
    assert result.raw_metrics["blocks_valid"] == 6 * 8
