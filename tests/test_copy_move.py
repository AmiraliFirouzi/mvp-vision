"""Tests for auxiliary Copy-Move detector (SIFT/FLANN/RANSAC, ADR-074, stage 4.5)."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.pixel.copy_move import (
    _NATURAL_REPETITION_TYPES,
    _REGION_TYPE_LABELS_FA,
    CopyMoveDetector,
    _classify_region,
)

_SOURCE_PATCH = (15, 15, 135, 75)
_TARGET_PATCH = (190, 150, 135, 75)


def _textured_document() -> np.ndarray:
    rng = np.random.default_rng(4)
    height, width = 260, 340
    base = (235 + rng.normal(0, 4, size=(height, width, 3))).clip(0, 255).astype(
        np.uint8
    )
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
    return np.asarray(image, dtype=np.uint8)


def _copied_document() -> np.ndarray:
    base = _textured_document()
    copied = base.copy()
    copied[150:225, 190:325] = base[15:90, 15:150]
    return copied


def _overlaps(bbox: list[int], other: tuple[int, int, int, int]) -> bool:
    x, y, w, h = bbox
    ox, oy, ow, oh = other
    return min(x + w, ox + ow) > max(x, ox) and min(y + h, oy + oh) > max(y, oy)


def test_copy_move_detects_copied_textured_patch() -> None:
    rgb = _copied_document()

    result = CopyMoveDetector().analyze(rgb)

    assert result.method == "copy_move"
    assert result.applicable is True
    assert result.applicability_reason_fa is None
    assert result.score == 0.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert result.heatmap.dtype == np.float32
    assert float(result.heatmap.max()) == 0.0
    assert result.limitations_fa
    metrics = result.raw_metrics
    assert metrics["method"] == "sift_flann_ransac"
    assert metrics["feature_detector"] == "sift"
    assert metrics["keypoints"] >= 20
    assert metrics["matches_after_near_filter"] >= 8
    clusters = metrics["suspicious_clusters"]
    assert len(clusters) == 1
    cluster = clusters[0]
    assert cluster["natural_repetition"] is False
    assert cluster["inlier_count"] >= 20
    assert cluster["match_count"] >= cluster["inlier_count"]
    assert _overlaps(cluster["source_bbox"], _SOURCE_PATCH)
    assert _overlaps(cluster["target_bbox"], _TARGET_PATCH)
    assert cluster["translation"] == pytest.approx([175.0, 135.0], abs=12.0)
    similarity = cluster["patch_similarity"]
    assert set(similarity) == {"edge_f1", "mae", "ncc"}
    assert similarity["edge_f1"] >= 0.9
    assert similarity["ncc"] >= 0.85
    assert similarity["mae"] <= 18.0
    assert cluster["source_region_type"] in _REGION_TYPE_LABELS_FA
    assert cluster["target_region_type"] in _REGION_TYPE_LABELS_FA
    assert cluster["source_region_type_fa"]
    assert cluster["target_region_type_fa"]
    assert set(metrics["rejected_counts"]) == {
        "too_few_matches",
        "too_few_inliers",
        "implausible_transform",
        "small_or_collinear",
        "natural_repetition",
        "weak_patch_similarity",
        "near_or_self",
    }


def test_copy_move_clean_document_has_no_suspicious_cluster() -> None:
    result = CopyMoveDetector().analyze(_textured_document())

    metrics = result.raw_metrics
    assert result.applicable is True
    assert metrics["suspicious_clusters"] == []
    assert metrics["keypoints"] >= 20
    assert metrics["rejected_counts"]["near_or_self"] >= 0
    assert result.score == 0.0


def test_copy_move_flat_image_not_applicable() -> None:
    rgb = np.full((64, 64, 3), 255, dtype=np.uint8)

    result = CopyMoveDetector().analyze(rgb)

    assert result.applicable is False
    assert result.applicability_reason_fa
    assert result.score == 0.0
    assert float(result.heatmap.max()) == 0.0
    metrics = result.raw_metrics
    assert metrics["keypoints"] < 20
    assert metrics["suspicious_clusters"] == []
    assert metrics["rejected_clusters"] == []


def test_copy_move_region_types_cover_colored_table_and_flat_regions() -> None:
    colored = np.zeros((32, 32, 3), dtype=np.uint8)
    colored[:, :] = (20, 40, 220)
    assert _classify_region(colored, [0, 0, 32, 32]) == "colored_stamp_or_logo"

    line_image = Image.new("RGB", (120, 48), "white")
    draw = ImageDraw.Draw(line_image)
    draw.line([(5, 24), (115, 24)], fill=(20, 20, 20), width=3)
    line_rgb = np.asarray(line_image, dtype=np.uint8)
    assert _classify_region(line_rgb, [0, 0, 120, 48]) == "table_line_or_grid"

    flat = np.full((32, 32, 3), 250, dtype=np.uint8)
    assert _classify_region(flat, [0, 0, 32, 32]) == "flat_or_low_detail"
    assert "table_line_or_grid" in _NATURAL_REPETITION_TYPES
    assert "flat_or_low_detail" in _NATURAL_REPETITION_TYPES
    assert set(_REGION_TYPE_LABELS_FA) == {
        "colored_stamp_or_logo",
        "table_line_or_grid",
        "flat_or_low_detail",
        "text_like_ink",
        "textured_background",
    }


def test_copy_move_is_deterministic_and_validates_inputs() -> None:
    rgb = _copied_document()
    detector = CopyMoveDetector()

    first = detector.analyze(rgb)
    second = detector.analyze(rgb)

    assert first.raw_metrics == second.raw_metrics
    assert np.array_equal(first.heatmap, second.heatmap)
    custom = CopyMoveDetector(max_features=20)
    assert custom.analyze(rgb).method == "copy_move"
    for max_features in (19, 0, True, "100"):
        with pytest.raises(ValueError):
            CopyMoveDetector(max_features=max_features)  # type: ignore[arg-type]
    for bad_rgb in (
        np.zeros((16, 16), dtype=np.uint8),
        np.zeros((16, 16, 3), dtype=np.float32),
        np.zeros((16, 16, 4), dtype=np.uint8),
        np.zeros((0, 16, 3), dtype=np.uint8),
    ):
        with pytest.raises(ValueError):
            CopyMoveDetector().analyze(bad_rgb)
