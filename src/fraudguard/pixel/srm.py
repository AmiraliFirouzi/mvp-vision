"""Layer 2 pixel forensics: high-pass residual (SRM-style) detector with local noise stats."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from fraudguard.pixel.base import (
    BLOCK_SIZE,
    BasePixelForensicsDetector,
    block_mean,
    tail_score,
    validate_rgb,
)
from fraudguard.schemas import PixelForensicsResult

_KERNEL_NAMES = (
    "laplacian_3x3",
    "srm_3x3",
    "sobel_x_3x3",
    "sobel_y_3x3",
    "srm_5x5",
)
_KERNELS: tuple[np.ndarray, ...] = (
    np.array([[0, 1, 0], [1, -4, 1], [0, 1, 0]], dtype=np.float32),
    np.array([[-1, 2, -1], [-2, 4, -2], [-1, 2, -1]], dtype=np.float32),
    np.array([[1, 0, -1], [2, 0, -2], [1, 0, -1]], dtype=np.float32),
    np.array([[1, 2, 1], [0, 0, 0], [-1, -2, -1]], dtype=np.float32),
    np.array(
        [
            [-1, 2, -2, 2, -1],
            [2, -6, 8, -6, 2],
            [-2, 8, -12, 8, -2],
            [2, -6, 8, -6, 2],
            [-1, 2, -2, 2, -1],
        ],
        dtype=np.float32,
    ),
)
_NORM_PERCENTILE = 99.0
_PERCENTILES = (50.0, 95.0, 99.0, 99.5)
_PERCENTILE_KEYS = ("p50", "p95", "p99", "p99.5")
_LOCAL_BLOCK_SIZES = (32, 64)
_HIGH_DEVIATION_Z = 3.5
_DEVIATION_Z_CAP = 6.0
_MAD_TO_STD = 1.4826
LIMITATIONS_FA = (
    "SRM پاسخ فرکانس‌بالای نویز و لبه‌ها را می‌سنجد و به لبه‌های متن و جدول‌های چاپی "
    "حساس است؛ ناهنجاری آن به‌تنهایی نشانه دست‌کاری نیست."
)
FLAT_IMAGE_REASON_FA = (
    "پاسخ فیلترهای SRM روی تصویر تخت/بدون بافت صفر شد؛ تصویر برای تحلیل نویز SRM "
    "اطلاعات کافی ندارد."
)


def _percentile_summary(values: np.ndarray) -> dict[str, float]:
    percentiles = np.percentile(values, _PERCENTILES)
    return {
        key: round(float(value), 6)
        for key, value in zip(_PERCENTILE_KEYS, percentiles, strict=True)
    }


def _response_stats(values: np.ndarray) -> dict[str, float]:
    return {
        "mean": round(float(values.mean()), 4),
        "std": round(float(values.std()), 4),
        **_percentile_summary(values),
    }


def _local_deviation_summary(coarse: np.ndarray) -> dict[str, Any]:
    """Median/MAD robust z-map of the coarse response (downweights global noise/edges)."""
    median = float(np.median(coarse))
    mad = float(np.median(np.abs(coarse - median)))
    scale = _MAD_TO_STD * mad
    if scale <= 1e-9:
        z_scores = np.zeros_like(coarse, dtype=np.float32)
    else:
        z_scores = np.maximum(
            (coarse.astype(np.float32) - median) / scale, 0.0
        ).astype(np.float32)
    capped_z = np.minimum(z_scores, _DEVIATION_Z_CAP)
    deviation_map = np.clip(capped_z / _DEVIATION_Z_CAP, 0.0, 1.0).astype(np.float32)
    return {
        "method": "median_mad",
        "median": round(median, 6),
        "mad": round(mad, 6),
        "scale": round(scale, 6),
        "percentiles": _percentile_summary(capped_z),
        "max_z": round(float(z_scores.max()), 4),
        "high_deviation_fraction": round(
            float((z_scores >= _HIGH_DEVIATION_Z).mean()), 4
        ),
        "deviation_map": {
            "cap": _DEVIATION_Z_CAP,
            "mean": round(float(deviation_map.mean()), 6),
            "p99": round(float(np.percentile(deviation_map, 99.0)), 6),
        },
    }


def _local_noise_stats(residual: np.ndarray) -> dict[str, Any]:
    """Robust per-block median/MAD noise stats on 32x32 and 64x64 grids."""
    stats: dict[str, Any] = {}
    for block_size in _LOCAL_BLOCK_SIZES:
        pad_h = (-residual.shape[0]) % block_size
        pad_w = (-residual.shape[1]) % block_size
        padded = (
            np.pad(residual, ((0, pad_h), (0, pad_w)), mode="edge")
            if pad_h or pad_w
            else residual
        )
        rows = padded.shape[0] // block_size
        cols = padded.shape[1] // block_size
        blocks = (
            padded.reshape(rows, block_size, cols, block_size)
            .transpose(0, 2, 1, 3)
            .reshape(rows * cols, block_size * block_size)
        )
        median_array = np.median(blocks, axis=1).astype(np.float32)
        mad_array = np.median(
            np.abs(blocks - median_array[:, None]), axis=1
        ).astype(np.float32)
        median_p50, median_p95, median_max = np.percentile(
            median_array, [50.0, 95.0, 100.0]
        )
        mad_p50, mad_p95, mad_max = np.percentile(mad_array, [50.0, 95.0, 100.0])
        global_median = float(np.median(median_array))
        global_scale = _MAD_TO_STD * float(
            np.median(np.abs(median_array - global_median))
        )
        if global_scale <= 1e-9:
            high_fraction = float((median_array > global_median + 1e-6).mean())
        else:
            high_fraction = float(
                (
                    ((median_array - global_median) / global_scale)
                    >= _HIGH_DEVIATION_Z
                ).mean()
            )
        stats[str(block_size)] = {
            "block_size": block_size,
            "blocks_total": int(rows * cols),
            "blocks_used": int(rows * cols),
            "block_median": {
                "p50": round(float(median_p50), 4),
                "p95": round(float(median_p95), 4),
                "max": round(float(median_max), 4),
            },
            "block_mad": {
                "p50": round(float(mad_p50), 4),
                "p95": round(float(mad_p95), 4),
                "max": round(float(mad_max), 4),
            },
            "high_noise_fraction": round(high_fraction, 4),
        }
    return stats


def _build_raw_metrics(
    responses: list[np.ndarray],
    residual: np.ndarray,
    normalization_p99: float,
    coarse: np.ndarray,
    score: float,
) -> dict[str, Any]:
    kernels = [
        {
            "name": name,
            "index": index,
            **_response_stats(response),
        }
        for index, (name, response) in enumerate(
            zip(_KERNEL_NAMES, responses, strict=True)
        )
    ]
    return {
        "kernels": kernels,
        "response_stats": _response_stats(residual),
        "normalization": {
            "percentile": _NORM_PERCENTILE,
            "value": round(float(normalization_p99), 4),
        },
        "tail_score": round(score, 4),
        "coarse_percentiles": _percentile_summary(coarse),
        "local_deviation": _local_deviation_summary(coarse),
        "local_noise": _local_noise_stats(residual),
    }


class SRMDetector(BasePixelForensicsDetector):
    """Residual-map detector using 3x3 and 5x5 first-order high-pass kernels.

    Grayscale -> absolute response of each kernel is kept separately in
    ``raw_metrics["kernels"]`` (mean/std/p50/p95/p99/p99.5) -> combined mean
    residual is normalized by its p99 into ``[0, 1]`` (a p99 of zero yields a
    zero map and ``applicable=False``). ``heatmap`` is that normalized residual;
    ``score`` comes from ``tail_score`` on its 16x16 block mean. Diagnostics in
    ``raw_metrics`` add a Median/MAD local deviation map/summary on the coarse
    map and robust block-median/MAD noise statistics on 32x32 and 64x64 blocks,
    which downweight sparse table/text edges compared with mean/p99.5 stats.
    """

    name = "srm"

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        height, width = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        responses = [np.abs(cv2.filter2D(gray, cv2.CV_32F, kernel)) for kernel in _KERNELS]
        residual = np.mean(responses, axis=0).astype(np.float32)
        p99 = float(np.percentile(residual, _NORM_PERCENTILE))
        if p99 <= 1e-6:
            zero_coarse = np.zeros(
                (
                    max(1, (height + BLOCK_SIZE - 1) // BLOCK_SIZE),
                    max(1, (width + BLOCK_SIZE - 1) // BLOCK_SIZE),
                ),
                dtype=np.float32,
            )
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=np.zeros(gray.shape, dtype=np.float32),
                applicable=False,
                applicability_reason_fa=FLAT_IMAGE_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
                raw_metrics=_build_raw_metrics(
                    responses, residual, p99, zero_coarse, 0.0
                ),
            )
        heatmap = np.clip(residual / p99, 0.0, 1.0).astype(np.float32)
        coarse = block_mean(heatmap, BLOCK_SIZE)
        score = float(tail_score(coarse))
        return PixelForensicsResult(
            method=self.name,
            score=score,
            heatmap=heatmap,
            limitations_fa=LIMITATIONS_FA,
            raw_metrics=_build_raw_metrics(responses, residual, p99, coarse, score),
        )
