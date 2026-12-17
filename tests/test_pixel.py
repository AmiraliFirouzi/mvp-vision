"""Tests for the pixel forensics detector contract and (later) ELA/SRM/fusion."""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.pixel.base import BasePixelForensicsDetector
from fraudguard.pixel.ela import ELADetector
from fraudguard.pixel.fusion import fuse
from fraudguard.pixel.srm import SRMDetector
from fraudguard.schemas import Hotspot, PixelForensicsResult

PATCH_X, PATCH_Y, PATCH_W, PATCH_H = 70, 40, 48, 32


def _invoice_like(width: int = 128, height: int = 96) -> np.ndarray:
    yy, xx = np.mgrid[0:height, 0:width]
    bg = 235 + 12 * np.sin(xx / 40.0) + 6 * np.cos(yy / 30.0)
    img = np.stack([bg, bg, bg * 0.98], axis=2).clip(0, 255).astype(np.uint8)
    pil = Image.fromarray(img)
    draw = ImageDraw.Draw(pil)
    for i in range(6):
        y = 14 + i * 12
        draw.rectangle([12, y, 70 + (i % 3) * 12, y + 4], fill=(60, 60, 70))
    draw.rectangle([90, 10, 118, 34], outline=(180, 40, 40), width=2)
    return np.array(pil, dtype=np.uint8)


def _jpeg_roundtrip(rgb: np.ndarray, quality: int = 90) -> np.ndarray:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    with Image.open(buffer) as img:
        return np.array(img.convert("RGB"), dtype=np.uint8)


def _clean_rgb() -> np.ndarray:
    return _jpeg_roundtrip(_invoice_like(), quality=90)


def _tampered_rgb() -> np.ndarray:
    clean = _clean_rgb()
    rng = np.random.default_rng(11)
    noise = rng.integers(
        0, 255, size=(PATCH_H, PATCH_W, 3), dtype=np.uint8
    )
    tampered = clean.copy()
    tampered[PATCH_Y : PATCH_Y + PATCH_H, PATCH_X : PATCH_X + PATCH_W] = noise
    return tampered


def test_base_detector_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        BasePixelForensicsDetector()


def test_subclass_without_analyze_stays_abstract() -> None:
    class IncompleteDetector(BasePixelForensicsDetector):
        name = "incomplete"

    with pytest.raises(TypeError):
        IncompleteDetector()


def test_concrete_detector_returns_pixel_result() -> None:
    class DummyDetector(BasePixelForensicsDetector):
        name = "dummy"

        def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
            height, width = rgb.shape[:2]
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=np.zeros((height, width), dtype=np.float32),
            )

    rgb = np.zeros((24, 32, 3), dtype=np.uint8)
    detector = DummyDetector()

    result = detector.analyze(rgb)

    assert isinstance(detector, BasePixelForensicsDetector)
    assert isinstance(result, PixelForensicsResult)
    assert result.method == "dummy"
    assert result.score == 0.0
    assert result.heatmap.shape == (24, 32)
    assert result.heatmap.dtype == np.float32


def test_ela_returns_valid_heatmap() -> None:
    rgb = _clean_rgb()

    result = ELADetector().analyze(rgb)

    assert result.method == "ela"
    assert 0.0 <= result.score <= 100.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert result.heatmap.dtype == np.float32
    assert float(result.heatmap.min()) >= 0.0
    assert float(result.heatmap.max()) <= 1.0


def test_ela_tampered_patch_scores_higher_than_clean() -> None:
    clean_result = ELADetector().analyze(_clean_rgb())
    tampered_result = ELADetector().analyze(_tampered_rgb())

    patch = (slice(PATCH_Y, PATCH_Y + PATCH_H), slice(PATCH_X, PATCH_X + PATCH_W))
    untouched = (slice(0, 96), slice(0, 60))
    tampered_heat = tampered_result.heatmap

    assert float(tampered_heat[patch].mean()) > float(clean_result.heatmap[patch].mean())
    assert float(tampered_heat[patch].mean()) > float(tampered_heat[untouched].mean())
    assert tampered_result.score > clean_result.score
    assert tampered_result.score > 60.0


def test_ela_is_deterministic() -> None:
    rgb = _tampered_rgb()
    detector = ELADetector()

    first = detector.analyze(rgb)
    second = detector.analyze(rgb)

    assert first.score == second.score
    assert np.array_equal(first.heatmap, second.heatmap)


def test_ela_flat_image_scores_zero() -> None:
    rgb = np.full((48, 64, 3), 128, dtype=np.uint8)

    result = ELADetector().analyze(rgb)

    assert result.score == 0.0
    assert float(result.heatmap.max()) == 0.0


@pytest.mark.parametrize(
    "rgb",
    [
        np.zeros((16, 16), dtype=np.uint8),
        np.zeros((16, 16, 3), dtype=np.float32),
        np.zeros((16, 16, 4), dtype=np.uint8),
        np.zeros((0, 16, 3), dtype=np.uint8),
    ],
)
def test_ela_rejects_invalid_rgb(rgb: np.ndarray) -> None:
    with pytest.raises(ValueError):
        ELADetector().analyze(rgb)


def test_srm_returns_valid_heatmap() -> None:
    rgb = _clean_rgb()

    result = SRMDetector().analyze(rgb)

    assert result.method == "srm"
    assert 0.0 <= result.score <= 100.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert result.heatmap.dtype == np.float32
    assert float(result.heatmap.min()) >= 0.0
    assert float(result.heatmap.max()) <= 1.0


def test_srm_tampered_patch_scores_higher_than_clean() -> None:
    clean_result = SRMDetector().analyze(_clean_rgb())
    tampered_result = SRMDetector().analyze(_tampered_rgb())

    patch = (slice(PATCH_Y, PATCH_Y + PATCH_H), slice(PATCH_X, PATCH_X + PATCH_W))
    untouched = (slice(0, 96), slice(0, 60))
    tampered_heat = tampered_result.heatmap

    assert float(tampered_heat[patch].mean()) > float(clean_result.heatmap[patch].mean())
    assert float(tampered_heat[patch].mean()) > float(tampered_heat[untouched].mean())
    assert tampered_result.score > clean_result.score
    assert tampered_result.score > 60.0


def test_srm_is_deterministic() -> None:
    rgb = _tampered_rgb()
    detector = SRMDetector()

    first = detector.analyze(rgb)
    second = detector.analyze(rgb)

    assert first.score == second.score
    assert np.array_equal(first.heatmap, second.heatmap)


def test_srm_flat_image_scores_zero() -> None:
    rgb = np.full((48, 64, 3), 128, dtype=np.uint8)

    result = SRMDetector().analyze(rgb)

    assert result.score == 0.0
    assert float(result.heatmap.max()) == 0.0


@pytest.mark.parametrize(
    "rgb",
    [
        np.zeros((16, 16), dtype=np.uint8),
        np.zeros((16, 16, 3), dtype=np.float32),
        np.zeros((16, 16, 4), dtype=np.uint8),
        np.zeros((0, 16, 3), dtype=np.uint8),
    ],
)
def test_srm_rejects_invalid_rgb(rgb: np.ndarray) -> None:
    with pytest.raises(ValueError):
        SRMDetector().analyze(rgb)


def _blank_map(height: int = 96, width: int = 128) -> np.ndarray:
    return np.zeros((height, width), dtype=np.float32)


def _result(method: str, heatmap: np.ndarray) -> PixelForensicsResult:
    return PixelForensicsResult(method=method, score=0.0, heatmap=heatmap)


def test_fuse_two_peaks_returns_sorted_hotspots() -> None:
    ela = _blank_map()
    srm = _blank_map()
    ela[10:20, 12:24] = 0.9
    ela[60:72, 90:104] = 0.8

    heat, hotspots, pixel_risk = fuse(_result("ela", ela), _result("srm", srm))

    assert heat.shape == (96, 128)
    assert heat.dtype == np.float32
    assert float(heat.min()) >= 0.0
    assert float(heat.max()) <= 1.0
    assert [(h.bbox, h.method) for h in hotspots] == [
        ((12, 10, 12, 10), "ela"),
        ((90, 60, 14, 12), "ela"),
    ]
    assert all(isinstance(h, Hotspot) for h in hotspots)
    assert hotspots[0].score == pytest.approx(54.0, abs=1e-3)
    assert hotspots[1].score == pytest.approx(48.0, abs=1e-3)
    expected_risk = 100.0 * min(1.0, 0.5 * (hotspots[0].score / 100.0) + 0.5 * float(heat.mean()))
    assert pixel_risk == pytest.approx(expected_risk, rel=1e-6)


def test_fuse_drops_below_absolute_threshold_and_srm_only_peak() -> None:
    ela = _blank_map()
    srm = _blank_map()
    # SRM alone contributes at most 0.4 to fused heat; below the 0.45 absolute gate.
    srm[20:40, 30:50] = 1.0
    # ELA peak below the gate: 0.6 * 0.7 = 0.42.
    ela[70:80, 80:92] = 0.7

    heat, hotspots, pixel_risk = fuse(_result("ela", ela), _result("srm", srm))

    assert float(heat.max()) == pytest.approx(0.42, abs=1e-5)
    assert hotspots == []
    assert pixel_risk == 0.0


def test_fuse_marks_fusion_when_detectors_agree() -> None:
    ela = _blank_map()
    srm = _blank_map()
    ela[20:32, 30:44] = 0.9
    srm[20:32, 30:44] = 0.9

    heat, hotspots, _ = fuse(_result("ela", ela), _result("srm", srm))

    assert heat[20:32, 30:44].min() == pytest.approx(0.9, abs=1e-5)
    assert len(hotspots) == 1
    hotspot = hotspots[0]
    assert hotspot.bbox == (30, 20, 14, 12)
    assert hotspot.method == "fusion"
    assert hotspot.score == pytest.approx(90.0, abs=1e-3)


def test_fuse_caps_hotspots_at_three() -> None:
    ela = _blank_map()
    srm = _blank_map()
    for index, value in enumerate([0.8, 0.84, 0.88, 0.92, 0.96, 1.0]):
        x = 16 + index * 16
        ela[20:28, x : x + 8] = value

    _, hotspots, _ = fuse(_result("ela", ela), _result("srm", srm))

    assert len(hotspots) == 3
    assert [h.score for h in hotspots] == pytest.approx([60, 57.6, 55.2], abs=1e-2)
    assert [h.bbox for h in hotspots] == [
        (16 + index * 16, 20, 8, 8) for index in [5, 4, 3]
    ]


def test_fuse_nms_suppresses_overlapping_lower_score() -> None:
    ela = _blank_map(120, 160)
    srm = _blank_map(120, 160)
    # Thin frame (heat 0.48) around a denser inner block (heat 0.6): two
    # disjoint components whose bounding boxes overlap with IoU = 240/660 > 0.3.
    ela[20:42, 20:50] = 0.8
    ela[22:40, 22:48] = 0.0
    ela[25:37, 25:45] = 1.0

    _, hotspots, _ = fuse(_result("ela", ela), _result("srm", srm))

    assert [h.bbox for h in hotspots] == [(25, 25, 20, 12)]
    assert hotspots[0].method == "ela"
    assert hotspots[0].score == pytest.approx(60.0, abs=1e-3)


def test_fuse_recompressed_tampered_patch_still_produces_hotspot() -> None:
    tampered = _jpeg_roundtrip(_tampered_rgb(), quality=90)
    ela = ELADetector().analyze(tampered)
    srm = SRMDetector().analyze(tampered)

    _, hotspots, pixel_risk = fuse(ela, srm)

    assert hotspots
    hotspot = hotspots[0]
    hx, hy, hw, hh = hotspot.bbox
    assert min(hx + hw, PATCH_X + PATCH_W) > max(hx, PATCH_X)
    assert min(hy + hh, PATCH_Y + PATCH_H) > max(hy, PATCH_Y)
    assert hotspot.score >= 40.0
    assert hotspot.method == "srm"
    assert pixel_risk > 0.0


def test_fuse_ignores_tiny_components() -> None:
    ela = _blank_map(128, 128)
    srm = _blank_map(128, 128)
    ela[40:44, 40:44] = 0.9

    heat, hotspots, pixel_risk = fuse(_result("ela", ela), _result("srm", srm))

    assert float(heat.max()) > 0.5
    assert hotspots == []
    assert pixel_risk == 0.0


def test_fuse_zero_heatmaps_return_no_hotspots() -> None:
    heat, hotspots, pixel_risk = fuse(
        _result("ela", _blank_map()), _result("srm", _blank_map())
    )

    assert float(heat.max()) == 0.0
    assert hotspots == []
    assert pixel_risk == 0.0


def test_fuse_rejects_shape_mismatch() -> None:
    ela = _result("ela", _blank_map(8, 8))
    srm = _result("srm", _blank_map(8, 10))

    with pytest.raises(ValueError):
        fuse(ela, srm)
