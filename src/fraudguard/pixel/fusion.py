"""Layer 2 pixel forensics: fuse detector heatmaps and extract hotspots."""

from __future__ import annotations

import cv2
import numpy as np

from fraudguard.schemas import Hotspot, PixelForensicsResult

ELA_WEIGHT = 0.6
SRM_WEIGHT = 0.4
NMS_IOU_THRESHOLD = 0.3
MAX_HOTSPOTS = 3
_ABSOLUTE_THRESHOLD = 0.45
_MIN_HOTSPOT_SCORE = 40.0
_MIN_AREA_FLOOR = 64
_MIN_AREA_FRACTION = 0.0005
_AGREE_THRESHOLD = 0.5


def fuse(
    ela: PixelForensicsResult, srm: PixelForensicsResult
) -> tuple[np.ndarray, list[Hotspot], float]:
    """Merge ELA and SRM heatmaps into a fused heatmap, hotspots and a risk score.

    ``heat = clip(0.6 * ELA + 0.4 * SRM, 0, 1)``. A fixed calibrated threshold
    ``heat >= 0.45`` forms connected components (no image-relative percentile,
    so a re-saved edit cannot fragment its own region and ordinary text edges
    in SRM do not become hotspots). Components smaller than
    ``max(64, 0.0005 * H * W)`` pixels or with
    ``score = 100 * min(1, mean(heat[bbox])) < 40`` are ignored. Each remaining
    component becomes a hotspot with method ``"fusion"`` when both detector
    means in the bbox are >= 0.5, otherwise ``"ela"`` or ``"srm"`` (whichever
    mean is larger; ties go to ``"ela"``). Overlapping candidates (IoU > 0.3)
    are suppressed by score, keeping at most three.
    ``pixel_risk = 100 * clip(0.5 * (top score / 100) + 0.5 * mean(heat), 0, 1)``,
    or 0.0 when there is no hotspot.
    """
    if ela.heatmap.shape != srm.heatmap.shape:
        raise ValueError("ELA and SRM heatmaps must have the same shape")

    heat = np.clip(
        ELA_WEIGHT * ela.heatmap + SRM_WEIGHT * srm.heatmap, 0.0, 1.0
    ).astype(np.float32)
    height, width = heat.shape
    mask = (heat >= _ABSOLUTE_THRESHOLD).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_area = max(float(_MIN_AREA_FLOOR), _MIN_AREA_FRACTION * height * width)

    candidates: list[Hotspot] = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        if area < min_area:
            continue
        region = (slice(y, y + h), slice(x, x + w))
        score = 100.0 * min(1.0, float(heat[region].mean()))
        if score < _MIN_HOTSPOT_SCORE:
            continue
        ela_mean = float(ela.heatmap[region].mean())
        srm_mean = float(srm.heatmap[region].mean())
        candidates.append(
            Hotspot(
                bbox=(x, y, w, h),
                score=score,
                method=_method(ela_mean, srm_mean),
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


def _method(ela_mean: float, srm_mean: float) -> str:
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
