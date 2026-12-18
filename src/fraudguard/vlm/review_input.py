"""Build the complete input bundle for VLM-B (zero-training plan §8.2).

VLM-B must receive the standard :class:`EvidencePackage` together with the
original image, crops of suspicious regions, heatmap/overlay panels, Python
audit results, failed/missing checks and each method's limitations. The current
``VLMClient`` contract accepts one image per call, so panels are composed into
one deterministic review-sheet PNG and the package is serialized as JSON text
that includes ``audit_checks``, ``missing_checks``, ``classical_evidence``
(applicability/limitations) and ``archive_matches`` (ADR-063).
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from fraudguard.pixel.base import validate_rgb
from fraudguard.schemas import EvidencePackage

_MAX_CROPS = 4
_PANEL_WIDTH = 480
_PADDING = 12
_LABEL_HEIGHT = 26


@dataclass(frozen=True)
class ReviewCrop:
    """One cropped suspicious region included in the VLM-B review sheet."""

    label: str
    evidence_id: str
    code: str
    bbox: tuple[int, int, int, int]


@dataclass(frozen=True)
class VLMReviewInput:
    """Everything VLM-B needs: package text, labelled image sheet and crop metadata."""

    package: EvidencePackage
    review_text: str
    sheet_png: bytes
    panels: list[str] = field(default_factory=list)
    crops: list[ReviewCrop] = field(default_factory=list)


def build_review_text(package: EvidencePackage) -> str:
    """Serialize the EvidencePackage as prompt text for VLM-B."""
    return json.dumps(package.model_dump(mode="json"), ensure_ascii=False, indent=2)


def collect_review_crops(
    package: EvidencePackage,
    rgb: np.ndarray,
    *,
    max_crops: int = _MAX_CROPS,
) -> list[ReviewCrop]:
    """Clamp and deduplicate evidence bboxes into crop regions of the original image."""
    validate_rgb(rgb)
    height, width = rgb.shape[:2]
    crops: list[ReviewCrop] = []
    seen: set[tuple[int, int, int, int]] = set()
    for item in package.classical_evidence:
        if item.bbox is None:
            continue
        x, y, w, h = item.bbox
        if x >= width or y >= height:
            continue
        left = max(0, x)
        top = max(0, y)
        right = min(width, x + w)
        bottom = min(height, y + h)
        crop_width = right - left
        crop_height = bottom - top
        if crop_width <= 0 or crop_height <= 0:
            continue
        clamped = (left, top, crop_width, crop_height)
        if clamped in seen:
            continue
        seen.add(clamped)
        crops.append(
            ReviewCrop(
                label=f"crop:{item.evidence_id}",
                evidence_id=item.evidence_id,
                code=item.code,
                bbox=clamped,
            )
        )
        if len(crops) >= max_crops:
            break
    return crops


def _decode_image(data: bytes) -> Image.Image | None:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.convert("RGB")
    except Exception:
        return None


def _read_image_file(path: Path | str | None) -> bytes | None:
    if path is None:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        return None
    try:
        return file_path.read_bytes()
    except OSError:
        return None


def _fit_panel(image: Image.Image, width: int = _PANEL_WIDTH) -> Image.Image:
    if image.width <= 0 or image.height <= 0:
        return Image.new("RGB", (width, 1), "white")
    scale = min(1.0, width / image.width)
    size = (
        max(1, int(round(image.width * scale))),
        max(1, int(round(image.height * scale))),
    )
    return image.resize(size, Image.Resampling.LANCZOS)


def build_review_sheet(
    rgb: np.ndarray,
    *,
    overlay_png: bytes | None = None,
    heatmap_png: bytes | None = None,
    mask_png: bytes | None = None,
    crops: list[ReviewCrop] | None = None,
    columns: int = 2,
) -> tuple[bytes, list[str]]:
    """Compose original/overlay/heatmap/mask/crop panels into one labelled PNG sheet."""
    validate_rgb(rgb)
    panels: list[tuple[str, Image.Image]] = [("ORIGINAL", Image.fromarray(rgb))]
    labels = ["original"]
    overlay_img = _decode_image(overlay_png) if overlay_png else None
    if overlay_img is not None:
        panels.append(("OVERLAY", overlay_img))
        labels.append("overlay")
    heatmap_img = _decode_image(heatmap_png) if heatmap_png else None
    if heatmap_img is not None:
        panels.append(("HEATMAP", heatmap_img))
        labels.append("heatmap")
    mask_img = _decode_image(mask_png) if mask_png else None
    if mask_img is not None:
        height, width = rgb.shape[:2]
        mask_l = mask_img.convert("L").resize((width, height), Image.Resampling.NEAREST)
        mask_bool = np.asarray(mask_l) > 127
        colored = np.zeros_like(rgb)
        colored[mask_bool] = (255, 60, 60)
        panels.append(("DOCTAMPER_MASK (red=candidate)", Image.fromarray(colored)))
        labels.append("doctamper_mask")
    for crop in crops or []:
        x, y, w, h = crop.bbox
        crop_img = Image.fromarray(rgb[y : y + h, x : x + w])
        panels.append((f"CROP {crop.label} ({x},{y},{w},{h})", crop_img))
        labels.append(crop.label)

    fitted = [(label, _fit_panel(image)) for label, image in panels]
    columns = max(1, min(columns, len(fitted)))
    rows = (len(fitted) + columns - 1) // columns
    cell_width = max(image.width for _, image in fitted)
    row_heights: list[int] = []
    for row in range(rows):
        row_items = fitted[row * columns : (row + 1) * columns]
        row_heights.append(max(image.height for _, image in row_items))
    sheet_width = _PADDING + columns * (cell_width + _PADDING)
    sheet_height = _PADDING + sum(
        _LABEL_HEIGHT + height + _PADDING for height in row_heights
    )
    sheet = Image.new("RGB", (sheet_width, max(1, sheet_height)), "white")
    draw = ImageDraw.Draw(sheet)
    y_cursor = _PADDING
    for row in range(rows):
        row_items = fitted[row * columns : (row + 1) * columns]
        for col, (label, image) in enumerate(row_items):
            x_cursor = _PADDING + col * (cell_width + _PADDING)
            draw.text((x_cursor, y_cursor), label[:60], fill="black")
            sheet.paste(image, (x_cursor, y_cursor + _LABEL_HEIGHT))
        y_cursor += _LABEL_HEIGHT + row_heights[row] + _PADDING
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    return buffer.getvalue(), labels


def prepare_vlm_review_input(
    *,
    package: EvidencePackage,
    rgb: np.ndarray,
    heatmap_file: Path | str | None = None,
    overlay_file: Path | str | None = None,
    mask_file: Path | str | None = None,
) -> VLMReviewInput:
    """Build the full VLM-B input bundle: text package + labelled review sheet."""
    crops = collect_review_crops(package, rgb)
    sheet_png, panels = build_review_sheet(
        rgb,
        overlay_png=_read_image_file(overlay_file),
        heatmap_png=_read_image_file(heatmap_file),
        mask_png=_read_image_file(mask_file),
        crops=crops,
    )
    return VLMReviewInput(
        package=package,
        review_text=build_review_text(package),
        sheet_png=sheet_png,
        panels=panels,
        crops=crops,
    )
