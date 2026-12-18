"""Pure image-processing text-line layout, appearance and local pixel metrics.

No VLM, OCR or layer imports live here so offline/classical analysis can reuse
these helpers without pulling the VLM stack (easy later separation; ADR-091).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import cv2
import numpy as np

_MAX_LINES = 24
_MIN_LINE_HEIGHT = 8
_MAX_LINE_HEIGHT = 140
_MIN_INK_PIXELS = 25
METRIC_RULES: dict[str, tuple[float, float]] = {
    "glyph_height_median": (2.0, 0.35),
    "glyph_width_median": (1.5, 0.35),
    "stroke_width_median": (0.5, 0.30),
    "mean_ink_intensity": (8.0, 0.25),
    "mean_saturation": (4.0, 0.50),
    "edge_energy_p95": (20.0, 0.35),
    "noise_mad": (0.5, 0.50),
}


def segment_text_lines(
    rgb: np.ndarray,
    *,
    max_lines: int = _MAX_LINES,
) -> list[tuple[int, int, int, int]]:
    """Return top-to-bottom pixel bboxes ``(x0, y0, x1, y1)`` of text lines."""
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
        or rgb.shape[0] == 0
        or rgb.shape[1] == 0
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    ink = gray < 200
    cols = np.where(ink.sum(axis=0) > max(2, height // 300))[0]
    rows = np.where(ink.sum(axis=1) > max(2, width // 400))[0]
    if len(cols) == 0 or len(rows) == 0:
        return []
    x0, x1 = int(cols.min()), int(cols.max())
    y0, y1 = int(rows.min()), int(rows.max())
    work = gray[y0 : y1 + 1, x0 : x1 + 1]
    binary = (work < 165).astype(np.uint8) * 255
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 35))
    binary = cv2.subtract(binary, cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel))
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (120, 1))
    binary = cv2.subtract(binary, cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel))
    dark = binary > 0
    row_counts = dark.sum(axis=1)
    bands: list[tuple[int, int]] = []
    start: int | None = None
    for index, count in enumerate(row_counts):
        if count > 2 and start is None:
            start = index
        elif count <= 2 and start is not None:
            if index - start >= _MIN_LINE_HEIGHT:
                bands.append((start, index - 1))
            start = None
    if start is not None and len(row_counts) - start >= _MIN_LINE_HEIGHT:
        bands.append((start, len(row_counts) - 1))

    merged: list[tuple[int, int]] = []
    for band in bands:
        if merged and band[0] - merged[-1][1] <= 6:
            merged[-1] = (merged[-1][0], band[1])
        else:
            merged.append(band)

    boxes: list[tuple[int, int, int, int]] = []
    for top, bottom in merged:
        sub = dark[top : bottom + 1]
        xs = np.where(sub.sum(axis=0) > 0)[0]
        if len(xs) == 0 or int(sub.sum()) < _MIN_INK_PIXELS:
            continue
        line_height = bottom - top + 1
        if line_height < _MIN_LINE_HEIGHT or line_height > _MAX_LINE_HEIGHT:
            continue
        boxes.append((x0 + int(xs.min()), y0 + top, x0 + int(xs.max()), y0 + bottom))
        if len(boxes) >= max_lines:
            break
    return boxes


def _line_metrics(
    rgb: np.ndarray, box: tuple[int, int, int, int]
) -> dict[str, float | int]:
    """Compute deterministic appearance descriptors for one segmented text line."""
    x0, y0, x1, y1 = box
    crop = rgb[y0 : y1 + 1, x0 : x1 + 1]
    if crop.size == 0:
        return {
            "line_width": 0,
            "line_height": 0,
            "ink_density": 0.0,
            "mean_ink_intensity": 0.0,
            "stroke_width_median": 0.0,
            "glyph_height_median": 0.0,
            "glyph_width_median": 0.0,
            "edge_energy_p95": 0.0,
            "mean_saturation": 0.0,
            "component_count": 0,
        }
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    low, high = np.percentile(gray, [5.0, 95.0])
    threshold = float(np.clip(low + 0.35 * max(1.0, float(high - low)), 90.0, 190.0))
    ink = gray < threshold
    if float(ink.mean()) < 0.01:
        ink = gray < 165
    if not ink.any():
        ink = gray < 200
    height, width = gray.shape
    ink_density = float(ink.mean()) if ink.size else 0.0
    mean_ink_intensity = float(gray[ink].mean()) if ink.any() else 0.0
    distance = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 5)
    distance = np.nan_to_num(distance, nan=0.0, posinf=0.0, neginf=0.0)
    local_max = (distance > 0) & (
        distance >= cv2.dilate(distance, np.ones((3, 3), np.uint8)) - 1e-6
    )
    stroke_widths = (
        2.0 * distance[local_max].astype(np.float64)
        if local_max.any()
        else np.zeros(1, dtype=np.float64)
    )
    component_count, _, stats, _ = cv2.connectedComponentsWithStats(
        ink.astype(np.uint8), 8
    )
    component_count -= 1
    components = stats[1:] if component_count > 0 else np.zeros((0, 5), dtype=np.int32)
    if len(components):
        components = components[
            (components[:, cv2.CC_STAT_AREA] >= 5)
            & (components[:, cv2.CC_STAT_HEIGHT] >= 4)
            & (components[:, cv2.CC_STAT_WIDTH] >= 2)
        ]
    glyph_height = (
        float(np.median(components[:, cv2.CC_STAT_HEIGHT])) if len(components) else 0.0
    )
    glyph_width = (
        float(np.median(components[:, cv2.CC_STAT_WIDTH])) if len(components) else 0.0
    )
    gx = cv2.Sobel(gray.astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)
    edge = np.hypot(gx, gy)
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    saturation = float(hsv[..., 1][ink].mean()) if ink.any() else 0.0
    return {
        "line_width": int(width),
        "line_height": int(height),
        "ink_density": round(ink_density, 4),
        "mean_ink_intensity": round(mean_ink_intensity, 1),
        "stroke_width_median": round(float(np.median(stroke_widths)), 2),
        "glyph_height_median": round(glyph_height, 1),
        "glyph_width_median": round(glyph_width, 1),
        "edge_energy_p95": round(float(np.percentile(edge, 95)), 1),
        "mean_saturation": round(saturation, 1),
        "component_count": int(len(components)),
    }


def line_appearance_metrics(
    rgb: np.ndarray, box: tuple[int, int, int, int]
) -> dict[str, float | int]:
    """Public wrapper for deterministic appearance descriptors of one line box."""
    return _line_metrics(rgb, box)


def _ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 3)


def compare_line_metrics(
    holder: dict[str, float | int], reference: dict[str, float | int]
) -> dict[str, float]:
    """Summarize holder-vs-reference deterministic feature deltas (diagnostic only)."""
    holder_height = float(holder["line_height"])
    reference_height = float(reference["line_height"])
    return {
        "line_height_ratio": _ratio(holder_height, reference_height),
        "ink_density_ratio": _ratio(
            float(holder["ink_density"]), float(reference["ink_density"])
        ),
        "stroke_width_ratio": _ratio(
            float(holder["stroke_width_median"]),
            float(reference["stroke_width_median"]),
        ),
        "glyph_height_ratio": _ratio(
            float(holder["glyph_height_median"]),
            float(reference["glyph_height_median"]),
        ),
        "glyph_width_ratio": _ratio(
            float(holder["glyph_width_median"]),
            float(reference["glyph_width_median"]),
        ),
        "edge_energy_ratio": _ratio(
            float(holder["edge_energy_p95"]), float(reference["edge_energy_p95"])
        ),
        "ink_intensity_delta": round(
            float(holder["mean_ink_intensity"])
            - float(reference["mean_ink_intensity"]),
            1,
        ),
        "saturation_delta": round(
            float(holder["mean_saturation"]) - float(reference["mean_saturation"]), 1
        ),
    }


def local_line_pixel_metrics(
    rgb: np.ndarray, box: tuple[int, int, int, int]
) -> dict[str, float]:
    """Return high-pass noise MAD and grid-aligned blockiness (diagnostic)."""
    x0, y0, x1, y1 = box
    crop = rgb[y0 : y1 + 1, x0 : x1 + 1]
    if crop.size == 0:
        return {"noise_mad": 0.0, "blockiness_8x8": 0.0}
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    residual = gray - cv2.GaussianBlur(gray, (0, 0), 1.2)
    noise_mad = float(np.median(np.abs(residual)))
    height, width = gray.shape
    contrast = max(
        float(np.percentile(gray, 95.0) - np.percentile(gray, 5.0)), 1.0
    )
    blockiness = 0.0
    if width > 1 and height > 1:
        horizontal = np.abs(np.diff(gray, axis=1))
        vertical = np.abs(np.diff(gray, axis=0))
        x_cols = np.arange(width - 1)
        y_rows = np.arange(height - 1)
        boundary_x = ((x0 + x_cols + 1) % 8) == 0
        boundary_y = ((y0 + y_rows + 1) % 8) == 0
        horizontal_mask = np.broadcast_to(boundary_x[None, :], horizontal.shape)
        vertical_mask = np.broadcast_to(boundary_y[:, None], vertical.shape)
        h_boundary = (
            float(horizontal[horizontal_mask].mean())
            if bool(horizontal_mask.any())
            else 0.0
        )
        h_inner = (
            float(horizontal[~horizontal_mask].mean())
            if bool((~horizontal_mask).any())
            else 0.0
        )
        v_boundary = (
            float(vertical[vertical_mask].mean())
            if bool(vertical_mask.any())
            else 0.0
        )
        v_inner = (
            float(vertical[~vertical_mask].mean())
            if bool((~vertical_mask).any())
            else 0.0
        )
        blockiness = ((h_boundary - h_inner) + (v_boundary - v_inner)) / (2.0 * contrast)
    return {
        "noise_mad": round(noise_mad, 4),
        "blockiness_8x8": round(blockiness, 4),
    }


def document_line_metrics(
    rgb: np.ndarray, box: tuple[int, int, int, int]
) -> dict[str, float | int]:
    """Combine appearance and local pixel metrics for one segmented line."""
    metrics: dict[str, float | int] = dict(line_appearance_metrics(rgb, box))
    metrics.update(local_line_pixel_metrics(rgb, box))
    return metrics


def json_safe_metrics(metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Convert numpy scalars in a metric dict to plain JSON-safe values."""
    result: dict[str, Any] = {}
    for key, value in metrics.items():
        if isinstance(value, (float, np.floating)):
            result[key] = round(float(value), 4)
        elif isinstance(value, (int, np.integer)):
            result[key] = int(value)
        else:
            result[key] = value
    return result


def compare_metrics_to_references(
    target: Mapping[str, float | int],
    references: Sequence[Mapping[str, float | int]],
    *,
    rules: Mapping[str, tuple[float, float]] = METRIC_RULES,
    robust_z_threshold: float = 3.0,
) -> tuple[dict[str, dict[str, float | bool]], list[str]]:
    """Compare target metrics with reference distribution using median/MAD."""
    comparisons: dict[str, dict[str, float | bool]] = {}
    flagged: list[str] = []
    for metric_name, (floor, relative_threshold) in rules.items():
        values = np.asarray(
            [float(reference.get(metric_name, 0.0)) for reference in references],
            dtype=np.float64,
        )
        if values.size == 0:
            continue
        median = float(np.median(values))
        mad = float(np.median(np.abs(values - median)))
        scale = max(1.4826 * mad, 0.10 * max(abs(median), floor), 1e-6)
        value = float(target.get(metric_name, 0.0))
        delta = value - median
        relative = delta / max(abs(median), floor)
        robust_z = delta / scale
        is_flagged = (
            abs(relative) >= relative_threshold and abs(robust_z) >= robust_z_threshold
        )
        comparisons[metric_name] = {
            "value": round(value, 4),
            "reference_median": round(median, 4),
            "reference_mad": round(mad, 4),
            "relative_deviation": round(relative, 4),
            "robust_z": round(robust_z, 4),
            "flagged": is_flagged,
        }
        if is_flagged:
            flagged.append(metric_name)
    return comparisons, flagged
