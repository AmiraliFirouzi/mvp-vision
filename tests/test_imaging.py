"""Tests for imaging.py: safe image loading and pHash. Images are generated on the fly."""

import hashlib
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fraudguard.config import Settings
from fraudguard.imaging import (
    UnreadableImageError,
    compute_phash,
    hamming_distance,
    load_image,
)


def _pattern_rgb(width: int = 64, height: int = 48) -> np.ndarray:
    x = np.linspace(0, 255, width, dtype=np.uint8)
    y = np.linspace(0, 255, height, dtype=np.uint8)
    r = np.tile(x, (height, 1))
    g = np.tile(y[:, None], (1, width))
    b = np.full((height, width), 128, dtype=np.uint8)
    b[height // 4 : height // 2, width // 4 : width // 2] = 240
    return np.dstack([r, g, b])


def _save(tmp_path: Path, name: str, img: Image.Image, **kwargs: object) -> Path:
    path = tmp_path / name
    img.save(path, **kwargs)
    return path


def test_load_jpeg_returns_info_and_rgb(tmp_path: Path) -> None:
    img = Image.fromarray(_pattern_rgb())
    path = _save(tmp_path, "pattern.jpg", img, quality=92)

    info, rgb = load_image(path, Settings())

    assert info.format == "JPEG"
    assert (info.width, info.height) == (64, 48)
    assert info.mode == "RGB"
    assert info.pixel_count == 64 * 48
    assert info.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert rgb.shape == (48, 64, 3)
    assert rgb.dtype == np.uint8
    assert info.model_dump_json()  # serializable contract


def test_load_png_from_bytes(tmp_path: Path) -> None:
    path = _save(tmp_path, "pattern.png", Image.fromarray(_pattern_rgb()))

    info, rgb = load_image(path.read_bytes(), Settings())

    assert info.format == "PNG"
    assert rgb.shape == (48, 64, 3)


def test_load_rgba_png_is_converted_to_rgb(tmp_path: Path) -> None:
    path = _save(tmp_path, "rgba.png", Image.fromarray(_pattern_rgb()).convert("RGBA"))

    info, rgb = load_image(path, Settings())

    assert info.mode == "RGB"
    assert rgb.shape == (48, 64, 3)


def test_exif_orientation_is_applied(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 CW on display
    path = _save(tmp_path, "rotated.jpg", Image.fromarray(_pattern_rgb()), exif=exif, quality=92)

    info, rgb = load_image(path, Settings())

    assert (info.width, info.height) == (48, 64)
    assert rgb.shape == (64, 48, 3)


def test_corrupt_bytes_raise_unreadable(tmp_path: Path) -> None:
    with pytest.raises(UnreadableImageError):
        load_image(b"definitely not an image", Settings())


def test_unsupported_format_raises(tmp_path: Path) -> None:
    path = _save(tmp_path, "bitmap.bmp", Image.fromarray(_pattern_rgb()))

    with pytest.raises(UnreadableImageError):
        load_image(path, Settings())


def test_too_many_pixels_raises(tmp_path: Path) -> None:
    path = _save(tmp_path, "big.png", Image.fromarray(_pattern_rgb()))
    settings = Settings(max_image_pixels=1000)

    with pytest.raises(UnreadableImageError):
        load_image(path, settings)


def test_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_image(tmp_path / "missing.jpg", Settings())


def test_phash_is_16_hex_chars_and_deterministic() -> None:
    rgb = _pattern_rgb()

    first = compute_phash(rgb)
    second = compute_phash(rgb)

    assert len(first) == 16
    assert all(c in "0123456789abcdef" for c in first)
    assert first == second


def test_phash_survives_jpeg_recompression() -> None:
    rgb = _pattern_rgb()
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="JPEG", quality=75)
    with Image.open(buffer) as img:
        reloaded = np.array(img.convert("RGB"), dtype=np.uint8)

    assert hamming_distance(compute_phash(rgb), compute_phash(reloaded)) <= 8


def test_phash_distinguishes_different_images() -> None:
    pattern = _pattern_rgb()
    inverted = 255 - pattern

    assert hamming_distance(compute_phash(pattern), compute_phash(inverted)) > 8


def test_compute_phash_rejects_bad_shape() -> None:
    with pytest.raises(ValueError):
        compute_phash(np.zeros((10, 10), dtype=np.uint8))


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("0000000000000000", "0000000000000000", 0),
        ("0000000000000000", "0000000000000001", 1),
        ("0000000000000000", "ffffffffffffffff", 64),
    ],
)
def test_hamming_distance_known_values(a: str, b: str, expected: int) -> None:
    assert hamming_distance(a, b) == expected


@pytest.mark.parametrize(
    ("a", "b"),
    [("xyz", "0000000000000000"), ("0000000000000000", "ABCDEF0123456789")],
)
def test_hamming_distance_rejects_invalid_hex(a: str, b: str) -> None:
    with pytest.raises(ValueError):
        hamming_distance(a, b)
