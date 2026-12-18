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

import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from fraudguard.pixel.base import validate_rgb
from fraudguard.schemas import EvidencePackage, ReadStatus

_MAX_CROPS = 8
_PANEL_WIDTH = 480
_PADDING = 12
_LABEL_HEIGHT = 26
_FIELD_CROP_PADDING_RATIO = 0.3
_FIELD_CROP_MIN_PADDING = 16
_FIELD_CROP_ORDER = (
    "payable_total",
    "declared_total",
    "issue_date_raw",
    "subtotal",
    "insurance_share",
    "patient_copay",
    "discount",
    "tax_and_fees",
    "non_covered_total",
    "holder_name",
    "national_id_raw",
    "invoice_number",
)


@dataclass(frozen=True)
class ReviewCrop:
    """One cropped suspicious region or important field for the VLM-B sheet."""

    label: str
    evidence_id: str
    code: str
    bbox: tuple[int, int, int, int]
    field_name: str | None = None


@dataclass(frozen=True)
class VLMReviewInput:
    """Everything VLM-B needs: package text, labelled image sheet and crop metadata."""

    package: EvidencePackage
    review_text: str
    sheet_png: bytes
    panels: list[str] = field(default_factory=list)
    crops: list[ReviewCrop] = field(default_factory=list)
    review_key: str = ""


def build_review_text(package: EvidencePackage) -> str:
    """Serialize the EvidencePackage as prompt text for VLM-B."""
    return json.dumps(package.model_dump(mode="json"), ensure_ascii=False, indent=2)


def _stable_review_payload(payload: dict[str, object]) -> dict[str, object]:
    """Project the package onto run-independent, meaningful review inputs."""
    evidence: list[dict[str, object]] = []
    raw_evidence = payload.get("classical_evidence")
    if isinstance(raw_evidence, list):
        for raw_item in raw_evidence:
            if not isinstance(raw_item, dict):
                continue
            if raw_item.get("code") == "L0_DUPLICATE_CANDIDATE":
                # Archive state must not change which demo sidecar replays.
                continue
            item = {
                key: value
                for key, value in raw_item.items()
                if key != "image_artifact_path"
            }
            raw_metrics = item.get("raw_metrics")
            if isinstance(raw_metrics, dict):
                item["raw_metrics"] = {
                    key: value
                    for key, value in raw_metrics.items()
                    if "path" not in key.lower()
                    and key not in {"filename", "doc_id"}
                }
            evidence.append(item)
    raw_quality = payload.get("image_quality")
    quality: dict[str, object] = {}
    if isinstance(raw_quality, dict):
        quality = {
            key: value
            for key, value in raw_quality.items()
            if key not in {"heatmap_path", "overlay_path"}
        }
    return {
        "extraction": payload.get("extraction"),
        "audit_checks": payload.get("audit_checks") or [],
        "missing_checks": payload.get("missing_checks") or [],
        "analysis_coverage": payload.get("analysis_coverage"),
        "classical_evidence": evidence,
        "image_quality": quality,
    }


def review_key_from_payload(payload: dict[str, object]) -> str:
    """Return the stable mock replay key for a review package payload."""
    stable = _stable_review_payload(payload)
    canonical = json.dumps(
        stable,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def stable_review_key(package: EvidencePackage) -> str:
    """Stable content key for VLM-B mock replay (independent of analysis_id)."""
    return review_key_from_payload(package.model_dump(mode="json"))


def extract_review_payload(user_prompt: str) -> dict[str, object] | None:
    """Extract the EvidencePackage JSON embedded in a VLM-B user prompt."""
    start = user_prompt.find("{")
    if start == -1:
        return None
    try:
        payload, _ = json.JSONDecoder().raw_decode(user_prompt[start:])
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def collect_review_crops(
    package: EvidencePackage,
    rgb: np.ndarray,
    *,
    max_crops: int = _MAX_CROPS,
) -> list[ReviewCrop]:
    """Collect clamped field and evidence bboxes into crop regions of the image.

    Important field crops (amounts/date first, taken from
    ``extraction.field_metadata``) come first and, when evidence crops also
    exist, at most half of the budget goes to fields so suspicious detector
    candidate regions remain visible to VLM-B. Boxes are clamped to image
    dimensions and deduplicated.
    """
    validate_rgb(rgb)
    if max_crops <= 0:
        return []
    height, width = rgb.shape[:2]
    metadata = (
        package.extraction.field_metadata
        if package.extraction is not None
        else {}
    )
    ordered_field_names = [
        name for name in _FIELD_CROP_ORDER if name in metadata
    ]
    ordered_field_names.extend(
        sorted(name for name in metadata if name not in _FIELD_CROP_ORDER)
    )
    field_candidates: list[ReviewCrop] = []
    seen_field_boxes: set[tuple[int, int, int, int]] = set()
    for field_name in ordered_field_names:
        field = metadata[field_name]
        if field.read_status is ReadStatus.MISSING:
            continue
        bbox = field.padded_bbox_pixels(
            width,
            height,
            padding_ratio=_FIELD_CROP_PADDING_RATIO,
            min_padding=_FIELD_CROP_MIN_PADDING,
        )
        if bbox is None or bbox in seen_field_boxes:
            continue
        seen_field_boxes.add(bbox)
        field_candidates.append(
            ReviewCrop(
                label=f"field:{field_name}",
                evidence_id=f"field:{field_name}",
                code="FIELD_METADATA",
                bbox=bbox,
                field_name=field_name,
            )
        )

    evidence_candidates: list[ReviewCrop] = []
    seen_evidence_boxes: set[tuple[int, int, int, int]] = set()
    for item in package.classical_evidence:
        if item.bbox is None or item.source in {
            "vlm_a_crop_reread",
            "pixel_text_fields",
        }:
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
        if clamped in seen_evidence_boxes:
            continue
        seen_evidence_boxes.add(clamped)
        evidence_candidates.append(
            ReviewCrop(
                label=f"crop:{item.evidence_id}",
                evidence_id=item.evidence_id,
                code=item.code,
                bbox=clamped,
            )
        )

    field_limit = (
        max(1, max_crops // 2)
        if field_candidates and evidence_candidates
        else max_crops
    )
    selected = field_candidates[:field_limit]
    if len(selected) >= max_crops:
        return selected
    seen_boxes = {crop.bbox for crop in selected}
    for crop in evidence_candidates:
        if crop.bbox in seen_boxes:
            continue
        selected.append(crop)
        seen_boxes.add(crop.bbox)
        if len(selected) >= max_crops:
            break
    return selected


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
        review_key=stable_review_key(package),
    )
