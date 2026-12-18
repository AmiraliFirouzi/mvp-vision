"""Layer 2: pixel forensics pipeline (ELA + SRM -> fused heatmap, hotspots, artifacts)."""

from __future__ import annotations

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
        detector.name for detector in active if getattr(detector, "auxiliary", False)
    }
    results = {result.method: result for result in (detector.analyze(rgb) for detector in active)}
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

    detector_evidence = [
        _detector_evidence_item(
            method,
            result,
            hotspots=hotspots,
            overlay_path=overlay_path,
            image_format=normalized_format,
            auxiliary=method in auxiliary_methods,
        )
        for method, result in results.items()
    ]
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
        detector_scores={
            method: float(result.score) for method, result in results.items()
        },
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


def _detector_evidence_item(
    method: str,
    result: PixelForensicsResult,
    *,
    hotspots: list[Hotspot],
    overlay_path: str,
    image_format: str | None,
    auxiliary: bool = False,
) -> EvidenceItem:
    """Convert one detector result into a standard EvidenceItem."""
    score = float(result.score)
    applicable = result.applicable
    reason = result.applicability_reason_fa
    limitations = result.limitations_fa
    raw_metrics = _evidence_raw_metrics(result, score, image_format)
    if not applicable:
        return EvidenceItem(
            evidence_id=f"ev-pixel-{method}",
            source=f"pixel_{method}",
            code=f"L2_DETECTOR_{method.upper()}",
            status=CheckStatus.NOT_APPLICABLE,
            severity=Severity.INFO,
            summary_fa=(
                f"روش {method} برای این تصویر قابل اجرا نبود: {reason or 'دلیل نامشخص'}"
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
                top_region = regions[0] if regions else {}
                summary_fa = (
                    f"روش resampling {len(periodic)} بلوک تناوبی کاندید در "
                    f"{len(regions)} ناحیه یافت "
                    f"(بیشترین کیفیت: {top_region.get('quality_label', '-')}، "
                    f"دورهٔ غالب: {top_region.get('dominant_period_px', '-')}px، "
                    f"جهت/مقیاس: {top_region.get('direction', '-')}/"
                    f"{top_region.get('scale', '-')})؛ "
                    "ویژگی کمکی برای VLM-B و نه آستانهٔ قطعی جعل."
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
                top = clusters[0]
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
                    image_artifact_path=None,
                    applicable=True,
                    applicability_reason_fa=None,
                    limitations_fa=limitations,
                    **_pixel_evidence_meta(method),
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
            bbox = result.raw_metrics.get("largest_component_bbox")
            if components > 0 and isinstance(bbox, list) and len(bbox) == 4:
                bbox_tuple = tuple(int(value) for value in bbox)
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
