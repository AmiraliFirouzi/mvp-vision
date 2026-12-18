"""Auxiliary post-extraction local consistency evidence for text fields (A3).

This module compares segmented text lines around VLM-A field bboxes with the
document's other text lines using deterministic appearance and noise metrics.
It is deliberately *auxiliary*: uncalibrated candidate evidence (MEDIUM/FOUND)
is never strong policy evidence and must be interpreted by VLM-B/human review.
"""

from __future__ import annotations

import logging
from typing import Any

import cv2
import numpy as np

from fraudguard.layers import typography
from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Finding,
    InvoiceExtraction,
    ReadStatus,
    Severity,
    VerificationStatus,
)

logger = logging.getLogger(__name__)

CODE = "L2_TEXT_FIELD_CONSISTENCY"
SOURCE = "pixel_text_fields"
LINEAGE_ID = "pixel:text_fields"
TARGET_FIELDS: tuple[str, ...] = (
    "holder_name",
    "national_id_raw",
    "issue_date_raw",
    "payable_total",
)
FIELD_LABELS_FA: dict[str, str] = {
    "holder_name": "نام صاحب سند/بیمه‌شده",
    "national_id_raw": "کد ملی",
    "issue_date_raw": "تاریخ سند",
    "payable_total": "مبلغ قابل پرداخت",
}
LIMITATIONS_FA = (
    "این تحلیل فقط ناهمگونی ظاهری/نویز ناحیهٔ فیلد را با خطوط متن مرجع همان سند "
    "می‌سنجد؛ آستانه‌های آن با دادهٔ برچسب‌دار کالیبره نشده‌اند، به سبک چاپ/اسکن/"
    "فشرده‌سازی و دقت bbox وابسته است و به‌تنهایی نشانهٔ جعل نیست."
)
_METRIC_RULES: dict[str, tuple[float, float]] = {
    "glyph_height_median": (2.0, 0.35),
    "glyph_width_median": (1.5, 0.35),
    "stroke_width_median": (0.5, 0.30),
    "mean_ink_intensity": (8.0, 0.25),
    "mean_saturation": (4.0, 0.50),
    "edge_energy_p95": (20.0, 0.35),
    "noise_mad": (0.5, 0.50),
}
_MIN_REFERENCE_LINES = 3
_MIN_CANDIDATE_METRICS = 2
_ROBUST_Z = 3.0
_MATCH_PADDING_RATIO = 0.25
_MATCH_MIN_PADDING = 12


def _local_metrics(
    rgb: np.ndarray, box: tuple[int, int, int, int]
) -> dict[str, float]:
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


def _line_metrics_for(
    rgb: np.ndarray,
    box: tuple[int, int, int, int],
    cache: dict[int, dict[str, float | int]],
    index: int,
) -> dict[str, float | int]:
    if index not in cache:
        metrics = dict(typography.line_appearance_metrics(rgb, box))
        metrics.update(_local_metrics(rgb, box))
        cache[index] = metrics
    return cache[index]


def _best_overlapping_line(
    field_box: tuple[int, int, int, int],
    lines: list[tuple[int, int, int, int]],
) -> int | None:
    x, y, width, height = field_box
    x_end = x + width
    y_end = y + height
    best_index: int | None = None
    best_score = 0
    for index, (lx0, ly0, lx1, ly1) in enumerate(lines):
        ix0 = max(x, lx0)
        iy0 = max(y, ly0)
        ix1 = min(x_end, lx1 + 1)
        iy1 = min(y_end, ly1 + 1)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        line_height = max(1, ly1 - ly0 + 1)
        if (iy1 - iy0) / line_height < 0.3:
            continue
        overlap = (ix1 - ix0) * (iy1 - iy0)
        if overlap > best_score:
            best_score = overlap
            best_index = index
    return best_index


def analyze_extracted_fields(
    rgb: np.ndarray,
    extraction: InvoiceExtraction | None,
    *,
    image_size: tuple[int, int] | None = None,
) -> tuple[list[Finding], list[EvidenceItem]]:
    """Return auxiliary field-consistency findings and evidence items."""
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
        or rgb.shape[0] == 0
        or rgb.shape[1] == 0
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")
    if extraction is None:
        return [], []
    height, width = rgb.shape[:2]
    if image_size is not None and image_size != (width, height):
        raise ValueError("image_size does not match rgb dimensions")
    ready_fields: list[tuple[str, tuple[int, int, int, int]]] = []
    for field_name in TARGET_FIELDS:
        field = extraction.field_metadata.get(field_name)
        if field is None or field.bbox_normalized is None:
            continue
        if field.read_status not in (ReadStatus.READABLE, ReadStatus.AMBIGUOUS):
            continue
        padded = field.padded_bbox_pixels(
            width,
            height,
            padding_ratio=_MATCH_PADDING_RATIO,
            min_padding=_MATCH_MIN_PADDING,
        )
        if padded is not None:
            ready_fields.append((field_name, padded))
    if not ready_fields:
        return [], []
    try:
        lines = typography.segment_text_lines(rgb)
    except Exception:
        logger.exception("field consistency: line segmentation failed")
        return [], []
    if len(lines) < 2:
        return [], []

    targets: list[tuple[str, int]] = []
    for field_name, padded in ready_fields:
        line_index = _best_overlapping_line(padded, lines)
        if line_index is not None:
            targets.append((field_name, line_index))
    if not targets:
        return [], []

    target_indices = {index for _field, index in targets}
    metrics_cache: dict[int, dict[str, float | int]] = {}
    line_heights = [max(1, line[3] - line[1] + 1) for line in lines]

    def is_valid_line(index: int) -> bool:
        metrics = _line_metrics_for(rgb, lines[index], metrics_cache, index)
        return (
            int(metrics.get("component_count", 0)) >= 2
            and float(metrics.get("glyph_height_median", 0.0)) > 0.0
        )

    findings: list[Finding] = []
    evidence_items: list[EvidenceItem] = []
    for field_name, target_index in targets:
        current = _line_metrics_for(rgb, lines[target_index], metrics_cache, target_index)
        if not is_valid_line(target_index):
            continue
        target_height = line_heights[target_index]
        reference_indices = [
            index
            for index in range(len(lines))
            if index not in target_indices
            and 0.6 <= line_heights[index] / target_height <= 1.6
            and is_valid_line(index)
        ]
        if len(reference_indices) < _MIN_REFERENCE_LINES:
            continue
        comparisons: dict[str, dict[str, float | bool]] = {}
        flagged: list[str] = []
        for metric_name, (floor, relative_threshold) in _METRIC_RULES.items():
            reference_values = np.asarray(
                [
                    float(
                        _line_metrics_for(
                            rgb, lines[index], metrics_cache, index
                        )[metric_name]
                    )
                    for index in reference_indices
                ],
                dtype=np.float64,
            )
            median = float(np.median(reference_values))
            mad = float(np.median(np.abs(reference_values - median)))
            scale = max(1.4826 * mad, 0.10 * max(abs(median), floor), 1e-6)
            value = float(current.get(metric_name, 0.0))
            delta = value - median
            relative = delta / max(abs(median), floor)
            robust_z = delta / scale
            is_flagged = (
                abs(relative) >= relative_threshold and abs(robust_z) >= _ROBUST_Z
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
        candidate = len(flagged) >= _MIN_CANDIDATE_METRICS
        x0, y0, x1, y1 = lines[target_index]
        bbox = (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        label = FIELD_LABELS_FA.get(field_name, field_name)
        raw_metrics: dict[str, Any] = {
            "method": "field_local_consistency",
            "field": field_name,
            "line_index": target_index + 1,
            "bbox_pixels": list(bbox),
            "reference_line_count": len(reference_indices),
            "reference_lines": [index + 1 for index in reference_indices],
            "metrics": {
                key: (
                    round(float(value), 4)
                    if isinstance(value, (float, np.floating))
                    else int(value)
                    if isinstance(value, (int, np.integer))
                    else value
                )
                for key, value in current.items()
            },
            "comparisons": comparisons,
            "flagged_metrics": flagged,
            "candidate": candidate,
            "thresholds": {
                "min_reference_lines": _MIN_REFERENCE_LINES,
                "min_candidate_metrics": _MIN_CANDIDATE_METRICS,
                "robust_z": _ROBUST_Z,
            },
        }
        if candidate:
            summary_fa = (
                f"ناهمگونی محلی قابل‌توجه در ناحیهٔ فیلد «{label}» نسبت به خطوط متن "
                "مرجع همین سند (کاندید کالیبره‌نشده؛ شاهد کمکی)."
            )
        else:
            summary_fa = (
                f"ناهمگونی محلی قابل‌توجهی در ناحیهٔ فیلد «{label}» دیده نشد "
                "(شاهد کمکی؛ آستانه‌ها کالیبره‌نشده)."
            )
        evidence_items.append(
            EvidenceItem(
                evidence_id=f"ev-pixel-text-{field_name}",
                source=SOURCE,
                code=CODE,
                status=CheckStatus.FOUND if candidate else CheckStatus.PASSED,
                severity=Severity.MEDIUM if candidate else Severity.INFO,
                summary_fa=summary_fa,
                raw_metrics=raw_metrics,
                bbox=bbox,
                applicable=True,
                limitations_fa=LIMITATIONS_FA,
                evidence_kind=EvidenceKind.CLASSICAL_IMAGE,
                lineage_id=LINEAGE_ID,
                independence_group=f"pixel:bbox:{bbox}",
                verification_status=VerificationStatus.NOT_REQUIRED,
            )
        )
        if candidate:
            findings.append(
                Finding(
                    code=CODE,
                    severity=Severity.MEDIUM,
                    title_fa="ناهمگونی محلی در ناحیهٔ فیلد سند (کاندید کمکی)",
                    detail_fa=(
                        f"ناحیهٔ فیلد «{label}» در مقایسه با خطوط متن مرجع همین سند در "
                        f"{len(flagged)} شاخص ظاهری/نویز ناهمگون است "
                        f"({', '.join(flagged)}). این تحلیل با دادهٔ برچسب‌دار کالیبره "
                        "نشده و شاهد کمکی غیرقوی است؛ می‌تواند ناشی از تفاوت سبک چاپ، "
                        "اسکن، فشرده‌سازی یا کیفیت تصویر باشد."
                    ),
                    evidence={
                        "method": "text_fields",
                        "field": field_name,
                        "bbox": list(bbox),
                        "flagged_metrics": flagged,
                        "comparisons": comparisons,
                        "reference_line_count": len(reference_indices),
                        "candidate": True,
                        "limitations_fa": LIMITATIONS_FA,
                    },
                    layer=2,
                )
            )
    return findings, evidence_items
