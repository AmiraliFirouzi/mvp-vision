"""Layer 2 pixel forensics: Error Level Analysis (ELA) detector."""

from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image

from fraudguard.pixel.base import (
    BLOCK_SIZE,
    BasePixelForensicsDetector,
    block_mean,
    tail_score,
    validate_rgb,
)
from fraudguard.schemas import PixelForensicsResult

_JPEG_QUALITY = 90
_AMPLIFY = 20.0
LIMITATIONS_FA = (
    "ELA اختلاف فشرده‌سازی را نشان می‌دهد، نه قصد تقلب را؛ روی PNG، چاپ و اسکن مجدد، "
    "پیام‌رسان و ویرایش یکسان کل تصویر ممکن است ضعیف یا گمراه‌کننده باشد."
)


class ELADetector(BasePixelForensicsDetector):
    """Re-save as JPEG (quality 90), amplify the difference and pool 16x16 blocks.

    ``heatmap`` is the amplified absolute difference averaged over 16x16 blocks
    (padded to a multiple of 16, resized back to the input shape, clipped to [0, 1]).
    ``score`` comes from ``tail_score`` on the coarse block map: a uniformly
    noisy image keeps p99.5 close to p50 and scores low; a localized tampered
    region stands far above the median and saturates the score.
    """

    name = "ela"

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        recompressed = _jpeg_roundtrip(rgb, _JPEG_QUALITY)
        diff = np.abs(rgb.astype(np.float32) - recompressed.astype(np.float32)).mean(axis=2)
        amplified = np.clip(diff * _AMPLIFY, 0.0, 255.0) / 255.0
        coarse = block_mean(amplified.astype(np.float32), BLOCK_SIZE)
        height, width = rgb.shape[:2]
        heatmap = cv2.resize(coarse, (width, height), interpolation=cv2.INTER_LINEAR)
        heatmap = np.clip(heatmap, 0.0, 1.0).astype(np.float32)
        return PixelForensicsResult(
            method=self.name,
            score=tail_score(coarse),
            heatmap=heatmap,
            limitations_fa=LIMITATIONS_FA,
        )


def _jpeg_roundtrip(rgb: np.ndarray, quality: int) -> np.ndarray:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    with Image.open(buffer) as img:
        return np.array(img.convert("RGB"), dtype=np.uint8)
