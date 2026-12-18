"""Offline-only overlay annotation for line-consistency candidates (no VLM).

Layer 2 writes ``overlay.png`` with red hotspot boxes before line-consistency
runs. This module adds amber boxes + ``line N`` labels for auxiliary
line-consistency candidates in the offline/VLM-free path only; it does not
touch detector fusion, hotspots, policy or the VLM edition.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2

LINE_BOX_COLOR_BGR = (0, 200, 255)  # amber/orange in BGR
LINE_BOX_THICKNESS = 2


def _clamp_bbox(
    bbox: object, width: int, height: int
) -> tuple[int, int, int, int] | None:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    try:
        x, y, w, h = (int(value) for value in bbox)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    left = max(0, x)
    top = max(0, y)
    right = min(width, x + w)
    bottom = min(height, y + h)
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def annotate_overlay(
    overlay_path: Path, candidates: Sequence[Any]
) -> int:
    """Draw amber boxes for line candidates on an existing overlay PNG.

    Returns the number of drawn boxes (0 leaves the file untouched). Raises
    ``OSError`` if the overlay cannot be read/written; callers in the offline
    pipeline treat this as auxiliary and log softly.
    """
    image = cv2.imread(str(overlay_path), cv2.IMREAD_COLOR)
    if image is None:
        raise OSError(f"cannot read overlay image: {overlay_path}")
    height, width = image.shape[:2]
    drawn = 0
    for item in candidates:
        bbox = getattr(item, "bbox", None)
        clamped = _clamp_bbox(bbox, width, height)
        if clamped is None:
            continue
        x0, y0, x1, y1 = clamped
        cv2.rectangle(
            image,
            (x0, y0),
            (x1 - 1, y1 - 1),
            LINE_BOX_COLOR_BGR,
            LINE_BOX_THICKNESS,
        )
        raw_metrics = getattr(item, "raw_metrics", None)
        line_index = (
            raw_metrics.get("line_index")
            if isinstance(raw_metrics, dict)
            else None
        )
        label = f"line {line_index}" if line_index is not None else "candidate"
        cv2.putText(
            image,
            label,
            (x0, max(12, y0 - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            LINE_BOX_COLOR_BGR,
            1,
            cv2.LINE_AA,
        )
        drawn += 1
    if drawn == 0:
        return 0
    if not cv2.imwrite(str(overlay_path), image):
        raise OSError(f"failed to write overlay image: {overlay_path}")
    return drawn
