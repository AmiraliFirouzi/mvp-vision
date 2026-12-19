"""Offline ROI-level forensic probes (JPEG ghost, grid, periodicity, glyph similarity)."""

from __future__ import annotations

import io
from typing import Any

import cv2
import numpy as np
from PIL import Image

from fraudguard.pixel.document_text import segment_text_lines

DEFAULT_GHOST_QUALITIES: tuple[int, ...] = (50, 60, 70, 75, 80, 85, 90, 95)


def _validate_rgb(rgb: np.ndarray) -> None:
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
        or rgb.shape[0] == 0
        or rgb.shape[1] == 0
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")


def _roi(box: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = (int(value) for value in box)
    except (TypeError, ValueError) as exc:
        raise ValueError("bbox must be (x, y, w, h)") from exc
    if w <= 0 or h <= 0:
        raise ValueError("bbox width and height must be positive")
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(width, x + w)
    y1 = min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        raise ValueError("bbox does not overlap image")
    return x0, y0, x1, y1


def _gray(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)


def jpeg_ghost_curve(
    rgb: np.ndarray,
    box: tuple[int, int, int, int],
    qualities: tuple[int, ...] = DEFAULT_GHOST_QUALITIES,
) -> dict[str, Any]:
    """Measure ROI recompression MAE at each quality; returns curve + argmin."""
    _validate_rgb(rgb)
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = _roi(box, width, height)
    if not qualities or any(not 1 <= int(q) <= 100 for q in qualities):
        raise ValueError("qualities must be integers in 1..100")
    original = rgb.astype(np.float32)
    roi_gray = _gray(rgb[y0:y1, x0:x1])
    ink = roi_gray < 180.0
    source = Image.fromarray(rgb)
    full_mae: list[float] = []
    ink_mae: list[float | None] = []
    for quality in qualities:
        buffer = io.BytesIO()
        source.save(buffer, format="JPEG", quality=int(quality))
        decoded = np.asarray(
            Image.open(io.BytesIO(buffer.getvalue())).convert("RGB"),
            dtype=np.float32,
        )
        error = np.mean(np.abs(original[y0:y1, x0:x1] - decoded[y0:y1, x0:x1]), axis=2)
        full_mae.append(round(float(error.mean()), 4))
        if bool(ink.any()):
            ink_mae.append(round(float(error[ink].mean()), 4))
        else:
            ink_mae.append(None)
    best_index = int(np.argmin(full_mae))
    return {
        "qualities": [int(q) for q in qualities],
        "full_mae": full_mae,
        "ink_mae": ink_mae,
        "argmin_quality": int(qualities[best_index]),
        "min_full_mae": full_mae[best_index],
    }


def blockiness_profile(rgb: np.ndarray, box: tuple[int, int, int, int]) -> dict[str, Any]:
    """Compare 8x8 JPEG grid-boundary gradients with interior gradients in ROI."""
    _validate_rgb(rgb)
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = _roi(box, width, height)
    gray = _gray(rgb)
    horizontal = np.abs(np.diff(gray, axis=1))
    vertical = np.abs(np.diff(gray, axis=0))
    h_roi = horizontal[y0:y1, x0 : max(x0, x1 - 1)]
    v_roi = vertical[y0 : max(y0, y1 - 1), x0:x1]
    if h_roi.size == 0 or v_roi.size == 0:
        return {
            "boundary_contrast_ratio": 0.0,
            "column_phase": [0.0] * 8,
            "row_phase": [0.0] * 8,
            "phase_peak_ratio": 0.0,
        }
    col_boundary = (np.arange(x0, x0 + h_roi.shape[1]) + 1) % 8 == 0
    row_boundary = (np.arange(y0, y0 + v_roi.shape[0]) + 1) % 8 == 0
    hb = float(h_roi[:, col_boundary].mean()) if bool(col_boundary.any()) else 0.0
    hi = float(h_roi[:, ~col_boundary].mean()) if bool((~col_boundary).any()) else 0.0
    vb = float(v_roi[row_boundary, :].mean()) if bool(row_boundary.any()) else 0.0
    vi = float(v_roi[~row_boundary, :].mean()) if bool((~row_boundary).any()) else 0.0
    contrast = max(float(np.std(gray[y0:y1, x0:x1])), 1.0)
    ratio = ((hb - hi) + (vb - vi)) / (2.0 * contrast)
    column_phase = []
    for residue in range(8):
        mask = (np.arange(x0, x0 + h_roi.shape[1]) + 1) % 8 == residue
        column_phase.append(
            round(float(h_roi[:, mask].mean()) if bool(mask.any()) else 0.0, 3)
        )
    row_phase = []
    for residue in range(8):
        mask = (np.arange(y0, y0 + v_roi.shape[0]) + 1) % 8 == residue
        row_phase.append(
            round(float(v_roi[mask, :].mean()) if bool(mask.any()) else 0.0, 3)
        )
    col_norm = np.asarray(column_phase, dtype=np.float64)
    row_norm = np.asarray(row_phase, dtype=np.float64)
    col_peak = float(col_norm.max() / (col_norm.mean() + 1e-6)) if col_norm.size else 0.0
    row_peak = float(row_norm.max() / (row_norm.mean() + 1e-6)) if row_norm.size else 0.0
    return {
        "boundary_contrast_ratio": round(float(ratio), 4),
        "column_phase": column_phase,
        "row_phase": row_phase,
        "phase_peak_ratio": round(max(col_peak, row_peak), 3),
    }


def local_periodicity(rgb: np.ndarray, box: tuple[int, int, int, int]) -> float:
    """Mid/high-frequency FFT peak-to-median ratio for a ROI crop (diagnostic)."""
    _validate_rgb(rgb)
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = _roi(box, width, height)
    crop = _gray(rgb[y0:y1, x0:x1])
    if crop.shape[0] < 8 or crop.shape[1] < 8:
        return 0.0
    residual = crop - cv2.GaussianBlur(crop, (0, 0), 1.2)
    window = np.hanning(residual.shape[0])[:, None] * np.hanning(residual.shape[1])[None, :]
    spectrum = np.abs(np.fft.fftshift(np.fft.fft2(residual * window)))
    h, w = residual.shape
    yy, xx = np.mgrid[0:h, 0:w]
    radius = np.hypot((yy - h // 2) / max(h, 1), (xx - w // 2) / max(w, 1))
    mask = (radius > 0.12) & (radius < 0.48)
    values = spectrum[mask]
    if values.size == 0:
        return 0.0
    median = float(np.median(values))
    return round(float(values.max() / (median + 1e-6)), 2)


def _components_with_patches(
    rgb: np.ndarray, box: tuple[int, int, int, int], patch_size: int = 24
) -> list[dict[str, Any]]:
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = _roi(box, width, height)
    crop = rgb[y0:y1, x0:x1]
    gray_crop = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    low, high = np.percentile(gray_crop, [5.0, 95.0])
    threshold = float(np.clip(low + 0.35 * max(1.0, float(high - low)), 90.0, 190.0))
    ink = gray_crop < threshold
    if float(ink.mean()) < 0.01:
        ink = gray_crop < 165
    if not ink.any():
        ink = gray_crop < 200
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(
        ink.astype(np.uint8), connectivity=8
    )
    gray_full = _gray(rgb)
    components: list[dict[str, Any]] = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        if area < 8 or h < 4 or w < 2:
            continue
        patch_gray = gray_full[y0 + y : y0 + y + h, x0 + x : x0 + x + w]
        lo = float(patch_gray.min())
        hi = float(patch_gray.max())
        inverted = (hi - patch_gray) / max(hi - lo, 1.0)
        patch = cv2.resize(
            inverted.astype(np.float32),
            (patch_size, patch_size),
            interpolation=cv2.INTER_AREA,
        )
        components.append(
            {
                "x": x0 + x,
                "y": y0 + y,
                "w": w,
                "h": h,
                "area": area,
                "patch": patch,
            }
        )
    return components


def _ncc(first: np.ndarray, second: np.ndarray) -> float:
    left = first - float(first.mean())
    right = second - float(second.mean())
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denominator <= 1e-9:
        return 0.0
    return float(np.sum(left * right) / denominator)


def component_self_similarity(
    rgb: np.ndarray,
    target_box: tuple[int, int, int, int],
    reference_boxes: list[tuple[int, int, int, int]],
) -> dict[str, Any]:
    """Match target-line glyph components against other lines via patch NCC."""
    _validate_rgb(rgb)
    targets = _components_with_patches(rgb, target_box)
    references: list[dict[str, Any]] = []
    for box in reference_boxes:
        references.extend(_components_with_patches(rgb, box))
    matches: list[dict[str, Any]] = []
    for target in targets:
        best_score = -1.0
        best_match: dict[str, Any] | None = None
        aspect = target["w"] / max(target["h"], 1)
        for ref in references:
            ref_aspect = ref["w"] / max(ref["h"], 1)
            if not 0.75 <= ref_aspect / aspect <= 1.33:
                continue
            if not 0.8 <= ref["h"] / target["h"] <= 1.25:
                continue
            if not 0.7 <= ref["w"] / target["w"] <= 1.4:
                continue
            score = _ncc(target["patch"], ref["patch"])
            if score > best_score:
                best_score = score
                best_match = ref
        if best_match is None:
            continue
        matches.append(
            {
                "target_bbox": [target["x"], target["y"], target["w"], target["h"]],
                "target_area": target["area"],
                "best_score": round(best_score, 3),
                "reference_bbox": [
                    best_match["x"],
                    best_match["y"],
                    best_match["w"],
                    best_match["h"],
                ],
            }
        )
    substantial = [item for item in matches if item["target_area"] >= 30]
    scores = [float(item["best_score"]) for item in substantial]
    return {
        "target_component_count": len(targets),
        "matched_component_count": len(matches),
        "substantial_component_count": len(substantial),
        "max_substantial_score": round(max(scores), 3) if scores else 0.0,
        "median_substantial_score": round(float(np.median(scores)), 3) if scores else 0.0,
        "matches": matches,
    }


def probe_image_roi(
    rgb: np.ndarray,
    target_box: tuple[int, int, int, int],
    *,
    ghost_qualities: tuple[int, ...] = DEFAULT_GHOST_QUALITIES,
) -> dict[str, Any]:
    """Run all ROI probes; reference boxes are other detected body text lines."""
    _validate_rgb(rgb)
    height, width = rgb.shape[:2]
    lines = segment_text_lines(rgb)
    tx, ty, tw, th = target_box
    tx1, ty1 = tx + tw, ty + th
    reference_boxes: list[tuple[int, int, int, int]] = []
    for line in lines:
        x0, y0, x1, y1 = line
        # Skip the line that overlaps the target box directly.
        if not (x1 <= tx or x0 >= tx1 or y1 <= ty or y0 >= ty1):
            continue
        reference_boxes.append((x0, y0, x1 - x0 + 1, y1 - y0 + 1))
    return {
        "image_size": [int(width), int(height)],
        "target_bbox": [int(value) for value in target_box],
        "reference_line_count": len(reference_boxes),
        "jpeg_ghost": jpeg_ghost_curve(rgb, target_box, ghost_qualities),
        "blockiness": blockiness_profile(rgb, target_box),
        "local_periodicity": local_periodicity(rgb, target_box),
        "glyph_similarity": component_self_similarity(
            rgb, target_box, reference_boxes
        ),
    }
