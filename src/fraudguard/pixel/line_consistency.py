"""VLM/OCR-free document line-consistency candidate analysis (offline classical A3b).

This pure image-processing analyzer segments text lines, builds a robust
reference profile from the document itself and flags body-region lines whose
appearance/noise metrics deviate strongly. It emits uncalibrated auxiliary
MEDIUM/FOUND candidates only; it is never strong policy evidence.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

from fraudguard.pixel.document_text import (
    METRIC_RULES,
    compare_metrics_to_references,
    document_line_metrics,
    json_safe_metrics,
    segment_text_lines,
)
from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Finding,
    Severity,
    VerificationStatus,
)

logger = logging.getLogger(__name__)

CODE = "L2_LINE_CONSISTENCY"
SOURCE = "pixel_line_consistency"
LINEAGE_ID = "pixel:line_consistency"
LIMITATIONS_FA = (
    "این تحلیل فقط ناهمگونی ظاهری/نویز خطوط متن بدنهٔ سند را نسبت به سایر خطوط "
    "همان سند می‌سنجد؛ آستانه‌های آن با دادهٔ برچسب‌دار کالیبره نشده‌اند، به "
    "سبک چاپ/اسکن/فشرده‌سازی، سربرگ/جمع‌ها و چیدمان وابسته است و به‌تنهایی "
    "نشانهٔ جعل نیست. این شاهد کمکی غیرقوی است."
)
_MIN_LINES = 5
_MIN_REFERENCE_LINES = 3
_MIN_CANDIDATE_METRICS = 3
_ROBUST_Z = 3.0
_HEADER_EXCLUSION_RATIO = 0.12
_FOOTER_EXCLUSION_RATIO = 0.18
_MAX_CANDIDATES = 3
_EXTREME_GEOMETRY_METRICS = frozenset(
    {"glyph_width_median", "glyph_height_median", "stroke_width_median"}
)
_EXTREME_RELATIVE_DEVIATION = 1.0
_EXTREME_ROBUST_Z = 4.0


def _has_extreme_geometry_outlier(
    comparisons: dict[str, dict[str, float | bool]],
) -> bool:
    for metric_name in _EXTREME_GEOMETRY_METRICS:
        values = comparisons.get(metric_name)
        if not isinstance(values, dict):
            continue
        if (
            abs(float(values.get("relative_deviation", 0.0)))
            >= _EXTREME_RELATIVE_DEVIATION
            and abs(float(values.get("robust_z", 0.0))) >= _EXTREME_ROBUST_Z
        ):
            return True
    return False


def analyze_document_lines(
    rgb: np.ndarray,
    *,
    image_size: tuple[int, int] | None = None,
    extreme_geometry_outlier: bool = False,
    min_candidate_line_height: int = 0,
) -> tuple[list[Finding], list[EvidenceItem]]:
    """Return auxiliary candidate findings/evidence for outlier body text lines.

    Runs without VLM/OCR or extraction metadata. Only candidate lines are
    returned; clean documents return empty lists (no PASSED items are emitted
    to avoid mock sidecar churn and package noise). Results are uncalibrated
    auxiliary MEDIUM candidates, never strong policy evidence.

    When ``extreme_geometry_outlier`` is enabled (used by the offline/VLM-free
    edition), a single extreme glyph geometry outlier (relative deviation
    >= 1.0 and robust z >= 4.0 for glyph width/height or stroke width) can also
    qualify a body line even if fewer than three metrics are flagged.

    When ``min_candidate_line_height`` is positive (offline edition uses 16 px),
    body lines shorter than that pixel height are skipped as candidates because
    glyph metrics on tiny text are unstable; ``0`` keeps the legacy behavior.
    """
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
        or rgb.shape[0] == 0
        or rgb.shape[1] == 0
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")
    if (
        isinstance(min_candidate_line_height, bool)
        or not isinstance(min_candidate_line_height, int)
        or min_candidate_line_height < 0
    ):
        raise ValueError("min_candidate_line_height must be a non-negative integer")
    height, width = rgb.shape[:2]
    if image_size is not None and image_size != (width, height):
        raise ValueError("image_size does not match rgb dimensions")
    try:
        lines = segment_text_lines(rgb)
    except Exception:
        logger.exception("line consistency: line segmentation failed")
        return [], []
    if len(lines) < _MIN_LINES:
        return [], []

    metrics_cache: dict[int, dict[str, float | int]] = {}

    def line_metrics(index: int) -> dict[str, float | int]:
        if index not in metrics_cache:
            metrics_cache[index] = document_line_metrics(rgb, lines[index])
        return metrics_cache[index]

    def is_valid(index: int) -> bool:
        metrics = line_metrics(index)
        return (
            int(metrics.get("component_count", 0)) >= 2
            and float(metrics.get("glyph_height_median", 0.0)) > 0.0
        )

    valid_indices = [index for index in range(len(lines)) if is_valid(index)]
    if len(valid_indices) < _MIN_LINES:
        return [], []
    heights = [max(1, line[3] - line[1] + 1) for line in lines]

    candidates: list[
        tuple[int, list[int], dict[str, dict[str, float | bool]], list[str], bool]
    ] = []
    for index, (_x0, y0, _x1, y1) in enumerate(lines):
        if y1 < _HEADER_EXCLUSION_RATIO * height:
            continue
        if y0 > (1.0 - _FOOTER_EXCLUSION_RATIO) * height:
            continue
        if min_candidate_line_height and (y1 - y0 + 1) < min_candidate_line_height:
            continue
        if not is_valid(index):
            continue
        target_height = heights[index]
        reference_indices = [
            other
            for other in valid_indices
            if other != index
            and 0.6 <= heights[other] / target_height <= 1.6
        ]
        if len(reference_indices) < _MIN_REFERENCE_LINES:
            continue
        comparisons, flagged = compare_metrics_to_references(
            line_metrics(index),
            [line_metrics(other) for other in reference_indices],
            rules=METRIC_RULES,
            robust_z_threshold=_ROBUST_Z,
        )
        extreme_geometry = extreme_geometry_outlier and _has_extreme_geometry_outlier(
            comparisons
        )
        if len(flagged) < _MIN_CANDIDATE_METRICS and not extreme_geometry:
            continue
        candidates.append(
            (index, reference_indices, comparisons, flagged, extreme_geometry)
        )
    if not candidates:
        return [], []

    candidates.sort(key=lambda item: (-len(item[3]), item[0]))
    selected = sorted(candidates[:_MAX_CANDIDATES], key=lambda item: item[0])
    findings: list[Finding] = []
    evidence_items: list[EvidenceItem] = []
    for index, reference_indices, comparisons, flagged, extreme_geometry in selected:
        x0, y0, x1, y1 = lines[index]
        bbox = (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        line_number = index + 1
        multi_metric = len(flagged) >= _MIN_CANDIDATE_METRICS
        raw_metrics: dict[str, Any] = {
            "method": "document_line_self_consistency",
            "line_index": line_number,
            "bbox_pixels": list(bbox),
            "reference_line_count": len(reference_indices),
            "reference_lines": [other + 1 for other in reference_indices],
            "metrics": json_safe_metrics(line_metrics(index)),
            "comparisons": comparisons,
            "flagged_metrics": flagged,
            "candidate": True,
            "candidate_rule": "multi_metric" if multi_metric else "extreme_geometry",
            "extreme_geometry_outlier": extreme_geometry,
            "thresholds": {
                "min_lines": _MIN_LINES,
                "min_reference_lines": _MIN_REFERENCE_LINES,
                "min_candidate_metrics": _MIN_CANDIDATE_METRICS,
                "robust_z": _ROBUST_Z,
                "header_exclusion_ratio": _HEADER_EXCLUSION_RATIO,
                "footer_exclusion_ratio": _FOOTER_EXCLUSION_RATIO,
                "extreme_geometry_outlier_enabled": extreme_geometry_outlier,
                "extreme_relative_deviation": _EXTREME_RELATIVE_DEVIATION,
                "extreme_robust_z": _EXTREME_ROBUST_Z,
                "min_candidate_line_height": min_candidate_line_height,
            },
        }
        evidence_items.append(
            EvidenceItem(
                evidence_id=f"ev-pixel-line-{line_number}",
                source=SOURCE,
                code=CODE,
                status=CheckStatus.FOUND,
                severity=Severity.MEDIUM,
                summary_fa=(
                    f"ناهمگونی محلی خط {line_number} سند نسبت به سایر خطوط متن "
                    "(کاندید کالیبره‌نشده؛ شاهد کمکی)."
                ),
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
        if not multi_metric:
            rule_phrase = (
                "کاندید بر پایهٔ انحراف شدید هندسی یک شاخص (عرض/ارتفاع/ضخامت گلیف) "
                "ثبت شد. "
            )
        else:
            rule_phrase = ""
        findings.append(
            Finding(
                code=CODE,
                severity=Severity.MEDIUM,
                title_fa="ناهمگونی ظاهری/نویز یک خط متن سند (کاندید کمکی)",
                detail_fa=(
                    f"{rule_phrase}خط {line_number} سند در مقایسه با "
                    f"{len(reference_indices)} خط مرجع همین سند در {len(flagged)} "
                    f"شاخص ظاهری/نویز ناهمگون است ({', '.join(flagged)}). این تحلیل "
                    "بدون VLM/OCR و با آستانه‌های کالیبره‌نشده انجام شده و شاهد کمکی "
                    "غیرقوی است؛ می‌تواند ناشی از سبک چاپ، اسکن، فشرده‌سازی یا "
                    "کیفیت تصویر باشد."
                ),
                evidence={
                    "method": "line_consistency",
                    "line_index": line_number,
                    "bbox": list(bbox),
                    "flagged_metrics": flagged,
                    "comparisons": comparisons,
                    "reference_line_count": len(reference_indices),
                    "candidate": True,
                    "candidate_rule": "multi_metric"
                    if multi_metric
                    else "extreme_geometry",
                    "extreme_geometry_outlier": extreme_geometry,
                    "limitations_fa": LIMITATIONS_FA,
                },
                layer=2,
            )
        )
    return findings, evidence_items
