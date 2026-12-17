"""Layer 2 auxiliary ink-color analysis on sensitive text/ink regions (ADR-072).

This detector is a complementary diagnostic feature for VLM-B, not a tampering
threshold. It restricts analysis to text-like ink blocks (amount/date/text
lines), estimates the local background inside each block to control illumination
and paper tint, measures RGB channel differences and YCbCr values on ink pixels,
compares each region's ink to reference ink blocks of the same document, and
records median/MAD/p95 plus channel correlations. High-chroma stamp/logo/colored
blocks are excluded from the primary comparison and counted separately.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from fraudguard.pixel.base import BasePixelForensicsDetector, validate_rgb
from fraudguard.schemas import PixelForensicsResult

DEFAULT_BLOCK_SIZE = 32
_MIN_BLOCK_SAMPLES = 256
_MIN_INK_PIXELS = 24
_MAX_INK_FRACTION = 0.5
_MIN_BACKGROUND_PIXELS = 64
_MAX_COLORED_FRACTION = 0.25
_INK_CONTRAST_MIN = 25.0
_COLORED_CHROMA_MIN = 30.0
_BACKGROUND_CLOSE_KERNEL = 15
_MIN_VALID_REGIONS = 2
_RGB_DIFF_FEATURES = ("r_minus_g", "g_minus_b", "r_minus_b")
_YCBCR_FEATURES = ("y", "cb", "cr")
_DELTA_FEATURES = (
    "delta_r",
    "delta_g",
    "delta_b",
    "delta_y",
    "delta_cb",
    "delta_cr",
)
_REFERENCE_FEATURES = (
    "r_minus_g",
    "g_minus_b",
    "r_minus_b",
    "delta_y",
    "delta_cb",
    "delta_cr",
)
_FEATURE_KEYS = _RGB_DIFF_FEATURES + _YCBCR_FEATURES + _DELTA_FEATURES
LIMITATIONS_FA = (
    "تفاوت رنگ جوهر فقط یک ویژگی مکمل است؛ مهر، لوگو، کاغذ رنگی و نور نامتقارن نباید "
    "به‌عنوان جعل تفسیر شوند. این تحلیل به نواحی متنی/جوهری محدود است و به کیفیت اسکن "
    "و فشرده‌سازی حساس است."
)
NO_VALID_REGIONS_REASON_FA = (
    "هیچ ناحیهٔ متنی/جوهری معتبری برای تحلیل رنگ محلی پیدا نشد (تصویر بدون متن/جوهر "
    "یا همهٔ بلوک‌ها رنگی/کم‌نمونه/پرتراکم بودند)."
)
INSUFFICIENT_REGIONS_REASON_FA = (
    "تعداد نواحی متنی/جوهری معتبر برای مقایسهٔ رنگ جوهر با خطوط مرجع کافی نیست."
)


def _median_mad_p95(values: np.ndarray) -> dict[str, float]:
    if values.size == 0:
        return {"median": 0.0, "mad": 0.0, "p95": 0.0}
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))
    p95 = float(np.percentile(values, 95.0))
    return {
        "median": round(median, 4),
        "mad": round(mad, 4),
        "p95": round(p95, 4),
    }


def _deviation_stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0, "max": 0.0}
    array = np.asarray(values, dtype=np.float64)
    return {
        "p50": round(float(np.percentile(array, 50.0)), 4),
        "p95": round(float(np.percentile(array, 95.0)), 4),
        "max": round(float(array.max()), 4),
    }


def _correlation(first: np.ndarray, second: np.ndarray) -> float:
    if first.size < 2 or second.size < 2:
        return 0.0
    first_std = float(first.std())
    second_std = float(second.std())
    if first_std <= 1e-9 or second_std <= 1e-9:
        return 0.0
    value = float(np.corrcoef(first, second)[0, 1])
    if not np.isfinite(value):
        return 0.0
    return round(max(-1.0, min(1.0, value)), 4)


class ColorChannelDetector(BasePixelForensicsDetector):
    """Auxiliary local ink color features on text-like ink blocks.

    Steps:
    1. Estimate local background luminance with a 15x15 morphological closing
       and select dark ink pixels whose contrast to that background exceeds 25.
    2. Compute YCbCr and a chroma mask; split the image into non-overlapping
       ``block_size`` blocks and keep only text-like ink regions: skip
       low-sample blocks (<256 px), high-chroma blocks (colored fraction >25%:
       stamps/logos/colored paper), low-ink blocks (<24 ink px), overly dense
       ink blocks (>50% ink) and blocks with too little local background.
    3. For each valid region compute ink RGB differences (R-G, G-B, R-B),
       YCbCr values, and absolute ink-vs-local-background deltas; aggregate
       across all valid ink pixels with median/MAD/p95 and channel
       correlations. Compare each region's median ink features with the
       document reference median (median across valid regions) and summarize
       absolute deviations.

    ``score=0.0`` and a zero ``heatmap`` are returned so fusion/scoring ignore
    this complementary detector; the features live in ``raw_metrics``.
    """

    name = "color_channels"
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
        gray_u8 = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray = gray_u8.astype(np.float32)
        kernel_size = min(_BACKGROUND_CLOSE_KERNEL, min(height, width))
        if kernel_size % 2 == 0:
            kernel_size = max(3, kernel_size - 1)
        kernel = np.ones((kernel_size, kernel_size), dtype=np.uint8)
        background_gray = cv2.morphologyEx(
            gray_u8, cv2.MORPH_CLOSE, kernel
        ).astype(np.float32)
        ink_mask = (background_gray - gray) > _INK_CONTRAST_MIN

        rgb_float = rgb.astype(np.float32)
        ycbcr = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb).astype(np.float32)
        y_channel = ycbcr[..., 0]
        cr_channel = ycbcr[..., 1]
        cb_channel = ycbcr[..., 2]
        chroma = np.hypot(cb_channel - 128.0, cr_channel - 128.0)
        colored_mask = chroma > _COLORED_CHROMA_MIN

        blocks_total = 0
        excluded = {
            "low_sample": 0,
            "colored_region": 0,
            "low_ink": 0,
            "high_ink": 0,
            "insufficient_background": 0,
        }
        feature_chunks: dict[str, list[np.ndarray]] = {
            name: [] for name in _FEATURE_KEYS
        }
        rgb_chunks: list[np.ndarray] = []
        ycbcr_chunks: list[np.ndarray] = []
        region_values: list[dict[str, float]] = []
        ink_pixels_total = 0
        block = self.block_size
        for top in range(0, height, block):
            for left in range(0, width, block):
                blocks_total += 1
                region = (slice(top, top + block), slice(left, left + block))
                block_size_pixels = int(ink_mask[region].size)
                if block_size_pixels < _MIN_BLOCK_SAMPLES:
                    excluded["low_sample"] += 1
                    continue
                if float(colored_mask[region].mean()) > _MAX_COLORED_FRACTION:
                    excluded["colored_region"] += 1
                    continue
                block_ink = ink_mask[region]
                ink_count = int(block_ink.sum())
                ink_fraction = ink_count / block_size_pixels
                if ink_count < _MIN_INK_PIXELS:
                    excluded["low_ink"] += 1
                    continue
                if ink_fraction > _MAX_INK_FRACTION:
                    excluded["high_ink"] += 1
                    continue
                background_pixels = block_size_pixels - ink_count
                if background_pixels < _MIN_BACKGROUND_PIXELS:
                    excluded["insufficient_background"] += 1
                    continue

                ink_rgb = rgb_float[region][block_ink]
                background_rgb = rgb_float[region][~block_ink]
                local_bg_rgb = np.median(background_rgb, axis=0)
                ink_y = y_channel[region][block_ink]
                ink_cb = cb_channel[region][block_ink]
                ink_cr = cr_channel[region][block_ink]
                local_bg_y = float(np.median(y_channel[region][~block_ink]))
                local_bg_cb = float(np.median(cb_channel[region][~block_ink]))
                local_bg_cr = float(np.median(cr_channel[region][~block_ink]))
                block_features = {
                    "r_minus_g": ink_rgb[:, 0] - ink_rgb[:, 1],
                    "g_minus_b": ink_rgb[:, 1] - ink_rgb[:, 2],
                    "r_minus_b": ink_rgb[:, 0] - ink_rgb[:, 2],
                    "y": ink_y,
                    "cb": ink_cb,
                    "cr": ink_cr,
                    "delta_r": np.abs(ink_rgb[:, 0] - local_bg_rgb[0]),
                    "delta_g": np.abs(ink_rgb[:, 1] - local_bg_rgb[1]),
                    "delta_b": np.abs(ink_rgb[:, 2] - local_bg_rgb[2]),
                    "delta_y": np.abs(ink_y - local_bg_y),
                    "delta_cb": np.abs(ink_cb - local_bg_cb),
                    "delta_cr": np.abs(ink_cr - local_bg_cr),
                }
                for name, values in block_features.items():
                    feature_chunks[name].append(values.astype(np.float32))
                rgb_chunks.append(ink_rgb.astype(np.float32))
                ycbcr_chunks.append(
                    np.stack([ink_y, ink_cb, ink_cr], axis=1).astype(np.float32)
                )
                ink_pixels_total += ink_count
                region_values.append(
                    {
                        feature: float(np.median(block_features[feature]))
                        for feature in _REFERENCE_FEATURES
                    }
                )

        pooled = {
            name: (
                np.concatenate(chunks)
                if chunks
                else np.zeros(0, dtype=np.float32)
            )
            for name, chunks in feature_chunks.items()
        }
        rgb_all = (
            np.concatenate(rgb_chunks, axis=0)
            if rgb_chunks
            else np.zeros((0, 3), dtype=np.float32)
        )
        ycbcr_all = (
            np.concatenate(ycbcr_chunks, axis=0)
            if ycbcr_chunks
            else np.zeros((0, 3), dtype=np.float32)
        )
        correlations = {
            "r_g": _correlation(rgb_all[:, 0], rgb_all[:, 1]),
            "g_b": _correlation(rgb_all[:, 1], rgb_all[:, 2]),
            "r_b": _correlation(rgb_all[:, 0], rgb_all[:, 2]),
            "y_cb": _correlation(ycbcr_all[:, 0], ycbcr_all[:, 1]),
            "y_cr": _correlation(ycbcr_all[:, 0], ycbcr_all[:, 2]),
            "cb_cr": _correlation(ycbcr_all[:, 1], ycbcr_all[:, 2]),
        }
        blocks_valid = len(region_values)
        reference_medians: dict[str, float] = {}
        region_deviation: dict[str, dict[str, float]] = {}
        for feature in _REFERENCE_FEATURES:
            if region_values:
                reference = float(
                    np.median([region[feature] for region in region_values])
                )
                deviations = [
                    abs(region[feature] - reference) for region in region_values
                ]
            else:
                reference = 0.0
                deviations = []
            reference_medians[feature] = round(reference, 4)
            region_deviation[feature] = _deviation_stats(deviations)

        raw_metrics: dict[str, Any] = {
            "method": "ink_local_background_color",
            "block_size": block,
            "blocks_total": blocks_total,
            "blocks_valid": blocks_valid,
            "blocks_excluded": excluded,
            "ink_pixels": ink_pixels_total,
            "rgb_differences": {
                feature: _median_mad_p95(pooled[feature])
                for feature in _RGB_DIFF_FEATURES
            },
            "ycbcr": {
                feature: _median_mad_p95(pooled[feature])
                for feature in _YCBCR_FEATURES
            },
            "ink_minus_background_abs": {
                feature: _median_mad_p95(pooled[feature])
                for feature in _DELTA_FEATURES
            },
            "correlations": correlations,
            "reference_medians": reference_medians,
            "region_reference_deviation": region_deviation,
        }
        zero_heatmap = np.zeros((height, width), dtype=np.float32)
        if blocks_valid < _MIN_VALID_REGIONS:
            reason = (
                NO_VALID_REGIONS_REASON_FA
                if blocks_valid == 0
                else INSUFFICIENT_REGIONS_REASON_FA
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
