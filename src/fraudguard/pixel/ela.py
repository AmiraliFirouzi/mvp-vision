"""Layer 2 pixel forensics: multi-quality Error Level Analysis (ELA) detector."""

from __future__ import annotations

import io
from collections.abc import Sequence
from typing import Any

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

DEFAULT_QUALITIES = (75, 85, 90, 95)
_AMPLIFY = 20.0
_PERCENTILES = (50.0, 95.0, 99.0, 99.5)
_PERCENTILE_KEYS = ("p50", "p95", "p99", "p99.5")
_CHANNEL_NAMES = ("r", "g", "b")
LIMITATIONS_FA = (
    "ELA اختلاف فشرده‌سازی را نشان می‌دهد، نه قصد تقلب را؛ روی PNG، چاپ و اسکن مجدد، "
    "پیام‌رسان و ویرایش یکسان کل تصویر ممکن است ضعیف یا گمراه‌کننده باشد."
)


def _percentile_summary(values: np.ndarray) -> dict[str, float]:
    percentiles = np.percentile(values, _PERCENTILES)
    return {
        key: round(float(value), 6)
        for key, value in zip(_PERCENTILE_KEYS, percentiles, strict=True)
    }


def _raw_channel_stats(values: np.ndarray) -> dict[str, float]:
    return {
        "mean": round(float(values.mean()), 4),
        **_percentile_summary(values),
    }


class ELADetector(BasePixelForensicsDetector):
    """Recompress as JPEG at several qualities and pool error maps in 16x16 blocks.

    For each configured quality the detector computes raw per-channel absolute
    differences (0..255) before averaging channels, then keeps independent
    channel statistics (mean and p50/p95/p99/p99.5). The averaged difference is
    amplified and pooled into a normalized coarse map; the final coarse map is
    the element-wise median of the per-quality coarse maps (robust to one noisy
    or over-amplified quality such as low-quality recompression of flat scans).
    ``heatmap`` is that final map resized back to the input shape and clipped to
    [0, 1]. ``score`` is ``tail_score`` of the final coarse map; percentiles,
    per-quality scores and channel statistics are stored in ``raw_metrics`` for
    VLM-B/evidence diagnostics.
    """

    name = "ela"

    def __init__(self, qualities: Sequence[int] | None = None) -> None:
        selected = DEFAULT_QUALITIES if qualities is None else qualities
        resolved: list[int] = []
        for quality in selected:
            if isinstance(quality, bool) or not isinstance(quality, (int, np.integer)):
                raise ValueError("JPEG quality must be an integer between 1 and 100")
            value = int(quality)
            if not 1 <= value <= 100:
                raise ValueError("JPEG quality must be an integer between 1 and 100")
            if value not in resolved:
                resolved.append(value)
        if not resolved:
            raise ValueError("at least one JPEG quality is required")
        self.qualities = tuple(resolved)

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        height, width = rgb.shape[:2]
        rgb_float = rgb.astype(np.float32)
        quality_maps: list[np.ndarray] = []
        quality_results: list[dict[str, Any]] = []
        for quality in self.qualities:
            recompressed = _jpeg_roundtrip(rgb, quality)
            raw_diff = np.abs(rgb_float - recompressed.astype(np.float32))
            channels = {
                name: _raw_channel_stats(raw_diff[..., index].astype(np.float32))
                for index, name in enumerate(_CHANNEL_NAMES)
            }
            raw_mean = raw_diff.mean(axis=2).astype(np.float32)
            amplified = np.clip(raw_mean * _AMPLIFY, 0.0, 255.0) / 255.0
            coarse = block_mean(amplified.astype(np.float32), BLOCK_SIZE)
            quality_maps.append(coarse)
            quality_results.append(
                {
                    "quality": quality,
                    "tail_score": round(float(tail_score(coarse)), 4),
                    "percentiles": _percentile_summary(coarse),
                    "channels": channels,
                }
            )
        final_coarse = np.median(np.stack(quality_maps, axis=0), axis=0).astype(np.float32)
        heatmap = cv2.resize(final_coarse, (width, height), interpolation=cv2.INTER_LINEAR)
        heatmap = np.clip(heatmap, 0.0, 1.0).astype(np.float32)
        score = float(tail_score(final_coarse))
        raw_metrics: dict[str, Any] = {
            "qualities": list(self.qualities),
            "tail_score": round(score, 4),
            "percentiles": _percentile_summary(final_coarse),
            "quality_results": quality_results,
        }
        return PixelForensicsResult(
            method=self.name,
            score=score,
            heatmap=heatmap,
            limitations_fa=LIMITATIONS_FA,
            raw_metrics=raw_metrics,
        )


def _jpeg_roundtrip(rgb: np.ndarray, quality: int) -> np.ndarray:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    with Image.open(buffer) as img:
        return np.array(img.convert("RGB"), dtype=np.uint8)
