"""Safe image loading (JPEG/PNG only) and perceptual hashing (pHash)."""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from fraudguard.config import Settings
from fraudguard.schemas import ImageInfo

ALLOWED_FORMATS = frozenset({"JPEG", "PNG"})
_PHASH_RE = re.compile(r"^[0-9a-f]{16}$")


class UnreadableImageError(ValueError):
    """Raised when the input cannot be decoded or is not an allowed JPEG/PNG image."""


def load_image(source: Path | bytes, settings: Settings) -> tuple[ImageInfo, np.ndarray]:
    """Decode a JPEG/PNG into RGB uint8 array plus its metadata.

    Applies EXIF orientation so pixels match what a human sees.
    """
    raw = source.read_bytes() if isinstance(source, Path) else bytes(source)
    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise UnreadableImageError(f"unsupported image format: {fmt or 'unknown'}")
            if img.width * img.height > settings.max_image_pixels:
                raise UnreadableImageError(
                    f"image has {img.width * img.height} pixels, "
                    f"limit is {settings.max_image_pixels}"
                )
            img.load()
            rgb_img = ImageOps.exif_transpose(img).convert("RGB")
            width, height = rgb_img.size
            rgb = np.array(rgb_img, dtype=np.uint8)
    except UnreadableImageError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise UnreadableImageError(f"cannot decode image: {exc}") from exc

    info = ImageInfo(
        width=width,
        height=height,
        mode="RGB",
        format=fmt,
        sha256=hashlib.sha256(raw).hexdigest(),
        pixel_count=width * height,
    )
    return info, rgb


def compute_phash(rgb: np.ndarray) -> str:
    """64-bit perceptual hash as 16 lowercase hex chars (DCT 32x32, low 8x8 block)."""
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")

    gray = Image.fromarray(rgb, mode="RGB").convert("L").resize((32, 32), Image.Resampling.LANCZOS)
    coeffs = cv2.dct(np.asarray(gray, dtype=np.float64))
    low = coeffs[:8, :8].flatten()
    # Median over AC coefficients only (DC is always the largest and carries no structure).
    median = float(np.median(low[1:]))
    bits = low >= median
    return np.packbits(bits).tobytes().hex()


def validate_phash(phash_hex: str) -> None:
    if not _PHASH_RE.match(phash_hex):
        raise ValueError("pHash values must be 16 lowercase hex chars")


def hamming_distance(a: str, b: str) -> int:
    """Number of differing bits between two 16-char hex pHash values."""
    validate_phash(a)
    validate_phash(b)
    return (int(a, 16) ^ int(b, 16)).bit_count()
