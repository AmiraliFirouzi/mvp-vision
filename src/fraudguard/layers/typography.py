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

import io
import json
import logging
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fraudguard.schemas import CheckStatus, Finding, Severity, StrictModel
from fraudguard.vlm.base import VLMClient

logger = logging.getLogger(__name__)

_MAX_LINES = 24
_MIN_LINE_HEIGHT = 8
_MAX_LINE_HEIGHT = 140
_MIN_INK_PIXELS = 25
_SHEET_LINE_WIDTH = 900
_PAIR_MAX_WIDTH = 1600
_PAIR_MIN_SCALE = 2.0
_PAIR_MAX_SCALE = 4.0
_CONFIDENCE_FLOOR = 0.5
_HIGH_CONFIDENCE = 0.6

LOCATOR_PROMPT = (
    "این تصویر یک کانتکت‌شیت از خطوط متن یک سند است؛ هر خط با برچسب قرمز L1، L2، ... "
    "شماره‌گذاری شده است. فقط JSON برگردان.\n"
    "1) holder_line: شماره خطی که «مقدار نام کامل بیمار/بیمه‌شده/صاحب سند» در آن نوشته "
    "شده است.\n"
    "2) reference_line: شماره یک خط دیگر که حاوی یک «مقدار متنی معمولی چندکلمه‌ای» از "
    "همان سند است (مثلاً نوع سند، نام پزشک یا شرح خدمات؛ نه خط کد ملی، نه خط تاریخ/شماره "
    "و نه عنوان). اگر چند گزینه هست، خطی را انتخاب کن که چند کلمه متنی دارد و نزدیک "
    "خط نام است.\n"
    'خروجی: {"holder_line": "L?", "reference_line": "L?", "confidence": 0}'
)

COMPARATOR_PROMPT = (
    "تصویر شامل دو نوار بریده‌شده از یک سند چاپی است که با مقیاس یکسان بزرگ شده‌اند: "
    "نوار بالا (A) و نوار پایین (B). در نوار A مقدار نام بیمار/صاحب سند و در نوار B یک "
    "مقدار متنی معمولی دیگر از همان سند است. آیا مقدار نام در نوار A از نظر فونت "
    "(خانواده/شکل حروف)، اندازه و ضخامت قلم با مقدار معمولی نوار B یکسان است یا متفاوت؟ "
    "برچسب‌های پررنگ را با مقدارها مقایسه نکن. فقط JSON برگردان: "
    '{"same_font": true, "same_size": true, "same_weight": true, "confidence": 0, '
    '"difference": "none|font|size|weight|multiple", "evidence_fa": "توضیح کوتاه"}'
)


class _LocatorResponse(StrictModel):
    holder_line: int | str | None = None
    reference_line: int | str | None = None
    confidence: float | int | None = None


class _ComparisonResponse(StrictModel):
    same_font: bool = True
    same_size: bool = True
    same_weight: bool = True
    confidence: float | int | None = None
    difference: str = "none"
    evidence_fa: str = ""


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


def _label_font() -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=20)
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


def build_pair_image(
    rgb: np.ndarray,
    holder_box: tuple[int, int, int, int],
    reference_box: tuple[int, int, int, int],
) -> bytes:
    """Stack the holder-name and reference line crops using the same scale."""
    image = Image.fromarray(rgb, mode="RGB")
    crops = [_safe_crop(image, holder_box), _safe_crop(image, reference_box)]
    max_width = max(crop.width for crop in crops)
    scale = min(_PAIR_MAX_SCALE, max(_PAIR_MIN_SCALE, _PAIR_MAX_WIDTH / max(1, max_width)))
    scaled = [
        crop.resize(
            (max(1, int(crop.width * scale)), max(1, int(crop.height * scale))),
            Image.Resampling.LANCZOS,
        )
        for crop in crops
    ]
    width = max(crop.width for crop in scaled) + 40
    height = sum(crop.height for crop in scaled) + 70
    canvas = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(canvas)
    y = 10
    for index, crop in enumerate(scaled):
        canvas.paste(crop, (20, y))
        y += crop.height + 15
        if index == 0:
            draw.rectangle([10, y, width - 10, y + 2], fill="black")
            y += 12
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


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
) -> tuple[CheckStatus, list[Finding]]:
    """Return ``(status, findings)`` for the focused identity typography pass.

    At most one ``L3_NAME_FONT_MISMATCH`` finding is returned. ``ERROR`` marks a
    failed pass (bad image, invalid model output, VLM error), ``NOT_APPLICABLE``
    marks a document without two comparable text lines, ``PASSED`` a completed
    pass without a reliable mismatch, and ``FOUND`` a confirmed mismatch.
    """
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
    except Exception:
        logger.warning("typography pass skipped: cannot decode image")
        return CheckStatus.ERROR, []
    try:
        boxes = segment_text_lines(rgb)
    except Exception:
        logger.exception("typography pass skipped: line segmentation failed")
        return CheckStatus.ERROR, []
    if len(boxes) < 2:
        return CheckStatus.NOT_APPLICABLE, []
    try:
        sheet = build_line_contact_sheet(rgb, boxes)
    except Exception:
        logger.exception("typography pass skipped: contact sheet build failed")
        return CheckStatus.ERROR, []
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
        return CheckStatus.ERROR, []
    _trace_call(trace, "typography_locator", client, response=locator_raw)
    try:
        locator = _LocatorResponse.model_validate(_parse_json(locator_raw))
    except (ValueError, TypeError) as exc:
        logger.warning("typography locator skipped (%s): %s", client.model, exc)
        return CheckStatus.ERROR, []
    holder_index = _parse_line_index(locator.holder_line, line_count=len(boxes))
    reference_index = _parse_line_index(locator.reference_line, line_count=len(boxes))
    if holder_index is None or reference_index is None or holder_index == reference_index:
        return CheckStatus.NOT_APPLICABLE, []
    try:
        pair = build_pair_image(rgb, boxes[holder_index - 1], boxes[reference_index - 1])
    except Exception:
        logger.exception("typography pass skipped: pair image build failed")
        return CheckStatus.ERROR, []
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
        return CheckStatus.ERROR, []
    _trace_call(trace, "typography_comparator", client, response=comparator_raw)
    try:
        comparison = _ComparisonResponse.model_validate(_parse_json(comparator_raw))
    except (ValueError, TypeError) as exc:
        logger.warning("typography comparator skipped (%s): %s", client.model, exc)
        return CheckStatus.ERROR, []
    mismatch = (
        not comparison.same_font
        or not comparison.same_size
        or not comparison.same_weight
        or comparison.difference in {"font", "size", "weight", "multiple"}
    )
    confidence = _normalize_confidence(comparison.confidence)
    if not mismatch or confidence < _CONFIDENCE_FLOOR:
        return CheckStatus.PASSED, []
    severity = Severity.HIGH if confidence >= _HIGH_CONFIDENCE else Severity.MEDIUM
    evidence_summary = comparison.evidence_fa.strip()[:400]
    detail = (
        f"در بازرسی متمرکز تایپوگرافی، مقدار نام در خط {holder_index} با مقدار متنی "
        f"مرجع در خط {reference_index} از نظر فونت/اندازه/ضخامت متفاوت تشخیص داده شد "
        f"(تفاوت: {comparison.difference})"
    )
    if evidence_summary:
        detail += f"؛ {evidence_summary}"
    return CheckStatus.FOUND, [
        Finding(
            code="L3_NAME_FONT_MISMATCH",
            severity=severity,
            title_fa="ناهمگونی فونت یا اندازه نام/کد ملی",
            detail_fa=detail,
            evidence={
                "anomaly_code": "NAME_FONT_MISMATCH",
                "source": "typography_pass",
                "holder_line": holder_index,
                "reference_line": reference_index,
                "same_font": comparison.same_font,
                "same_size": comparison.same_size,
                "same_weight": comparison.same_weight,
                "difference": comparison.difference,
                "confidence": round(confidence, 2),
                "location_hint": f"خط {holder_index} در برابر خط {reference_index}",
            },
            layer=3,
        )
    ]
