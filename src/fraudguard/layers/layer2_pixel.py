"""Layer 2: pixel forensics pipeline (ELA + SRM -> fused heatmap, hotspots, artifacts)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

import cv2
import numpy as np

from fraudguard.config import Settings
from fraudguard.pixel.base import BasePixelForensicsDetector, validate_rgb
from fraudguard.pixel.color import ColorChannelDetector
from fraudguard.pixel.copy_move import CopyMoveDetector
from fraudguard.pixel.doctamper_detector import DocTamperDetector
from fraudguard.pixel.ela import ELADetector
from fraudguard.pixel.fusion import fuse
from fraudguard.pixel.inpaint import DocumentErasureDetector
from fraudguard.pixel.resampling import ResamplingDetector
from fraudguard.pixel.srm import SRMDetector
from fraudguard.pixel.statistics import LocalResidualStatisticsDetector
from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Finding,
    Hotspot,
    Layer2Report,
    LayerStatus,
    PixelForensicsResult,
    Severity,
    VerificationStatus,
)

logger = logging.getLogger(__name__)

_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_HIGH_SCORE = 60.0
_BOX_COLOR = (0, 0, 255)  # red in BGR
_BOX_THICKNESS = 2


def analyze(
    rgb: np.ndarray,
    settings: Settings,
    *,
    run_id: str,
    detectors: Sequence[BasePixelForensicsDetector] | None = None,
    image_format: str | None = None,
    source_bytes: bytes | None = None,
    focus_regions: Mapping[str, Sequence[int]] | None = None,
) -> Layer2Report:
    """Run pixel detectors, fuse their maps and persist heatmap/overlay artifacts.

    Artifacts are written to ``settings.artifacts_dir / run_id /`` as
    ``heatmap.png`` and ``overlay.png``; reported paths are relative POSIX
    strings (relative to the working directory when ``artifacts_dir`` is
    relative, otherwise under the directory's own name). Each hotspot becomes
    an ``L2_SUSPICIOUS_REGION`` finding: HIGH when its score is >= 60,
    MEDIUM otherwise. Fusion already drops regions below the calibrated
    absolute threshold and score gate (ADR-028), so only defensible regions
    are reported.
    """
    validate_rgb(rgb)
    if not _RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("run_id must match [A-Za-z0-9_-]+")

    normalized_format = (
        image_format.strip().upper()
        if isinstance(image_format, str) and image_format.strip()
        else None
    )
    if detectors is not None:
        active = list(detectors)
    else:
        active = [
            ELADetector(qualities=settings.ela_qualities),
            SRMDetector(),
            DocumentErasureDetector(),
            LocalResidualStatisticsDetector(),
            ColorChannelDetector(),
            CopyMoveDetector(),
            ResamplingDetector(),
        ]
        if settings.doctamper_enabled:
            active.append(
                DocTamperDetector(
                    enabled=True,
                    model_dir=settings.doctamper_model_dir,
                    worker_python=settings.doctamper_worker_python,
                    worker_script=settings.doctamper_worker_script,
                    source_bytes=source_bytes,
                    artifacts_dir=settings.artifacts_dir,
                    run_id=run_id,
                    image_format=normalized_format,
                    timeout_seconds=settings.doctamper_timeout_seconds,
                    min_component_area=settings.doctamper_min_component_area,
                    focus_regions=focus_regions,
                )
            )
    auxiliary_methods = {
        str(getattr(detector, "name", type(detector).__name__))
        for detector in active
        if getattr(detector, "auxiliary", False)
    }
    ordered_entries: list[
        tuple[str, PixelForensicsResult | None, Exception | None]
    ] = []
    results: dict[str, PixelForensicsResult] = {}
    for detector in active:
        method_name = str(getattr(detector, "name", type(detector).__name__))
        try:
            result = detector.analyze(rgb)
        except Exception as exc:  # noqa: BLE001 - auxiliary detector failures stay soft
            if method_name in ("ela", "srm"):
                raise
            logger.warning(
                "layer2 detector %s failed: %s: %s",
                method_name,
                type(exc).__name__,
                str(exc)[:200],
            )
            ordered_entries.append((method_name, None, exc))
            continue
        results[result.method] = result
        ordered_entries.append((result.method, result, None))
    if "ela" not in results or "srm" not in results:
        raise ValueError("detectors must provide both 'ela' and 'srm' results")
    heat, hotspots, pixel_risk = fuse(
        results["ela"], results["srm"], erasure=results.get("erasure")
    )

    run_dir = settings.artifacts_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_heatmap(heat, run_dir / "heatmap.png")
    _write_overlay(rgb, hotspots, run_dir / "overlay.png")
    overlay_path = _display_path(settings.artifacts_dir, run_id, "overlay.png")

    image_size = (int(rgb.shape[1]), int(rgb.shape[0]))
    detector_evidence: list[EvidenceItem] = []
    for method, result, failure in ordered_entries:
        if failure is not None or result is None:
            detector_evidence.append(
                _detector_failure_evidence(
                    method,
                    failure or RuntimeError("detector returned no result"),
                    auxiliary=method in auxiliary_methods,
                )
            )
            continue
        detector_evidence.append(
            _detector_evidence_item(
                method,
                result,
                hotspots=hotspots,
                overlay_path=overlay_path,
                image_format=normalized_format,
                auxiliary=method in auxiliary_methods,
                image_size=image_size,
            )
        )
    detector_scores = {
        method: float(result.score) for method, result in results.items()
    }
    for method, _result, failure in ordered_entries:
        if failure is not None:
            detector_scores.setdefault(method, 0.0)
    findings = [
        Finding(
            code="L2_SUSPICIOUS_REGION",
            severity=Severity.HIGH if hotspot.score >= _HIGH_SCORE else Severity.MEDIUM,
            title_fa="ناحیه مشکوک به دست‌کاری پیکسلی",
            detail_fa=(
                f"ناحیه ({hotspot.bbox[0]}, {hotspot.bbox[1]}) با ابعاد "
                f"{hotspot.bbox[2]}×{hotspot.bbox[3]} امتیاز {hotspot.score:.1f} "
                f"گرفت (روش: {hotspot.method})."
            ),
            evidence={
                "bbox": list(hotspot.bbox),
                "score": hotspot.score,
                "method": hotspot.method,
            },
            layer=2,
        )
        for hotspot in hotspots
    ]
    return Layer2Report(
        status=LayerStatus.WARNING if findings else LayerStatus.OK,
        image_format=normalized_format,
        heatmap_path=_display_path(settings.artifacts_dir, run_id, "heatmap.png"),
        overlay_path=overlay_path,
        hotspots=hotspots,
        pixel_risk=pixel_risk,
        detector_scores=detector_scores,
        detector_evidence=detector_evidence,
        findings=findings,
    )


def _pixel_evidence_meta(
    method: str, bbox: tuple[int, int, int, int] | None = None
) -> dict[str, object]:
    return {
        "evidence_kind": EvidenceKind.CLASSICAL_IMAGE,
        "lineage_id": f"pixel:{method}",
        "independence_group": (
            f"pixel:bbox:{bbox}" if bbox is not None else f"pixel:{method}"
        ),
        "verification_status": VerificationStatus.NOT_REQUIRED,
    }


def _evidence_raw_metrics(
    result: PixelForensicsResult,
    score: float,
    image_format: str | None,
) -> dict[str, object]:
    metrics: dict[str, object] = {"score": score}
    for key, value in result.raw_metrics.items():
        metrics.setdefault(key, value)
    if image_format is not None:
        metrics.setdefault("image_format", image_format)
    return metrics


def _clamp_candidate_bbox(
    raw_bbox: object, image_size: tuple[int, int] | None
) -> tuple[int, int, int, int] | None:
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return None
    try:
        x, y, w, h = (int(value) for value in raw_bbox)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    if image_size is None:
        if x < 0 or y < 0:
            return None
        return (x, y, w, h)
    width, height = image_size
    if width <= 0 or height <= 0 or x >= width or y >= height:
        return None
    left = max(0, x)
    top = max(0, y)
    right = min(width, x + w)
    bottom = min(height, y + h)
    if right <= left or bottom <= top:
        return None
    return (left, top, right - left, bottom - top)


def _detector_failure_evidence(
    method: str, exc: Exception, *, auxiliary: bool
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=f"ev-pixel-{method}",
        source=f"pixel_{method}",
        code=f"L2_DETECTOR_{method.upper()}",
        status=CheckStatus.ERROR,
        severity=Severity.INFO,
        summary_fa=(
            f"اجرای روش {method} با خطا متوقف شد ({type(exc).__name__})؛ "
            "این روش نه شاهد مثبت است و نه شاهد منفی."
        ),
        raw_metrics={
            "error_type": type(exc).__name__,
            "score": 0.0,
            "auxiliary": auxiliary,
        },
        image_artifact_path=None,
        applicable=True,
        applicability_reason_fa=None,
        limitations_fa=(
            f"خطای اجرای روش {method} مانع ارزیابی این ویژگی شد؛ نتیجهٔ این روش "
            "نبود ناهنجاری نیست."
        ),
        **_pixel_evidence_meta(method),
    )


def _detector_evidence_item(
    method: str,
    result: PixelForensicsResult,
    *,
    hotspots: list[Hotspot],
    overlay_path: str,
    image_format: str | None,
    auxiliary: bool = False,
    image_size: tuple[int, int] | None = None,
) -> EvidenceItem:
    """Convert one detector result into a standard EvidenceItem."""
    score = float(result.score)
    applicable = result.applicable
    reason = result.applicability_reason_fa
    limitations = result.limitations_fa
    raw_metrics = _evidence_raw_metrics(result, score, image_format)
    if not applicable:
        execution_failed = bool(result.raw_metrics.get("execution_failed"))
        return EvidenceItem(
            evidence_id=f"ev-pixel-{method}",
            source=f"pixel_{method}",
            code=f"L2_DETECTOR_{method.upper()}",
            status=(
                CheckStatus.ERROR if execution_failed else CheckStatus.NOT_APPLICABLE
            ),
            severity=Severity.INFO,
            summary_fa=(
                f"اجرای روش {method} ناموفق بود: {reason or 'دلیل نامشخص'}"
                if execution_failed
                else (
                    f"روش {method} برای این تصویر قابل اجرا نبود: "
                    f"{reason or 'دلیل نامشخص'}"
                )
            ),
            raw_metrics=raw_metrics,
            image_artifact_path=None,
            applicable=False,
            applicability_reason_fa=reason,
            limitations_fa=limitations,
            **_pixel_evidence_meta(method),
        )
    if auxiliary:
        valid_blocks = result.raw_metrics.get("blocks_valid", 0)
        total_blocks = result.raw_metrics.get("blocks_total", 0)
        if method == "resampling":
            periodic = result.raw_metrics.get("periodic_blocks") or []
            regions = result.raw_metrics.get("regions") or []
            if periodic:
                top_region = (
                    regions[0]
                    if regions and isinstance(regions[0], dict)
                    else (periodic[0] if isinstance(periodic[0], dict) else {})
                )
                candidate_bbox = _clamp_candidate_bbox(
                    top_region.get("bbox"), image_size
                )
                if candidate_bbox is None:
                    for region in regions:
                        if isinstance(region, dict):
                            candidate_bbox = _clamp_candidate_bbox(
                                region.get("bbox"), image_size
                            )
                            if candidate_bbox is not None:
                                break
                if candidate_bbox is None:
                    for block in periodic:
                        if isinstance(block, dict):
                            candidate_bbox = _clamp_candidate_bbox(
                                block.get("bbox"), image_size
                            )
                            if candidate_bbox is not None:
                                break
                bbox_text = (
                    f"ناحیهٔ غالب {list(candidate_bbox)}" if candidate_bbox else "-"
                )
                summary_fa = (
                    f"روش resampling {len(periodic)} بلوک تناوبی کاندید در "
                    f"{len(regions)} ناحیه یافت "
                    f"({bbox_text}، "
                    f"بیشترین کیفیت: {top_region.get('quality_label', '-')}، "
                    f"دورهٔ غالب: {top_region.get('dominant_period_px', '-')}px، "
                    f"جهت/مقیاس: {top_region.get('direction', '-')}/"
                    f"{top_region.get('scale', '-')})؛ "
                    "ویژگی کمکی برای VLM-B و نه آستانهٔ قطعی جعل."
                )
                return EvidenceItem(
                    evidence_id=f"ev-pixel-{method}",
                    source=f"pixel_{method}",
                    code=f"L2_DETECTOR_{method.upper()}",
                    status=CheckStatus.FOUND,
                    severity=Severity.MEDIUM,
                    summary_fa=summary_fa,
                    raw_metrics=raw_metrics,
                    bbox=candidate_bbox,
                    image_artifact_path=None,
                    applicable=True,
                    applicability_reason_fa=None,
                    limitations_fa=limitations,
                    **_pixel_evidence_meta(method, candidate_bbox),
                )
            else:
                summary_fa = (
                    "روش resampling الگوی تناوبی معناداری پیدا نکرد "
                    f"(بلوک‌های تحلیل‌شده: "
                    f"{result.raw_metrics.get('blocks_analyzed', 0)} از "
                    f"{result.raw_metrics.get('blocks_total', 0)})."
                )
            return EvidenceItem(
                evidence_id=f"ev-pixel-{method}",
                source=f"pixel_{method}",
                code=f"L2_DETECTOR_{method.upper()}",
                status=CheckStatus.PASSED,
                severity=Severity.INFO,
                summary_fa=summary_fa,
                raw_metrics=raw_metrics,
                image_artifact_path=None,
                applicable=True,
                applicability_reason_fa=None,
                limitations_fa=limitations,
                **_pixel_evidence_meta(method),
            )
        if method == "copy_move":
            clusters = result.raw_metrics.get("suspicious_clusters") or []
            if clusters:
                top = clusters[0] if isinstance(clusters[0], dict) else {}
                candidate_bbox = _clamp_candidate_bbox(
                    top.get("target_bbox"), image_size
                )
                if candidate_bbox is None:
                    candidate_bbox = _clamp_candidate_bbox(
                        top.get("source_bbox"), image_size
                    )
                summary_fa = (
                    f"روش copy_move {len(clusters)} خوشهٔ Copy-Move مشکوک یافت "
                    f"(inlier: {top.get('inlier_count', 0)}، "
                    f"مبدأ {top.get('source_bbox')}، مقصد {top.get('target_bbox')}، "
                    f"نوع ناحیه: {top.get('source_region_type_fa', '-')} ← "
                    f"{top.get('target_region_type_fa', '-')})؛ "
                    "کمکی برای تفسیر VLM-B و نه آستانهٔ قطعی جعل."
                )
                return EvidenceItem(
                    evidence_id=f"ev-pixel-{method}",
                    source=f"pixel_{method}",
                    code=f"L2_DETECTOR_{method.upper()}",
                    status=CheckStatus.FOUND,
                    severity=Severity.MEDIUM,
                    summary_fa=summary_fa,
                    raw_metrics=raw_metrics,
                    bbox=candidate_bbox,
                    image_artifact_path=None,
                    applicable=True,
                    applicability_reason_fa=None,
                    limitations_fa=limitations,
                    **_pixel_evidence_meta(method, candidate_bbox),
                )
            summary_fa = (
                f"روش copy_move خوشهٔ Copy-Move مشکوکی پیدا نکرد "
                f"(ویژگی‌های استخراج‌شده: {result.raw_metrics.get('keypoints', 0)}، "
                f"تطبیق‌های نزدیک‌زدایی‌شده: "
                f"{result.raw_metrics.get('matches_after_near_filter', 0)})."
            )
            return EvidenceItem(
                evidence_id=f"ev-pixel-{method}",
                source=f"pixel_{method}",
                code=f"L2_DETECTOR_{method.upper()}",
                status=CheckStatus.PASSED,
                severity=Severity.INFO,
                summary_fa=summary_fa,
                raw_metrics=raw_metrics,
                image_artifact_path=None,
                applicable=True,
                applicability_reason_fa=None,
                limitations_fa=limitations,
                **_pixel_evidence_meta(method),
            )
        if method == "doctamper":
            components = int(result.raw_metrics.get("component_count", 0) or 0)
            area_ratio = float(result.raw_metrics.get("tampered_area_ratio", 0.0) or 0.0)
            integrity = result.raw_metrics.get("integrity_score")
            mask_path = result.raw_metrics.get("mask_path")
            artifact_path = mask_path if isinstance(mask_path, str) else None
            bbox_tuple = _clamp_candidate_bbox(
                result.raw_metrics.get("largest_component_bbox"), image_size
            )
            if components > 0 and bbox_tuple is not None:
                summary_fa = (
                    f"روش doctamper (DTD) {components} مؤلفهٔ کاندید دست‌کاری یافت "
                    f"(نسبت مساحت: {area_ratio:.2%}، بزرگ‌ترین کادر: {list(bbox_tuple)}، "
                    f"integrity: {integrity})؛ شاهد کمکی برای VLM-B و نه احتمال تقلب/"
                    "آستانهٔ قطعی جعل."
                )
                return EvidenceItem(
                    evidence_id=f"ev-pixel-{method}",
                    source=f"pixel_{method}",
                    code=f"L2_DETECTOR_{method.upper()}",
                    status=CheckStatus.FOUND,
                    severity=Severity.MEDIUM,
                    summary_fa=summary_fa,
                    raw_metrics=raw_metrics,
                    bbox=bbox_tuple,
                    image_artifact_path=artifact_path,
                    applicable=True,
                    applicability_reason_fa=None,
                    limitations_fa=limitations,
                    **_pixel_evidence_meta(method, bbox_tuple),
                )
            summary_fa = (
                "روش doctamper (DTD) ناحیهٔ کاندید معناداری پیدا نکرد "
                f"(نسبت مساحت: {area_ratio:.2%}، integrity: {integrity})؛ "
                "شاهد کمکی و نه آستانهٔ قطعی جعل."
            )
            return EvidenceItem(
                evidence_id=f"ev-pixel-{method}",
                source=f"pixel_{method}",
                code=f"L2_DETECTOR_{method.upper()}",
                status=CheckStatus.PASSED,
                severity=Severity.INFO,
                summary_fa=summary_fa,
                raw_metrics=raw_metrics,
                image_artifact_path=artifact_path,
                applicable=True,
                applicability_reason_fa=None,
                limitations_fa=limitations,
                **_pixel_evidence_meta(method),
            )
        if method == "color_channels":
            excluded = result.raw_metrics.get("blocks_excluded")
            colored = (
                excluded.get("colored_region", 0)
                if isinstance(excluded, dict)
                else 0
            )
            summary_fa = (
                f"روش {method} آمار کمکی رنگ جوهر را روی {valid_blocks} ناحیهٔ "
                f"متنی/جوهری معتبر از {total_blocks} بلوک ثبت کرد "
                f"({colored} بلوک رنگی/مهر حذف شد)؛ این ویژگی آستانهٔ جعل نیست."
            )
        else:
            summary_fa = (
                f"روش {method} آمار کمکی شکل توزیع باقی‌مانده را ثبت کرد "
                f"(بلوک‌های معتبر: {valid_blocks} از {total_blocks})؛ "
                "این ویژگی آستانهٔ جعل نیست."
            )
        return EvidenceItem(
            evidence_id=f"ev-pixel-{method}",
            source=f"pixel_{method}",
            code=f"L2_DETECTOR_{method.upper()}",
            status=CheckStatus.PASSED,
            severity=Severity.INFO,
            summary_fa=summary_fa,
            raw_metrics=raw_metrics,
            image_artifact_path=None,
            applicable=True,
            applicability_reason_fa=None,
            limitations_fa=limitations,
            **_pixel_evidence_meta(method),
        )
    matching = [
        hotspot
        for hotspot in hotspots
        if hotspot.method == method
        or (hotspot.method == "fusion" and method in ("ela", "srm"))
    ]
    if matching:
        top = max(matching, key=lambda hotspot: hotspot.score)
        return EvidenceItem(
            evidence_id=f"ev-pixel-{method}",
            source=f"pixel_{method}",
            code=f"L2_DETECTOR_{method.upper()}",
            status=CheckStatus.FOUND,
            severity=Severity.HIGH if top.score >= _HIGH_SCORE else Severity.MEDIUM,
            summary_fa=(
                f"روش {method} ناحیه مشکوک با امتیاز {top.score:.1f} یافت "
                f"(امتیاز خام detector: {score:.2f})."
            ),
            raw_metrics=raw_metrics,
            bbox=top.bbox,
            image_artifact_path=overlay_path,
            applicable=True,
            applicability_reason_fa=None,
            limitations_fa=limitations,
            **_pixel_evidence_meta(method, top.bbox),
        )
    if score >= _HIGH_SCORE:
        score_note = (
            f"امتیاز خام توزیع detector بالا بود ({score:.2f}) ولی ناحیهٔ موضعی "
            "واجد آستانهٔ hotspot پیدا نشد"
        )
    else:
        score_note = f"امتیاز خام detector: {score:.2f}"
    return EvidenceItem(
        evidence_id=f"ev-pixel-{method}",
        source=f"pixel_{method}",
        code=f"L2_DETECTOR_{method.upper()}",
        status=CheckStatus.PASSED,
        severity=Severity.INFO,
        summary_fa=f"روش {method} ناحیهٔ مشکوک موضعی پیدا نکرد ({score_note}).",
        raw_metrics=raw_metrics,
        image_artifact_path=overlay_path,
        applicable=True,
        applicability_reason_fa=None,
        limitations_fa=limitations,
        **_pixel_evidence_meta(method),
    )


def _display_path(artifacts_dir: Path, run_id: str, filename: str) -> str:
    base = Path(artifacts_dir.name) if artifacts_dir.is_absolute() else artifacts_dir
    return (base / run_id / filename).as_posix()


def _write_heatmap(heat: np.ndarray, path: Path) -> None:
    scaled = np.clip(heat * 255.0, 0.0, 255.0).astype(np.uint8)
    colored = cv2.applyColorMap(scaled, cv2.COLORMAP_JET)
    if not cv2.imwrite(str(path), colored):
        raise OSError(f"failed to write {path}")


def _write_overlay(rgb: np.ndarray, hotspots: list[Hotspot], path: Path) -> None:
    overlay = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    for hotspot in hotspots:
        x, y, w, h = hotspot.bbox
        cv2.rectangle(overlay, (x, y), (x + w - 1, y + h - 1), _BOX_COLOR, _BOX_THICKNESS)
        cv2.putText(
            overlay,
            f"{hotspot.score:.0f}",
            (x, max(12, y - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            _BOX_COLOR,
            1,
            cv2.LINE_AA,
        )
    if not cv2.imwrite(str(path), overlay):
        raise OSError(f"failed to write {path}")
