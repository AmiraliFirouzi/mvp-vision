"""Focused identity typography inspection pass (ADR-037).

The main VLM call sees the whole document, which may be too large or busy for
subtle font/size differences around the holder name. This optional second-opinion
pass segments text lines deterministically, builds a labelled contact sheet for
the VLM to pick the holder-name line and a reference line, crops only those two
lines at the same scale, and asks the VLM to compare their typography.

Every failure (corrupt image, too few lines, invalid JSON, VLM error, offline
client) stays soft so the main analysis never breaks, and the returned
``CheckStatus`` distinguishes a failed/inapplicable/clean pass from a found
mismatch (ADR-054).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import Field

from fraudguard.schemas import CheckStatus, Finding, Severity, StrictModel
from fraudguard.vlm.base import VLMClient

logger = logging.getLogger(__name__)

_MAX_LINES = 24
_MAX_REFERENCE_LINES = 2
_MIN_LINE_HEIGHT = 8
_MAX_LINE_HEIGHT = 140
_MIN_INK_PIXELS = 25
_SHEET_LINE_WIDTH = 900
_PAIR_MAX_WIDTH = 1600
_PAIR_MIN_SCALE = 2.0
_PAIR_MAX_SCALE = 4.0
_CONFIDENCE_FLOOR = 0.5
_HIGH_CONFIDENCE = 0.6
_LINE_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

LOCATOR_PROMPT = (
    "این تصویر یک کانتکت‌شیت از خطوط متن یک سند است؛ هر خط با برچسب قرمز L1، L2، ... "
    "شماره‌گذاری شده است. فقط JSON برگردان.\n"
    "1) holder_line: شماره خطی که «مقدار نام کامل بیمار/بیمه‌شده/صاحب سند» در آن نوشته "
    "شده است.\n"
    "2) reference_lines: فهرست یک یا دو شماره خط (به‌ترتیب اولویت) که هرکدام حاوی یک "
    "«مقدار متنی معمولی چندکلمه‌ای» از همان سند است (مثلاً نوع سند، نام پزشک یا شرح "
    "خدمات؛ نه خط کد ملی، نه خط تاریخ/شماره، نه خط عمدتاً عددی، نه ردیف جدول و نه عنوان). "
    "خطوطی را انتخاب کن که متن پیوسته و خوانا دارند و از نظر فاصله نزدیک خط نام هستند.\n"
    'خروجی: {"holder_line": "L?", "reference_lines": ["L?", "L?"], "confidence": 0}'
)

COMPARATOR_PROMPT = (
    "تصویر شامل نوارهای بریده‌شده از یک سند چاپی است که با مقیاس یکسان بزرگ شده‌اند و با "
    "برچسب‌های قرمز A، B، C، ... مشخص شده‌اند: نوار A مقدار نام بیمار/صاحب سند و "
    "نوارهای B و C (و بیشتر) یک یا دو مقدار متنی معمولی دیگر از همان سند هستند. "
    "برچسب‌های قرمز را با مقدارها مقایسه نکن. آیا مقدار نام در نوار A از نظر فونت "
    "(خانواده/شکل حروف)، اندازه (ارتفاع و عرض حروف) و ضخامت قلم با مقدارهای معمولی "
    "نوارهای مرجع یکسان است یا متفاوت؟ به تفاوت سبک کلی چاپ، گردی یا تیزی گوشه‌ها و "
    "وزن/تیرگی حروف دقت کن. اگر A با هر یک از نوارهای مرجع تفاوت محسوس دارد، همان را در "
    "same_font/same_size/same_weight و difference مشخص کن و برچسب نوار(های) متفاوت را در "
    "differing_lines بنویس؛ فقط اگر A با همهٔ نوارهای مرجع یکسان به نظر می‌رسد همه را true "
    "بگذار و differing_lines را خالی بگذار. اگر مطمئن نیستی confidence را پایین بده. "
    "فقط JSON برگردان: "
    '{"same_font": true, "same_size": true, "same_weight": true, "confidence": 0, '
    '"difference": "none|font|size|weight|multiple", "differing_lines": [], '
    '"evidence_fa": "توضیح کوتاه"}'
)
LOCATOR_PROMPT_VERSION = hashlib.sha256(LOCATOR_PROMPT.encode("utf-8")).hexdigest()[:12]
COMPARATOR_PROMPT_VERSION = hashlib.sha256(
    COMPARATOR_PROMPT.encode("utf-8")
).hexdigest()[:12]


class _LocatorResponse(StrictModel):
    holder_line: int | str | None = None
    reference_line: int | str | None = None
    reference_lines: list[int | str | None] | int | str | None = None
    confidence: float | int | None = None


class _ComparisonResponse(StrictModel):
    same_font: bool = True
    same_size: bool = True
    same_weight: bool = True
    confidence: float | int | None = None
    difference: str = "none"
    evidence_fa: str = ""
    differing_lines: list[str] | None = Field(default=None)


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


def _safe_crop(
    image: Image.Image, box: tuple[int, int, int, int], padding: int = 4
) -> Image.Image:
    x0, y0, x1, y1 = box
    return image.crop(
        (
            max(0, x0 - padding),
            max(0, y0 - padding),
            min(image.width, x1 + padding + 1),
            min(image.height, y1 + padding + 1),
        )
    )


def _label_font(size: int = 20) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def build_line_contact_sheet(
    rgb: np.ndarray, boxes: list[tuple[int, int, int, int]]
) -> bytes:
    """Render numbered line crops (``L1``, ``L2``, ...) into a PNG contact sheet."""
    image = Image.fromarray(rgb, mode="RGB")
    crops: list[Image.Image] = []
    for box in boxes:
        crop = _safe_crop(image, box)
        scale = min(3.0, max(1.0, _SHEET_LINE_WIDTH / max(1, crop.width)))
        crops.append(
            crop.resize(
                (int(crop.width * scale), int(crop.height * scale)),
                Image.Resampling.LANCZOS,
            )
        )
    label_width = 64
    gap = 10
    width = max((crop.width for crop in crops), default=200) + label_width + 20
    height = sum(crop.height for crop in crops) + gap * (len(crops) + 1)
    sheet = Image.new("RGB", (width, max(height, 40)), "white")
    draw = ImageDraw.Draw(sheet)
    font = _label_font()
    y = gap
    for index, crop in enumerate(crops, 1):
        draw.text((6, y + 2), f"L{index}", font=font, fill=(200, 0, 0))
        sheet.paste(crop, (label_width, y))
        separator_y = y + crop.height + gap // 2
        draw.line([(0, separator_y), (width, separator_y)], fill=(180, 180, 180), width=1)
        y += crop.height + gap
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    return buffer.getvalue()


def build_comparison_image(
    rgb: np.ndarray,
    holder_box: tuple[int, int, int, int],
    reference_boxes: list[tuple[int, int, int, int]],
) -> bytes:
    """Stack holder (A) and reference (B, C, ...) line crops at the same scale."""
    if not reference_boxes:
        raise ValueError("at least one reference box is required")
    image = Image.fromarray(rgb, mode="RGB")
    boxes = [holder_box, *reference_boxes]
    crops = [_safe_crop(image, box) for box in boxes]
    max_width = max(crop.width for crop in crops)
    scale = min(_PAIR_MAX_SCALE, max(_PAIR_MIN_SCALE, _PAIR_MAX_WIDTH / max(1, max_width)))
    scaled = [
        crop.resize(
            (max(1, int(crop.width * scale)), max(1, int(crop.height * scale))),
            Image.Resampling.LANCZOS,
        )
        for crop in crops
    ]
    gutter = 48
    margin = 12
    gap = 8
    separator_gap = 22
    width = max(crop.width for crop in scaled) + gutter + margin * 2
    height = (
        sum(crop.height for crop in scaled)
        + gap * (len(scaled) - 1)
        + separator_gap
        + margin * 2
    )
    canvas = Image.new("RGB", (max(width, 200), height), "white")
    draw = ImageDraw.Draw(canvas)
    font = _label_font(size=26)
    y = margin
    for index, crop in enumerate(scaled):
        label = _LINE_LABELS[index]
        draw.text((margin, y + 2), label, font=font, fill=(200, 0, 0))
        canvas.paste(crop, (margin + gutter, y))
        y += crop.height
        if index == 0:
            y += separator_gap // 2
            draw.line([(margin, y), (width - margin, y)], fill="black", width=2)
            y += separator_gap // 2
        elif index < len(scaled) - 1:
            y += gap
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def build_pair_image(
    rgb: np.ndarray,
    holder_box: tuple[int, int, int, int],
    reference_box: tuple[int, int, int, int],
) -> bytes:
    """Backward-compatible single-reference wrapper around ``build_comparison_image``."""
    return build_comparison_image(rgb, holder_box, [reference_box])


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
    local_max = (distance > 0) & (
        distance >= cv2.dilate(distance, np.ones((3, 3), np.uint8)) - 1e-6
    )
    stroke_widths = (
        2.0 * distance[local_max] if local_max.any() else np.zeros(1, dtype=np.float32)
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


def _compare_line_metrics(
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


def _parse_json(text: str) -> dict[str, object]:
    stripped = text.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, re.DOTALL | re.IGNORECASE)
    if fence is not None:
        stripped = fence.group(1).strip()
    payload = json.loads(stripped)
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")
    return payload


def _parse_line_index(value: object, *, line_count: int) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        index = value
    elif isinstance(value, str):
        digits = "".join(char for char in value if char.isdigit())
        if not digits:
            return None
        index = int(digits)
    else:
        return None
    if 1 <= index <= line_count:
        return index
    return None


def _reference_indices(
    locator: _LocatorResponse,
    *,
    line_count: int,
    holder_index: int,
    boxes: list[tuple[int, int, int, int]],
) -> list[int]:
    """Accept both new ``reference_lines`` and legacy single ``reference_line``.

    Candidate references whose line height is far from the holder line's height
    (e.g. merged table rows/borders or multi-line blocks) are ignored so the
    comparator is not fed a structurally different strip (ADR-067).
    """
    holder_height = max(1, boxes[holder_index - 1][3] - boxes[holder_index - 1][1] + 1)
    raw_items: list[object] = []
    if isinstance(locator.reference_lines, list):
        raw_items.extend(locator.reference_lines)
    elif locator.reference_lines is not None:
        raw_items.append(locator.reference_lines)
    if locator.reference_line is not None:
        raw_items.append(locator.reference_line)
    indices: list[int] = []
    for item in raw_items:
        index = _parse_line_index(item, line_count=line_count)
        if index is None or index == holder_index or index in indices:
            continue
        candidate = boxes[index - 1]
        candidate_height = max(1, candidate[3] - candidate[1] + 1)
        height_ratio = candidate_height / holder_height
        if not (0.6 <= height_ratio <= 1.5):
            continue
        indices.append(index)
        if len(indices) >= _MAX_REFERENCE_LINES:
            break
    return indices


def _normalize_confidence(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    confidence = float(value)
    if confidence > 1.0:
        confidence /= 100.0
    return max(0.0, min(1.0, confidence))


def _trace_call(
    trace: list[dict[str, object]] | None,
    stage: str,
    client: VLMClient,
    *,
    response: str | None = None,
    error: Exception | None = None,
) -> None:
    if trace is None:
        return
    entry: dict[str, object] = {
        "stage": stage,
        "model": client.model,
        "mock": client.is_mock,
    }
    if response is not None:
        entry["response_text"] = response
    if error is not None:
        entry["error"] = str(error)
    trace.append(entry)


def inspect_identity_typography(
    image_bytes: bytes,
    *,
    client: VLMClient,
    trace: list[dict[str, object]] | None = None,
    artifact_dir: Path | str | None = None,
) -> tuple[CheckStatus, list[Finding]]:
    """Return ``(status, findings)`` for the focused identity typography pass.

    At most one ``L3_NAME_FONT_MISMATCH`` finding is returned. ``ERROR`` marks a
    failed pass (bad image, invalid model output, VLM error), ``NOT_APPLICABLE``
    marks a document without two comparable text lines, ``PASSED`` a completed
    pass without a reliable mismatch, and ``FOUND`` a confirmed mismatch.

    When ``artifact_dir`` is provided, the contact sheet, labelled comparison
    strip (A=holder, B/C=references), deterministic line metrics and raw
    locator/comparator responses are written there for visual debugging
    (ADR-067). Artifact write failures stay soft and never fail the pass.
    """
    artifact_root = Path(artifact_dir) if artifact_dir is not None else None
    debug: dict[str, Any] = {
        "model": client.model,
        "mock": client.is_mock,
        "status": None,
        "boxes": [],
        "holder_line": None,
        "reference_lines": [],
        "locator_response": None,
        "comparison_response": None,
        "parsed_locator": None,
        "parsed_comparison": None,
        "deterministic_metrics": None,
        "artifact_files": [],
    }

    def save_bytes(filename: str, data: bytes) -> None:
        if artifact_root is None:
            return
        try:
            artifact_root.mkdir(parents=True, exist_ok=True)
            (artifact_root / filename).write_bytes(data)
        except OSError:
            logger.warning("typography artifact write failed: %s", filename)
        else:
            debug["artifact_files"].append(filename)

    def finish(
        status: CheckStatus, findings: list[Finding] | None = None
    ) -> tuple[CheckStatus, list[Finding]]:
        resolved = findings or []
        debug["status"] = status.value
        if artifact_root is not None:
            try:
                artifact_root.mkdir(parents=True, exist_ok=True)
                (artifact_root / "typography_debug.json").write_text(
                    json.dumps(debug, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                logger.warning("typography debug artifact write failed")
        return status, resolved

    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
    except Exception:
        logger.warning("typography pass skipped: cannot decode image")
        return finish(CheckStatus.ERROR)
    try:
        boxes = segment_text_lines(rgb)
    except Exception:
        logger.exception("typography pass skipped: line segmentation failed")
        return finish(CheckStatus.ERROR)
    debug["boxes"] = [
        {"line": index, "bbox": list(box)} for index, box in enumerate(boxes, 1)
    ]
    if len(boxes) < 2:
        return finish(CheckStatus.NOT_APPLICABLE)
    try:
        sheet = build_line_contact_sheet(rgb, boxes)
    except Exception:
        logger.exception("typography pass skipped: contact sheet build failed")
        return finish(CheckStatus.ERROR)
    save_bytes("contact_sheet.png", sheet)
    try:
        locator_raw = client.complete(
            image_bytes=sheet,
            mime_type="image/png",
            system_prompt="",
            user_prompt=LOCATOR_PROMPT,
        )
    except Exception as exc:
        _trace_call(trace, "typography_locator", client, error=exc)
        logger.warning("typography locator skipped (%s): %s", client.model, exc)
        return finish(CheckStatus.ERROR)
    _trace_call(trace, "typography_locator", client, response=locator_raw)
    debug["locator_response"] = locator_raw
    try:
        locator = _LocatorResponse.model_validate(_parse_json(locator_raw))
    except (ValueError, TypeError) as exc:
        logger.warning("typography locator skipped (%s): %s", client.model, exc)
        return finish(CheckStatus.ERROR)
    debug["parsed_locator"] = locator.model_dump()
    holder_index = _parse_line_index(locator.holder_line, line_count=len(boxes))
    reference_indices = (
        _reference_indices(
            locator,
            line_count=len(boxes),
            holder_index=holder_index,
            boxes=boxes,
        )
        if holder_index is not None
        else []
    )
    if holder_index is None or not reference_indices:
        return finish(CheckStatus.NOT_APPLICABLE)
    debug["holder_line"] = holder_index
    debug["reference_lines"] = reference_indices
    deterministic_metrics: dict[str, Any] | None = None
    try:
        holder_stats = _line_metrics(rgb, boxes[holder_index - 1])
        reference_stats = [
            _line_metrics(rgb, boxes[index - 1]) for index in reference_indices
        ]
        deterministic_metrics = {
            "holder": holder_stats,
            "references": [
                {"line": index, "metrics": stats}
                for index, stats in zip(reference_indices, reference_stats, strict=True)
            ],
            "comparisons": [
                _compare_line_metrics(holder_stats, stats) for stats in reference_stats
            ],
        }
        debug["deterministic_metrics"] = deterministic_metrics
    except Exception:
        logger.exception("typography deterministic metrics failed")
    try:
        pair = build_comparison_image(
            rgb,
            boxes[holder_index - 1],
            [boxes[index - 1] for index in reference_indices],
        )
    except Exception:
        logger.exception("typography pass skipped: pair image build failed")
        return finish(CheckStatus.ERROR)
    save_bytes("pair.png", pair)
    try:
        comparator_raw = client.complete(
            image_bytes=pair,
            mime_type="image/png",
            system_prompt="",
            user_prompt=COMPARATOR_PROMPT,
        )
    except Exception as exc:
        _trace_call(trace, "typography_comparator", client, error=exc)
        logger.warning("typography comparator skipped (%s): %s", client.model, exc)
        return finish(CheckStatus.ERROR)
    _trace_call(trace, "typography_comparator", client, response=comparator_raw)
    debug["comparison_response"] = comparator_raw
    try:
        comparison = _ComparisonResponse.model_validate(_parse_json(comparator_raw))
    except (ValueError, TypeError) as exc:
        logger.warning("typography comparator skipped (%s): %s", client.model, exc)
        return finish(CheckStatus.ERROR)
    debug["parsed_comparison"] = comparison.model_dump()
    valid_labels = set(_LINE_LABELS[: 1 + len(reference_indices)])
    differing_lines: list[str] = []
    for item in comparison.differing_lines or []:
        label = str(item).strip().upper()
        if (
            label in valid_labels
            and label != _LINE_LABELS[0]
            and label not in differing_lines
        ):
            differing_lines.append(label)
    mismatch = (
        not comparison.same_font
        or not comparison.same_size
        or not comparison.same_weight
        or comparison.difference in {"font", "size", "weight", "multiple"}
        or bool(differing_lines)
    )
    confidence = _normalize_confidence(comparison.confidence)
    if not mismatch or confidence < _CONFIDENCE_FLOOR:
        return finish(CheckStatus.PASSED)
    severity = Severity.HIGH if confidence >= _HIGH_CONFIDENCE else Severity.MEDIUM
    evidence_summary = comparison.evidence_fa.strip()[:400]
    if len(reference_indices) == 1:
        reference_phrase = f"در خط {reference_indices[0]}"
    else:
        reference_phrase = "در خطوط " + "، ".join(str(index) for index in reference_indices)
    detail = (
        f"در بازرسی متمرکز تایپوگرافی، مقدار نام در خط {holder_index} با مقدار متنی "
        f"مرجع {reference_phrase} از نظر فونت/اندازه/ضخامت متفاوت تشخیص داده شد "
        f"(تفاوت: {comparison.difference})"
    )
    if evidence_summary:
        detail += f"؛ {evidence_summary}"
    evidence: dict[str, Any] = {
        "anomaly_code": "NAME_FONT_MISMATCH",
        "source": "typography_pass",
        "holder_line": holder_index,
        "reference_line": reference_indices[0],
        "reference_lines": reference_indices,
        "same_font": comparison.same_font,
        "same_size": comparison.same_size,
        "same_weight": comparison.same_weight,
        "difference": comparison.difference,
        "confidence": round(confidence, 2),
        "location_hint": (
            f"خط {holder_index} در برابر خط "
            + "، ".join(str(index) for index in reference_indices)
        ),
    }
    if differing_lines:
        evidence["differing_lines"] = differing_lines
    if deterministic_metrics is not None:
        evidence["deterministic_metrics"] = deterministic_metrics
    return finish(
        CheckStatus.FOUND,
        [
            Finding(
                code="L3_NAME_FONT_MISMATCH",
                severity=severity,
                title_fa="ناهمگونی فونت یا اندازه نام/کد ملی",
                detail_fa=detail,
                evidence=evidence,
                layer=3,
            )
        ],
    )
