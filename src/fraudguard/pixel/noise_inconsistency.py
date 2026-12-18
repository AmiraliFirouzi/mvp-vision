"""Offline-only local background noise inconsistency candidate (P2, ADR-110).

Searches non-text, non-edge background blocks of photographed/scanned-looking
documents for a contiguous patch whose high-pass residual noise differs
strongly from the rest of the background (pasted noisy patch or flat erasure).
Digital flat documents (median background noise < 0.35) are skipped entirely.
Returns at most one auxiliary MEDIUM finding (``L2_NOISE_INCONSISTENCY``),
marked ``auxiliary=True`` in evidence, never strong and never priority-raising.
No VLM/OCR imports live here.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from fraudguard.schemas import Finding, Severity

CODE = "L2_NOISE_INCONSISTENCY"
SOURCE = "pixel_noise_map"
METHOD = "noise_map"
LINEAGE_ID = "pixel:noise_map"
LIMITATIONS_FA = (
    "این تحلیل ناهمگونی نویز پس‌زمینهٔ غیرمتنی را نسبت به بقیهٔ پس‌زمینهٔ همان سند "
    "می‌سنجد؛ آستانه‌های آن کالیبره نشده‌اند و به اسکن/عکاسی/فشرده‌سازی حساس است. "
    "این شاهد کمکی غیرقوی است و به‌تنهایی نشانهٔ جعل نیست."
)
_BLOCK_SIZE = 32
_RESIDUAL_SIGMA = 1.5
_MIN_VALID_BLOCKS = 40
_MIN_BACKGROUND_NOISE = 0.35
_DARK_FRACTION_MAX = 0.02
_EDGE_ABS_MIN = 80.0
_EDGE_MEDIAN_FACTOR = 3.0
_MIN_SCALE = 0.05
_LOW_NOISE_Z_MAX = -4.0
_LOW_NOISE_DELTA_MIN = 0.45
_LOW_NOISE_REL_MIN = 0.35
_LOW_NOISE_SINGLE_RATIO_MAX = 0.55
_LOW_NOISE_SINGLE_Z_MAX = -5.0
_HIGH_NOISE_Z_MIN = 4.0
_HIGH_NOISE_DELTA_MIN = 1.0
_HIGH_NOISE_REL_MIN = 0.6
_HIGH_NOISE_CLUSTER_MIN = 3
_MAX_CLUSTER_FRACTION = 0.25


def _block_noise_map(
    rgb: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Return (noise_mad map, chroma_mad map) on the 32x32 grid with NaN."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    residual = gray - cv2.GaussianBlur(gray, (0, 0), _RESIDUAL_SIGMA)
    rg = rgb[:, :, 0].astype(np.float32) - rgb[:, :, 1].astype(np.float32)
    bg = rgb[:, :, 2].astype(np.float32) - rgb[:, :, 1].astype(np.float32)
    rg_residual = rg - cv2.GaussianBlur(rg, (0, 0), _RESIDUAL_SIGMA)
    bg_residual = bg - cv2.GaussianBlur(bg, (0, 0), _RESIDUAL_SIGMA)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    edge = np.hypot(gx, gy).astype(np.float32)
    edge_limit = max(_EDGE_ABS_MIN, _EDGE_MEDIAN_FACTOR * float(np.median(edge)))
    height, width = gray.shape
    rows = height // _BLOCK_SIZE
    cols = width // _BLOCK_SIZE
    noise = np.full((rows, cols), np.nan, dtype=np.float64)
    chroma = np.full((rows, cols), np.nan, dtype=np.float64)
    for row in range(rows):
        y0 = row * _BLOCK_SIZE
        for col in range(cols):
            x0 = col * _BLOCK_SIZE
            gray_block = gray[y0 : y0 + _BLOCK_SIZE, x0 : x0 + _BLOCK_SIZE]
            if float((gray_block < 180.0).mean()) > _DARK_FRACTION_MAX:
                continue
            if (
                float(
                    np.percentile(
                        edge[y0 : y0 + _BLOCK_SIZE, x0 : x0 + _BLOCK_SIZE], 95.0
                    )
                )
                > edge_limit
            ):
                continue
            noise[row, col] = float(
                np.median(
                    np.abs(residual[y0 : y0 + _BLOCK_SIZE, x0 : x0 + _BLOCK_SIZE])
                )
            )
            chroma[row, col] = float(
                np.median(
                    np.abs(
                        rg_residual[y0 : y0 + _BLOCK_SIZE, x0 : x0 + _BLOCK_SIZE]
                    )
                )
                + np.median(
                    np.abs(
                        bg_residual[y0 : y0 + _BLOCK_SIZE, x0 : x0 + _BLOCK_SIZE]
                    )
                )
            )
    return noise, chroma, rows * cols


def _touches_border(bbox: tuple[int, int, int, int], rows: int, cols: int) -> bool:
    bx, by, bw, bh = bbox
    return bx == 0 or by == 0 or (bx + bw) >= cols or (by + bh) >= rows


def _clusters(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8
    )
    clusters: list[tuple[int, int, int, int, int]] = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        clusters.append((x, y, w, h, area))
    return clusters


def analyze_background_noise(
    rgb: np.ndarray, *, image_size: tuple[int, int] | None = None
) -> list[Finding]:
    """Return at most one auxiliary MEDIUM noise-inconsistency finding."""
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
        or rgb.shape[0] == 0
        or rgb.shape[1] == 0
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")
    height, width = rgb.shape[:2]
    if image_size is not None and image_size != (width, height):
        raise ValueError("image_size does not match rgb dimensions")
    noise, chroma, total_blocks = _block_noise_map(rgb)
    if total_blocks == 0:
        return []
    valid = ~np.isnan(noise)
    valid_count = int(valid.sum())
    if valid_count < _MIN_VALID_BLOCKS:
        return []
    values = noise[valid]
    median_noise = float(np.median(values))
    if median_noise < _MIN_BACKGROUND_NOISE:
        return []
    mad = float(np.median(np.abs(values - median_noise)))
    scale = max(1.4826 * mad, _MIN_SCALE)
    z_map = (noise - median_noise) / scale
    rows, cols = noise.shape
    candidates: list[dict[str, Any]] = []

    low_limit = min(
        median_noise - max(_LOW_NOISE_DELTA_MIN, _LOW_NOISE_REL_MIN * median_noise),
        _LOW_NOISE_SINGLE_RATIO_MAX * median_noise,
    )
    low_mask = valid & (noise <= low_limit) & (z_map <= _LOW_NOISE_Z_MAX)
    for bx, by, bw, bh, area in _clusters(low_mask):
        if area > _MAX_CLUSTER_FRACTION * valid_count:
            continue
        if _touches_border((bx, by, bw, bh), rows, cols):
            continue
        cluster_vals = noise[by : by + bh, bx : bx + bw]
        cluster_z = z_map[by : by + bh, bx : bx + bw]
        valid_cluster = ~np.isnan(cluster_vals)
        if not valid_cluster.any():
            continue
        mean_noise = float(np.nanmean(cluster_vals))
        mean_z = float(np.nanmean(cluster_z))
        ratio = mean_noise / max(median_noise, 1e-6)
        strong_single = (
            area == 1
            and ratio <= _LOW_NOISE_SINGLE_RATIO_MAX
            and mean_z <= _LOW_NOISE_SINGLE_Z_MAX
        )
        if area < 2 and not strong_single:
            continue
        candidates.append(
            {
                "signal": "low_noise",
                "bbox_blocks": (bx, by, bw, bh),
                "blocks": area,
                "mean_noise": mean_noise,
                "mean_chroma": float(
                    np.nanmean(chroma[by : by + bh, bx : bx + bw])
                ),
                "mean_z": mean_z,
                "median_background_noise": median_noise,
                "background_mad": mad,
            }
        )

    high_limit = median_noise + max(
        _HIGH_NOISE_DELTA_MIN, _HIGH_NOISE_REL_MIN * median_noise
    )
    high_mask = valid & (noise >= high_limit) & (z_map >= _HIGH_NOISE_Z_MIN)
    for bx, by, bw, bh, area in _clusters(high_mask):
        if area < _HIGH_NOISE_CLUSTER_MIN:
            continue
        if area > _MAX_CLUSTER_FRACTION * valid_count:
            continue
        if _touches_border((bx, by, bw, bh), rows, cols):
            continue
        cluster_vals = noise[by : by + bh, bx : bx + bw]
        cluster_z = z_map[by : by + bh, bx : bx + bw]
        if np.isnan(cluster_vals).all():
            continue
        candidates.append(
            {
                "signal": "high_noise",
                "bbox_blocks": (bx, by, bw, bh),
                "blocks": area,
                "mean_noise": float(np.nanmean(cluster_vals)),
                "mean_chroma": float(
                    np.nanmean(chroma[by : by + bh, bx : bx + bw])
                ),
                "mean_z": float(np.nanmean(cluster_z)),
                "median_background_noise": median_noise,
                "background_mad": mad,
            }
        )

    if not candidates:
        return []
    candidate = max(candidates, key=lambda item: abs(float(item["mean_z"])))
    bx, by, bw, bh = candidate["bbox_blocks"]
    bbox = (
        bx * _BLOCK_SIZE,
        by * _BLOCK_SIZE,
        min(width, bw * _BLOCK_SIZE),
        min(height, bh * _BLOCK_SIZE),
    )
    x, y, w, h = bbox
    signal_fa = (
        "نویز کمتر از پس‌زمینه (وصلهٔ مسطح/پاک‌شده)"
        if candidate["signal"] == "low_noise"
        else "نویز بیشتر از پس‌زمینه (وصلهٔ درج‌شده/بازفشرده)"
    )
    detail_fa = (
        f"ناحیهٔ ({x}, {y}) با ابعاد {w}×{h} ({candidate['blocks']} بلوک پس‌زمینه) "
        f"دارای {signal_fa} است؛ میانهٔ نویز پس‌زمینه {candidate['median_background_noise']:.3f} "
        f"و نویز ناحیه {candidate['mean_noise']:.3f} (z≈{candidate['mean_z']:.1f}) است. "
        "این کاندید کمکی و کالیبره‌نشده است و به‌تنهایی نشانهٔ جعل نیست."
    )
    evidence = {
        "method": METHOD,
        "auxiliary": True,
        "bbox": [x, y, w, h],
        "signal": candidate["signal"],
        "blocks": int(candidate["blocks"]),
        "median_background_noise": round(
            float(candidate["median_background_noise"]), 4
        ),
        "background_mad": round(float(candidate["background_mad"]), 4),
        "target_noise": round(float(candidate["mean_noise"]), 4),
        "target_chroma": round(float(candidate["mean_chroma"]), 4),
        "robust_z": round(float(candidate["mean_z"]), 2),
        "limitations_fa": LIMITATIONS_FA,
    }
    return [
        Finding(
            code=CODE,
            severity=Severity.MEDIUM,
            title_fa="ناهمگونی محلی نویز پس‌زمینه (کاندید کمکی)",
            detail_fa=detail_fa,
            evidence=evidence,
            layer=2,
        )
    ]
