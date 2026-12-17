"""Layer 2 pixel forensics: fuse detector heatmaps and extract hotspots."""

from __future__ import annotations

import cv2
import numpy as np

from fraudguard.schemas import Hotspot, PixelForensicsResult

ELA_WEIGHT = 0.6
SRM_WEIGHT = 0.4
ERASURE_WEIGHT = 0.85
NMS_IOU_THRESHOLD = 0.3
MAX_HOTSPOTS = 3
_ABSOLUTE_THRESHOLD = 0.40
_THRESHOLD_EPSILON = 1e-6
_MAX_ASPECT_RATIO = 10.0
_MIN_HOTSPOT_SCORE = 40.0
_MIN_AREA_FLOOR = 64
_MIN_AREA_FRACTION = 0.0005
_AGREE_THRESHOLD = 0.5


def fuse(
    ela: PixelForensicsResult,
    srm: PixelForensicsResult,
    erasure: PixelForensicsResult | None = None,
) -> tuple[np.ndarray, list[Hotspot], float]:
    """Merge ELA/SRM (and optional erasure) heatmaps into heat, hotspots and risk.

    ``heat = clip(0.6 * ELA + 0.4 * SRM, 0, 1)`` when no erasure detector is
    supplied; with erasure it becomes
    ``max(0.6 * ELA + 0.4 * SRM, 0.85 * erasure)`` so a flat Paint patch can
    pass the gate on its own without amplifying SRM text edges. A fixed
    calibrated threshold ``heat > 0.40`` forms connected components (strictly
    above, so an SRM-only peak capped at 0.4 never qualifies). Components
    smaller than ``max(64, 0.0005 * H * W)`` pixels, with
    ``score = 100 * min(1, mean(heat[bbox])) < 40``, or with a bounding-box
    aspect ratio above 10 (long thin paper/table edge lines) are ignored.
    Each remaining component becomes a hotspot whose method is ``"erasure"``
    when the erasure signal dominates and its mean is >= 0.5, ``"fusion"``
    when both ELA and SRM means are >= 0.5, otherwise ``"ela"`` or ``"srm"``
    (whichever mean is larger; ties go to ``"ela"``). Overlapping candidates
    (IoU > 0.3) are suppressed by score, keeping at most three.
    ``pixel_risk = 100 * clip(0.5 * (top score / 100) + 0.5 * mean(heat), 0, 1)``,
    or 0.0 when there is no hotspot.
    """
    shapes = {ela.heatmap.shape, srm.heatmap.shape}
    if erasure is not None:
        shapes.add(erasure.heatmap.shape)
    if len(shapes) != 1:
        raise ValueError("detector heatmaps must all have the same shape")

    combined = np.clip(
        ELA_WEIGHT * ela.heatmap + SRM_WEIGHT * srm.heatmap, 0.0, 1.0
    )
    if erasure is not None:
        combined = np.maximum(combined, ERASURE_WEIGHT * erasure.heatmap)
    heat = np.clip(combined, 0.0, 1.0).astype(np.float32)
    height, width = heat.shape
    mask = (heat > _ABSOLUTE_THRESHOLD + _THRESHOLD_EPSILON).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_area = max(float(_MIN_AREA_FLOOR), _MIN_AREA_FRACTION * height * width)

    candidates: list[Hotspot] = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        if area < min_area:
            continue
        if max(w / h, h / w) > _MAX_ASPECT_RATIO:
            continue
        region = (slice(y, y + h), slice(x, x + w))
        score = 100.0 * min(1.0, float(heat[region].mean()))
        if score < _MIN_HOTSPOT_SCORE:
            continue
        ela_mean = float(ela.heatmap[region].mean())
        srm_mean = float(srm.heatmap[region].mean())
        erasure_mean = (
            float(erasure.heatmap[region].mean()) if erasure is not None else 0.0
        )
        candidates.append(
            Hotspot(
                bbox=(x, y, w, h),
                score=score,
                method=_method(ela_mean, srm_mean, erasure_mean),
            )
        )

    candidates.sort(key=lambda hotspot: hotspot.score, reverse=True)
    kept: list[Hotspot] = []
    for candidate in candidates:
        if all(_iou(candidate.bbox, other.bbox) <= NMS_IOU_THRESHOLD for other in kept):
            kept.append(candidate)
        if len(kept) == MAX_HOTSPOTS:
            break

    if not kept:
        return heat, kept, 0.0
    pixel_risk = 100.0 * float(
        np.clip(0.5 * (kept[0].score / 100.0) + 0.5 * float(heat.mean()), 0.0, 1.0)
    )
    return heat, kept, pixel_risk


def _method(ela_mean: float, srm_mean: float, erasure_mean: float = 0.0) -> str:
    combined_mean = ELA_WEIGHT * ela_mean + SRM_WEIGHT * srm_mean
    erasure_signal = ERASURE_WEIGHT * erasure_mean
    if erasure_mean >= _AGREE_THRESHOLD and erasure_signal > combined_mean:
        return "erasure"
    if ela_mean >= _AGREE_THRESHOLD and srm_mean >= _AGREE_THRESHOLD:
        return "fusion"
    return "ela" if ela_mean >= srm_mean else "srm"


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    inter_w = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    inter_h = max(0, min(ay + ah, by + bh) - max(ay, by))
    intersection = inter_w * inter_h
    if intersection == 0:
        return 0.0
    return intersection / (aw * ah + bw * bh - intersection)
