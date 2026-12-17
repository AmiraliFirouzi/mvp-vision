"""Layer 2 auxiliary local residual statistics (Kurtosis/Skewness/Variance, ADR-071).

This detector is a diagnostic feature provider for VLM-B, not a tampering
threshold. It computes local shape statistics of a high-pass residual
(``gray - GaussianBlur(gray)``) on non-overlapping blocks, skips constant,
low-sample and high-gradient blocks (table/text edges and extreme noise), and
stores the distribution of excess kurtosis, skewness and variance together
with valid block/sample counts in ``raw_metrics``. Its heatmap is a zero map and
its score is 0.0 so it never alters fusion, hotspot extraction or scoring.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from fraudguard.pixel.base import BasePixelForensicsDetector, validate_rgb
from fraudguard.schemas import PixelForensicsResult

DEFAULT_BLOCK_SIZE = 32
_RESIDUAL_SIGMA = 1.2
_MIN_BLOCK_SAMPLES = 256
_MIN_VALID_BLOCKS = 2
_MIN_RESIDUAL_VARIANCE = 0.25
_GRADIENT_ABS_MIN = 40.0
_GRADIENT_FACTOR = 3.0
_FEATURE_KEYS = ("mean", "std", "p50", "p95", "min", "max")
LIMITATIONS_FA = (
    "آمار شکل توزیع باقی‌ماندهٔ بالاگذر (Kurtosis/Skewness/Variance) فقط یک ویژگی کمکی "
    "برای تحلیل است، نه آستانهٔ قطعی جعل؛ بلوک‌های ثابت/کم‌نمونه و بلوک‌های با گرادیان "
    "زیاد (متن، جدول یا نویز شدید) از آمار حذف می‌شوند و نتیجه به کیفیت اسکن و "
    "فشرده‌سازی حساس است."
)
NO_VALID_BLOCKS_REASON_FA = (
    "هیچ بلوک معتبری برای آمار محلی باقی‌مانده نماند (تصویر تخت است یا همهٔ بلوک‌ها "
    "ثابت، کم‌نمونه یا پرگرادیان بودند)."
)
INSUFFICIENT_BLOCKS_REASON_FA = (
    "تعداد بلوک‌های معتبر برای آمار محلی باقی‌مانده کمتر از حداقل لازم است."
)


def _feature_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {key: 0.0 for key in _FEATURE_KEYS}
    array = np.asarray(values, dtype=np.float64)
    return {
        "mean": round(float(array.mean()), 4),
        "std": round(float(array.std()), 4),
        "p50": round(float(np.median(array)), 4),
        "p95": round(float(np.percentile(array, 95.0)), 4),
        "min": round(float(array.min()), 4),
        "max": round(float(array.max()), 4),
    }


class LocalResidualStatisticsDetector(BasePixelForensicsDetector):
    """Auxiliary block-wise high-pass residual shape statistics (no finding score).

    Steps:
    1. Convert RGB to float grayscale and compute high-pass residual
       ``gray - GaussianBlur(gray, sigma=1.2)`` (shape, not raw intensity).
    2. Split into ``block_size`` non-overlapping blocks and compute the mean
       Sobel gradient magnitude per block.
    3. Exclude low-sample blocks (<256 px), high-gradient blocks (mean gradient
       above ``max(40.0, 3 * median_block_gradient)``: text/table edges and
       extreme noise) and near-constant blocks (residual variance < 0.25).
    4. On remaining blocks compute excess kurtosis (Fisher, normal = 0),
       skewness and variance, and summarize each distribution (mean/std/
       p50/p95/min/max) with valid block/sample counts.

    ``score=0.0`` and a zero ``heatmap`` are returned so fusion/scoring ignore
    this auxiliary detector; the numbers live in ``raw_metrics`` and become an
    ``EvidenceItem`` with ``status=passed``/``not_applicable``.
    """

    name = "residual_stats"
    auxiliary = True

    def __init__(self, block_size: int = DEFAULT_BLOCK_SIZE) -> None:
        if isinstance(block_size, bool) or not isinstance(block_size, int):
            raise ValueError("block_size must be an integer >= 16")
        if block_size < 16:
            raise ValueError("block_size must be an integer >= 16")
        self.block_size = block_size

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        height, width = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        blurred = cv2.GaussianBlur(gray, (0, 0), _RESIDUAL_SIGMA)
        residual = (gray - blurred).astype(np.float32)
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        gradient = np.hypot(gx, gy).astype(np.float32)

        blocks_total = 0
        excluded_low_sample = 0
        candidates: list[tuple[np.ndarray, float]] = []
        block = self.block_size
        for top in range(0, height, block):
            for left in range(0, width, block):
                blocks_total += 1
                residual_block = residual[top : top + block, left : left + block]
                if residual_block.size < _MIN_BLOCK_SAMPLES:
                    excluded_low_sample += 1
                    continue
                gradient_block = gradient[top : top + block, left : left + block]
                candidates.append((residual_block, float(gradient_block.mean())))

        median_gradient = (
            float(np.median([gradient_mean for _, gradient_mean in candidates]))
            if candidates
            else 0.0
        )
        gradient_limit = max(_GRADIENT_ABS_MIN, _GRADIENT_FACTOR * median_gradient)
        excluded_flat = 0
        excluded_high_gradient = 0
        kurtoses: list[float] = []
        skewnesses: list[float] = []
        variances: list[float] = []
        valid_sample_count = 0
        for residual_block, gradient_mean in candidates:
            if gradient_mean > gradient_limit:
                excluded_high_gradient += 1
                continue
            values = residual_block.astype(np.float64)
            centered = values - float(values.mean())
            variance = float(np.mean(centered * centered))
            if variance < _MIN_RESIDUAL_VARIANCE:
                excluded_flat += 1
                continue
            third_moment = float(np.mean(centered * centered * centered))
            fourth_moment = float(np.mean(centered * centered * centered * centered))
            skewness = third_moment / (variance**1.5)
            kurtosis = fourth_moment / (variance * variance) - 3.0
            if not (np.isfinite(skewness) and np.isfinite(kurtosis)):
                excluded_flat += 1
                continue
            kurtoses.append(float(kurtosis))
            skewnesses.append(float(skewness))
            variances.append(variance)
            valid_sample_count += int(values.size)

        blocks_valid = len(kurtoses)
        raw_metrics: dict[str, Any] = {
            "residual_method": "gaussian_highpass",
            "residual_sigma": _RESIDUAL_SIGMA,
            "block_size": block,
            "kurtosis_type": "excess_fisher",
            "blocks_total": blocks_total,
            "blocks_valid": blocks_valid,
            "blocks_excluded_low_sample": excluded_low_sample,
            "blocks_excluded_flat": excluded_flat,
            "blocks_excluded_high_gradient": excluded_high_gradient,
            "valid_sample_count": valid_sample_count,
            "gradient": {
                "median_block": round(median_gradient, 4),
                "limit": round(gradient_limit, 4),
                "factor": _GRADIENT_FACTOR,
                "abs_min": _GRADIENT_ABS_MIN,
            },
            "kurtosis": _feature_summary(kurtoses),
            "skewness": _feature_summary(skewnesses),
            "variance": _feature_summary(variances),
        }
        zero_heatmap = np.zeros((height, width), dtype=np.float32)
        if blocks_valid < _MIN_VALID_BLOCKS:
            reason = (
                NO_VALID_BLOCKS_REASON_FA
                if blocks_valid == 0
                else INSUFFICIENT_BLOCKS_REASON_FA
            )
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=zero_heatmap,
                applicable=False,
                applicability_reason_fa=reason,
                limitations_fa=LIMITATIONS_FA,
                raw_metrics=raw_metrics,
            )
        return PixelForensicsResult(
            method=self.name,
            score=0.0,
            heatmap=zero_heatmap,
            limitations_fa=LIMITATIONS_FA,
            raw_metrics=raw_metrics,
        )
