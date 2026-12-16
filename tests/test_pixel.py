"""Tests for the pixel forensics detector contract and (later) ELA/SRM/fusion."""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.pixel.base import BasePixelForensicsDetector
from fraudguard.pixel.ela import ELADetector
from fraudguard.pixel.srm import SRMDetector
from fraudguard.schemas import PixelForensicsResult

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
