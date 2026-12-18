"""Offline-only overlay annotation for line-consistency candidates (no VLM).

Layer 2 writes ``overlay.png`` with red hotspot boxes before line-consistency
runs. This module adds amber boxes + ``line N`` labels for auxiliary
line-consistency candidates in the offline/VLM-free path only, and renders
crisp downscaled PNG previews for the dashboard so thin boxes stay visible
(ADR-102/103). It does not touch detector fusion, hotspots, policy or the VLM
edition.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

LINE_BOX_COLOR_BGR = (0, 200, 255)  # amber/orange in BGR
HOTSPOT_COLOR_BGR = (0, 0, 255)  # red in BGR, matches layer2 _BOX_COLOR
PREVIEW_MAX_WIDTH = 900
PREVIEW_MAX_HEIGHT = 1200
PREVIEW_BOX_THICKNESS = 4
PREVIEW_LABEL_SCALE = 0.75
PREVIEW_LABEL_THICKNESS = 2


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


def _artifact_box_thickness(width: int, height: int) -> int:
    return max(2, int(round(min(width, height) / 700.0)))


def _artifact_label_scale(width: int, height: int) -> float:
    return float(min(1.0, max(0.45, min(width, height) / 1500.0)))


def _line_label(item: Any) -> str:
    raw_metrics = getattr(item, "raw_metrics", None)
    line_index = (
        raw_metrics.get("line_index") if isinstance(raw_metrics, dict) else None
    )
    return f"line {line_index}" if line_index is not None else "candidate"


def _draw_label(
    image: np.ndarray,
    text: str,
    origin: tuple[int, int],
    color: tuple[int, int, int],
    *,
    font_scale: float,
    thickness: int,
) -> None:
    cv2.putText(
        image,
        text,
        origin,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (0, 0, 0),
        thickness + 2,
        cv2.LINE_AA,
    )
    cv2.putText(
        image,
        text,
        origin,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        color,
        thickness,
        cv2.LINE_AA,
    )


def annotate_overlay(
    overlay_path: Path, candidates: Sequence[Any]
) -> int:
    """Draw amber boxes for line candidates on an existing overlay PNG.

    Box thickness/font scale grow with image size so boxes remain visible on
    high-resolution scans. Returns the number of drawn boxes (0 leaves the
    file untouched). Raises ``OSError`` if the overlay cannot be read/written;
    callers in the offline pipeline treat this as auxiliary and log softly.
    """
    image = cv2.imread(str(overlay_path), cv2.IMREAD_COLOR)
    if image is None:
        raise OSError(f"cannot read overlay image: {overlay_path}")
    height, width = image.shape[:2]
    thickness = _artifact_box_thickness(width, height)
    font_scale = _artifact_label_scale(width, height)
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
            thickness,
        )
        _draw_label(
            image,
            _line_label(item),
            (x0, max(12, y0 - 4)),
            LINE_BOX_COLOR_BGR,
            font_scale=font_scale,
            thickness=1,
        )
        drawn += 1
    if drawn == 0:
        return 0
    if not cv2.imwrite(str(overlay_path), image):
        raise OSError(f"failed to write overlay image: {overlay_path}")
    return drawn


def _scale_clamped_bbox(
    clamped: tuple[int, int, int, int],
    scale_x: float,
    scale_y: float,
    width: int,
    height: int,
) -> tuple[int, int, int, int] | None:
    x0, y0, x1, y1 = clamped
    left = max(0, min(width - 1, int(round(x0 * scale_x))))
    top = max(0, min(height - 1, int(round(y0 * scale_y))))
    right = max(left + 1, min(width, int(round(x1 * scale_x))))
    bottom = max(top + 1, min(height, int(round(y1 * scale_y))))
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def render_overlay_preview(
    base_path: Path,
    *,
    hotspots: Sequence[Any] = (),
    line_candidates: Sequence[Any] = (),
    max_width: int = PREVIEW_MAX_WIDTH,
    max_height: int = PREVIEW_MAX_HEIGHT,
) -> bytes:
    """Return crisp PNG preview bytes with scaled, visibly thick boxes.

    The base image is downscaled to fit ``max_width``/``max_height`` and all
    hotspot/line-candidate boxes are redrawn at preview scale (thickness 4,
    outlined labels) so thin full-resolution boxes cannot vanish in the
    dashboard. Raises ``OSError`` if the base cannot be read or encoded.
    """
    try:
        with Image.open(base_path) as image:
            rgb = image.convert("RGB")
            original_width, original_height = rgb.size
            if original_width <= 0 or original_height <= 0:
                raise OSError("empty preview source")
            scale = min(
                max_width / float(original_width),
                max_height / float(original_height),
                1.0,
            )
            preview_width = max(1, int(round(original_width * scale)))
            preview_height = max(1, int(round(original_height * scale)))
            if (preview_width, preview_height) != (original_width, original_height):
                rgb = rgb.resize(
                    (preview_width, preview_height), Image.Resampling.LANCZOS
                )
            array = np.asarray(rgb, dtype=np.uint8)
    except OSError:
        raise
    except Exception as exc:
        raise OSError(f"cannot read preview source: {base_path}") from exc

    canvas = cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
    scale_x = preview_width / float(original_width)
    scale_y = preview_height / float(original_height)

    for hotspot in hotspots:
        clamped = _clamp_bbox(
            getattr(hotspot, "bbox", None), original_width, original_height
        )
        if clamped is None:
            continue
        scaled = _scale_clamped_bbox(
            clamped, scale_x, scale_y, preview_width, preview_height
        )
        if scaled is None:
            continue
        left, top, right, bottom = scaled
        cv2.rectangle(
            canvas,
            (left, top),
            (right - 1, bottom - 1),
            HOTSPOT_COLOR_BGR,
            PREVIEW_BOX_THICKNESS,
        )
        score = getattr(hotspot, "score", None)
        if isinstance(score, (int, float)):
            _draw_label(
                canvas,
                f"{float(score):.0f}",
                (left, max(14, top - 6)),
                HOTSPOT_COLOR_BGR,
                font_scale=PREVIEW_LABEL_SCALE,
                thickness=PREVIEW_LABEL_THICKNESS,
            )

    for item in line_candidates:
        clamped = _clamp_bbox(
            getattr(item, "bbox", None), original_width, original_height
        )
        if clamped is None:
            continue
        scaled = _scale_clamped_bbox(
            clamped, scale_x, scale_y, preview_width, preview_height
        )
        if scaled is None:
            continue
        left, top, right, bottom = scaled
        cv2.rectangle(
            canvas,
            (left, top),
            (right - 1, bottom - 1),
            LINE_BOX_COLOR_BGR,
            PREVIEW_BOX_THICKNESS,
        )
        _draw_label(
            canvas,
            _line_label(item),
            (left, max(14, top - 6)),
            LINE_BOX_COLOR_BGR,
            font_scale=PREVIEW_LABEL_SCALE,
            thickness=PREVIEW_LABEL_THICKNESS,
        )

    ok, encoded = cv2.imencode(".png", canvas)
    if not ok:
        raise OSError("failed to encode overlay preview")
    return encoded.tobytes()
