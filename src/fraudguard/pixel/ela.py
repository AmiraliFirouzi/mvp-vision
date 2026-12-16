"""Layer 2 pixel forensics: Error Level Analysis (ELA) detector."""

from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image

from fraudguard.pixel.base import BasePixelForensicsDetector
from fraudguard.schemas import PixelForensicsResult

_BLOCK_SIZE = 16
_JPEG_QUALITY = 90
_AMPLIFY = 20.0
_TAIL_SATURATION = 0.5


class ELADetector(BasePixelForensicsDetector):
    """Re-save as JPEG (quality 90), amplify the difference and pool 16x16 blocks.

    ``heatmap`` is the amplified absolute difference averaged over 16x16 blocks
    (padded to a multiple of 16, resized back to the input shape, clipped to [0, 1]).
    ``score`` is the tail excess of the coarse block map:
    ``100 * clip((p99.5 - p50) / 0.5, 0, 1)``. A uniformly noisy image has
    p99.5 close to p50 and scores low; a localized tampered region stands far
    above the median and saturates the score.
    """

    name = "ela"

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        _validate_rgb(rgb)
        recompressed = _jpeg_roundtrip(rgb, _JPEG_QUALITY)
        diff = np.abs(rgb.astype(np.float32) - recompressed.astype(np.float32)).mean(axis=2)
        amplified = np.clip(diff * _AMPLIFY, 0.0, 255.0) / 255.0
        coarse = _block_mean(amplified.astype(np.float32), _BLOCK_SIZE)
        height, width = rgb.shape[:2]
        heatmap = cv2.resize(coarse, (width, height), interpolation=cv2.INTER_LINEAR)
        heatmap = np.clip(heatmap, 0.0, 1.0).astype(np.float32)
        p50 = float(np.percentile(coarse, 50))
        p995 = float(np.percentile(coarse, 99.5))
        score = 100.0 * float(np.clip((p995 - p50) / _TAIL_SATURATION, 0.0, 1.0))
        return PixelForensicsResult(method=self.name, score=score, heatmap=heatmap)


def _validate_rgb(rgb: np.ndarray) -> None:
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")
    if rgb.shape[0] == 0 or rgb.shape[1] == 0:
        raise ValueError("rgb array must not be empty")


def _jpeg_roundtrip(rgb: np.ndarray, quality: int) -> np.ndarray:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    with Image.open(buffer) as img:
        return np.array(img.convert("RGB"), dtype=np.uint8)


def _block_mean(values: np.ndarray, block: int) -> np.ndarray:
    height, width = values.shape
    pad_h = (-height) % block
    pad_w = (-width) % block
    if pad_h or pad_w:
        values = np.pad(values, ((0, pad_h), (0, pad_w)), mode="edge")
    padded_h, padded_w = values.shape
    blocks = values.reshape(padded_h // block, block, padded_w // block, block)
    return blocks.mean(axis=(1, 3)).astype(np.float32)
