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


def analyze_document_lines(
    rgb: np.ndarray,
    *,
    image_size: tuple[int, int] | None = None,
) -> tuple[list[Finding], list[EvidenceItem]]:
    """Return auxiliary candidate findings/evidence for outlier body text lines.

    Runs without VLM/OCR or extraction metadata. Only candidate lines are
    returned; clean documents return empty lists (no PASSED items are emitted
    to avoid mock sidecar churn and package noise). Results are uncalibrated
    auxiliary MEDIUM candidates, never strong policy evidence.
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
        tuple[int, list[int], dict[str, dict[str, float | bool]], list[str]]
    ] = []
    for index, (_x0, y0, _x1, y1) in enumerate(lines):
        if y1 < _HEADER_EXCLUSION_RATIO * height:
            continue
        if y0 > (1.0 - _FOOTER_EXCLUSION_RATIO) * height:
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
        if len(flagged) < _MIN_CANDIDATE_METRICS:
            continue
        candidates.append((index, reference_indices, comparisons, flagged))
    if not candidates:
        return [], []

    candidates.sort(key=lambda item: (-len(item[3]), item[0]))
    selected = sorted(candidates[:_MAX_CANDIDATES], key=lambda item: item[0])
    findings: list[Finding] = []
    evidence_items: list[EvidenceItem] = []
    for index, reference_indices, comparisons, flagged in selected:
        x0, y0, x1, y1 = lines[index]
        bbox = (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        line_number = index + 1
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
            "thresholds": {
                "min_lines": _MIN_LINES,
                "min_reference_lines": _MIN_REFERENCE_LINES,
                "min_candidate_metrics": _MIN_CANDIDATE_METRICS,
                "robust_z": _ROBUST_Z,
                "header_exclusion_ratio": _HEADER_EXCLUSION_RATIO,
                "footer_exclusion_ratio": _FOOTER_EXCLUSION_RATIO,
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
        findings.append(
            Finding(
                code=CODE,
                severity=Severity.MEDIUM,
                title_fa="ناهمگونی ظاهری/نویز یک خط متن سند (کاندید کمکی)",
                detail_fa=(
                    f"خط {line_number} سند در مقایسه با {len(reference_indices)} خط مرجع "
                    f"همین سند در {len(flagged)} شاخص ظاهری/نویز ناهمگون است "
                    f"({', '.join(flagged)}). این تحلیل بدون VLM/OCR و با آستانه‌های "
                    "کالیبره‌نشده انجام شده و شاهد کمکی غیرقوی است؛ می‌تواند ناشی از "
                    "سبک چاپ، اسکن، فشرده‌سازی یا کیفیت تصویر باشد."
                ),
                evidence={
                    "method": "line_consistency",
                    "line_index": line_number,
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
