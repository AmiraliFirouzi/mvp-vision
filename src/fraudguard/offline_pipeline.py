"""Standalone classical/VLM-free orchestration (layers 0-2 + line consistency).

This module deliberately imports no VLM client, ``fraudguard.pipeline``,
``fraudguard.config``, layer 3/4, typography or ``pixel.text_consistency``.
It uses :class:`OfflineSettings` (no ``.env`` and no VLM keys), runs the
existing pure classical layers, applies the conservative offline policy and
writes isolated run artifacts with a safe ``run_id``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fraudguard.archive import PhashArchive
from fraudguard.imaging import load_image
from fraudguard.layers import layer0_quality, layer1_metadata, layer2_pixel
from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_metadata import (
    detect_metadata_conflicts,
    inspect_file_structure,
)
from fraudguard.offline_overlay import annotate_overlay
from fraudguard.offline_policy import POLICY_VERSION, evaluate_offline_policy
from fraudguard.offline_report import compose_offline_report
from fraudguard.offline_schemas import (
    OFFLINE_LIMITATIONS_FA,
    OfflineAnalysisReport,
    OfflineAnalysisRequest,
    OfflineEvidencePackage,
    OfflineMetadataSummary,
)
from fraudguard.pixel import line_consistency
from fraudguard.pixel.noise_inconsistency import analyze_background_noise
from fraudguard.privacy import sanitize_artifact_payload
from fraudguard.retention import prune_old_artifacts
from fraudguard.schemas import (
    ArchiveEntry,
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Finding,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    LayerStatus,
    MetadataState,
    Severity,
    VerificationStatus,
)

logger = logging.getLogger(__name__)

_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_PLACEHOLDER_PHASH = "0" * 16
_AUXILIARY_DETECTOR_SOURCES = frozenset(
    {
        "pixel_residual_stats",
        "pixel_color_channels",
        "pixel_copy_move",
        "pixel_resampling",
        "pixel_doctamper",
    }
)
_SOURCE_DOCUMENT_EXTENSIONS = {"JPEG": "jpg", "PNG": "png"}
_SEVERITY_RANK: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}
_FINDING_LIMITATION_FA = (
    "شاهد کلاسیک فایل/تصویر؛ بدون بررسی محتوایی و نیازمند بررسی انسانی."
)
_TEXT_TERM_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("VLM/OCR", "استخراج محتوا"),
    ("VLM-B", "بازبینی کارشناس"),
    ("VLM-A", "استخراج محتوا"),
    ("VLM", "بازبینی کارشناس"),
)


def _offline_safe_text(text: str) -> str:
    """Remove references to the online VLM edition from reused layer texts."""
    for needle, replacement in _TEXT_TERM_REPLACEMENTS:
        if needle in text:
            text = text.replace(needle, replacement)
    return text


def _sanitize_finding(finding: Finding) -> Finding:
    title = _offline_safe_text(finding.title_fa)
    detail = _offline_safe_text(finding.detail_fa)
    if title == finding.title_fa and detail == finding.detail_fa:
        return finding
    return finding.model_copy(update={"title_fa": title, "detail_fa": detail})


def _sanitize_evidence_item(item: EvidenceItem) -> EvidenceItem:
    updates: dict[str, object] = {}
    summary = _offline_safe_text(item.summary_fa)
    if summary != item.summary_fa:
        updates["summary_fa"] = summary
    if item.limitations_fa is not None:
        limitations = _offline_safe_text(item.limitations_fa)
        if limitations != item.limitations_fa:
            updates["limitations_fa"] = limitations
    if item.applicability_reason_fa is not None:
        reason = _offline_safe_text(item.applicability_reason_fa)
        if reason != item.applicability_reason_fa:
            updates["applicability_reason_fa"] = reason
    if item.source in _AUXILIARY_DETECTOR_SOURCES and not item.raw_metrics.get(
        "auxiliary"
    ):
        raw_metrics = dict(item.raw_metrics)
        raw_metrics["auxiliary"] = True
        updates["raw_metrics"] = raw_metrics
    return item.model_copy(update=updates) if updates else item


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000.0)))


def _masked_filename(filename: str) -> str:
    if filename == "upload":
        return filename
    suffix = Path(filename).suffix[:10]
    digest = hashlib.sha256(filename.encode("utf-8")).hexdigest()[:8]
    return f"file-{digest}{suffix}"


def _fallback_layer0() -> Layer0Report:
    return Layer0Report(
        status=LayerStatus.ERROR,
        blur_score=0.0,
        is_blurry=False,
        phash_hex=_PLACEHOLDER_PHASH,
    )


def _fallback_layer1() -> Layer1Report:
    return Layer1Report(status=LayerStatus.ERROR, metadata_state=MetadataState.STRIPPED_UNKNOWN)


def _fallback_layer2() -> Layer2Report:
    return Layer2Report(status=LayerStatus.ERROR, pixel_risk=0.0)


def _collect_findings(
    layer0: Layer0Report,
    layer1: Layer1Report,
    layer2: Layer2Report,
    line_findings: list[Finding],
) -> list[Finding]:
    findings = [
        *layer0.findings,
        *layer1.findings,
        *layer2.findings,
        *line_findings,
    ]
    findings.sort(key=lambda finding: (-_SEVERITY_RANK[finding.severity], finding.layer))
    return findings


def _finding_source(finding: Finding) -> str:
    if finding.layer == 2:
        method = finding.evidence.get("method")
        if isinstance(method, str) and method:
            return f"pixel_{method}"
        return "pixel"
    if finding.layer == 1:
        return "metadata"
    if finding.layer == 0:
        return "quality"
    return f"layer{finding.layer}"


def _finding_lineage(
    finding: Finding, source: str, bbox: tuple[int, int, int, int] | None
) -> tuple[EvidenceKind, str, str, VerificationStatus, list[str]]:
    if finding.layer == 0:
        if finding.code == "L0_DUPLICATE_CANDIDATE":
            doc_id = str(finding.evidence.get("doc_id", "unknown"))
            return (
                EvidenceKind.ARCHIVE_MATCH,
                "archive:phash",
                f"archive:duplicate:{doc_id}",
                VerificationStatus.NOT_REQUIRED,
                ["archive_match"],
            )
        return (
            EvidenceKind.CLASSICAL_IMAGE,
            "quality:blur",
            "quality:blur",
            VerificationStatus.NOT_REQUIRED,
            ["layer0.blur"],
        )
    if finding.layer == 1:
        return (
            EvidenceKind.FILE_METADATA,
            "metadata:file",
            "metadata:file",
            VerificationStatus.NOT_REQUIRED,
            ["file_metadata"],
        )
    if finding.layer == 2:
        group = f"pixel:bbox:{bbox}" if bbox is not None else f"pixel:{source}"
        return (
            EvidenceKind.CLASSICAL_IMAGE,
            f"pixel:{source.removeprefix('pixel_')}",
            group,
            VerificationStatus.NOT_REQUIRED,
            [],
        )
    return (
        EvidenceKind.CLASSICAL_IMAGE,
        f"layer{finding.layer}",
        f"layer{finding.layer}",
        VerificationStatus.NOT_REQUIRED,
        [],
    )


def _evidence_item_from_finding(
    finding: Finding, index: int, *, layer2: Layer2Report | None = None
) -> EvidenceItem:
    source = _finding_source(finding)
    raw_bbox = finding.evidence.get("bbox")
    bbox: tuple[int, int, int, int] | None = None
    if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
        try:
            x, y, w, h = (int(value) for value in raw_bbox)
        except (TypeError, ValueError):
            bbox = None
        else:
            if x >= 0 and y >= 0 and w > 0 and h > 0:
                bbox = (x, y, w, h)
    kind, lineage_id, independence_group, verification, derived_from = _finding_lineage(
        finding, source, bbox
    )
    return EvidenceItem(
        evidence_id=f"ev-l{finding.layer}-{index}",
        source=source,
        code=finding.code,
        status=CheckStatus.FOUND,
        severity=finding.severity,
        summary_fa=finding.title_fa,
        raw_metrics=dict(finding.evidence),
        bbox=bbox,
        image_artifact_path=(
            layer2.overlay_path
            if finding.layer == 2 and layer2 is not None
            else None
        ),
        limitations_fa=_FINDING_LIMITATION_FA,
        evidence_kind=kind,
        lineage_id=lineage_id,
        independence_group=independence_group,
        derived_from=derived_from,
        verification_status=verification,
    )


def _check_status(status: LayerStatus, findings: list[Finding]) -> CheckStatus:
    if status is LayerStatus.ERROR:
        return CheckStatus.ERROR
    if status is LayerStatus.SKIPPED:
        return CheckStatus.SKIPPED
    return CheckStatus.FOUND if findings else CheckStatus.PASSED


def _archive_matches(
    archive: PhashArchive,
    layer0: Layer0Report,
    *,
    claim_id: str | None,
) -> list[dict[str, object]]:
    entries: dict[str, ArchiveEntry] = {}
    try:
        entries = {entry.doc_id: entry for entry in archive.entries()}
    except Exception:
        logger.exception("offline evidence package: archive read failed")
    matches: list[dict[str, object]] = []
    for candidate in layer0.duplicate_candidates:
        entry = entries.get(candidate.doc_id)
        matched_claim_id = entry.claim_id if entry is not None else None
        matches.append(
            {
                "doc_id": candidate.doc_id,
                "filename": candidate.filename,
                "hamming_distance": candidate.hamming_distance,
                "created_at": candidate.created_at.isoformat(),
                "matched_claim_id": matched_claim_id,
                "same_claim": bool(claim_id is not None and matched_claim_id == claim_id),
            }
        )
    return matches


def _record_archive_entry(
    archive: PhashArchive,
    *,
    doc_id: str,
    phash_hex: str,
    filename: str,
    claim_id: str | None,
    source: str,
) -> bool:
    existing = archive.entries()
    if any(
        entry.phash_hex == phash_hex and entry.claim_id == claim_id
        for entry in existing
    ):
        logger.info(
            "offline archive entry already exists run_id=%s claim_id=%s; skipping",
            doc_id,
            claim_id or "-",
        )
        return False
    archive.append(
        ArchiveEntry(
            doc_id=doc_id,
            phash_hex=phash_hex,
            filename=filename,
            created_at=datetime.now(UTC),
            source=source,
            claim_id=claim_id,
        )
    )
    return True


def run_offline_analysis(
    request: OfflineAnalysisRequest,
    *,
    settings: OfflineSettings | None = None,
    archive: PhashArchive | None = None,
    run_id: str | None = None,
    source: str = "offline",
) -> OfflineAnalysisReport:
    """Run layers 0-2 + line consistency, offline policy and persist artifacts."""
    active_settings = settings if settings is not None else OfflineSettings()
    if run_id is None:
        run_id = uuid.uuid4().hex
    elif not _RUN_ID_PATTERN.fullmatch(run_id):
        logger.warning("offline analysis rejected: invalid run_id")
        raise ValueError("run_id must match [A-Za-z0-9_-]+")

    if request.file_bytes is not None:
        raw = bytes(request.file_bytes)
        filename = "upload"
    else:
        path = request.file_path
        if path is None:  # pragma: no cover - request model enforces one source
            raise ValueError("OfflineAnalysisRequest requires file_path or file_bytes")
        raw = path.read_bytes()
        filename = path.name

    logger.info(
        "offline analysis start run_id=%s filename=%s bytes=%d source=%s",
        run_id,
        _masked_filename(filename),
        len(raw),
        source,
    )
    try:
        info, rgb = load_image(raw, active_settings)
    except Exception:
        logger.exception(
            "offline image load failed run_id=%s filename=%s",
            run_id,
            _masked_filename(filename),
        )
        raise
    active_archive = archive if archive is not None else PhashArchive(
        active_settings.archive_path
    )
    errors: list[str] = []

    started = time.perf_counter()
    try:
        layer0 = layer0_quality.analyze(
            rgb,
            active_archive,
            active_settings,
            doc_id=run_id,
            filename=filename,
            claim_id=request.claim_id,
            record=False,
        )
    except Exception:
        logger.exception("offline layer0 failed run_id=%s; using error fallback", run_id)
        errors.append("layer0_failed")
        layer0 = _fallback_layer0()
    duration0 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        layer1 = layer1_metadata.analyze(raw, filename=filename)
        try:
            conflict_findings = detect_metadata_conflicts(layer1)
        except Exception:
            logger.exception(
                "offline metadata consistency failed run_id=%s; continuing", run_id
            )
            conflict_findings = []
        if conflict_findings:
            layer1 = layer1.model_copy(
                update={
                    "findings": [*layer1.findings, *conflict_findings],
                    "status": (
                        LayerStatus.WARNING
                        if layer1.status is LayerStatus.OK
                        else layer1.status
                    ),
                }
            )
    except Exception:
        logger.exception("offline layer1 failed run_id=%s; using error fallback", run_id)
        errors.append("layer1_failed")
        layer1 = _fallback_layer1()
    duration1 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        layer2 = layer2_pixel.analyze(
            rgb,
            active_settings,
            run_id=run_id,
            image_format=info.format,
            source_bytes=raw,
        )
    except Exception:
        logger.exception("offline layer2 failed run_id=%s; using error fallback", run_id)
        errors.append("layer2_failed")
        layer2 = _fallback_layer2()
    duration2 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        line_findings, line_candidates = line_consistency.analyze_document_lines(
            rgb,
            image_size=(info.width, info.height),
            extreme_geometry_outlier=True,
            min_candidate_line_height=16,
        )
    except Exception:
        logger.exception("offline line consistency failed run_id=%s; continuing", run_id)
        errors.append("line_consistency_failed")
        line_findings, line_candidates = [], []
    duration3 = _elapsed_ms(started)

    try:
        noise_findings = analyze_background_noise(
            rgb, image_size=(info.width, info.height)
        )
    except Exception:
        logger.exception("offline noise consistency failed run_id=%s; continuing", run_id)
        noise_findings = []

    layer0 = layer0.model_copy(
        update={"findings": [_sanitize_finding(finding) for finding in layer0.findings]}
    )
    layer1 = layer1.model_copy(
        update={"findings": [_sanitize_finding(finding) for finding in layer1.findings]}
    )
    sanitized_layer2_findings = [
        _sanitize_finding(finding) for finding in layer2.findings
    ]
    sanitized_layer2_findings.extend(
        _sanitize_finding(finding) for finding in noise_findings
    )
    layer2 = layer2.model_copy(
        update={
            "detector_evidence": [
                _sanitize_evidence_item(item) for item in layer2.detector_evidence
            ],
            "findings": sanitized_layer2_findings,
            "status": (
                LayerStatus.WARNING
                if noise_findings and layer2.status is LayerStatus.OK
                else layer2.status
            ),
        }
    )
    line_findings = [_sanitize_finding(finding) for finding in line_findings]
    line_candidates = [
        _sanitize_evidence_item(item) for item in line_candidates
    ]
    if line_candidates and layer2.overlay_path is not None:
        overlay_file = active_settings.artifacts_dir / run_id / "overlay.png"
        if overlay_file.is_file():
            try:
                annotate_overlay(overlay_file, line_candidates)
            except Exception:
                logger.exception(
                    "offline overlay line annotation failed run_id=%s; continuing",
                    run_id,
                )

    durations = {
        "layer0": duration0,
        "layer1": duration1,
        "layer2": duration2,
        "line_consistency": duration3,
    }
    findings = _collect_findings(layer0, layer1, layer2, line_findings)
    check_statuses = {
        "layer0_quality": _check_status(layer0.status, layer0.findings),
        "layer1_metadata": _check_status(layer1.status, layer1.findings),
        "layer2_pixel": _check_status(layer2.status, layer2.findings),
        "line_consistency": (
            CheckStatus.ERROR
            if "line_consistency_failed" in errors
            else (CheckStatus.FOUND if line_findings else CheckStatus.PASSED)
        ),
    }
    missing_checks = [
        name
        for name, check_status in check_statuses.items()
        if check_status in (CheckStatus.ERROR, CheckStatus.SKIPPED)
    ]
    coverage = round(
        (len(check_statuses) - len(missing_checks)) / len(check_statuses), 4
    )

    classical_evidence = list(layer2.detector_evidence)
    classical_evidence.extend(line_candidates)
    for layer_report in (layer0, layer1, layer2):
        for index, finding in enumerate(layer_report.findings, start=1):
            classical_evidence.append(
                _evidence_item_from_finding(finding, index, layer2=layer2)
            )

    image_quality: dict[str, object] = {
        "blur_score": layer0.blur_score,
        "is_blurry": layer0.is_blurry,
        "layer0_status": layer0.status.value,
        "pixel_risk": layer2.pixel_risk,
        "hotspot_count": len(layer2.hotspots),
        "detector_scores": dict(layer2.detector_scores),
        "heatmap_path": layer2.heatmap_path,
        "overlay_path": layer2.overlay_path,
        "width": info.width,
        "height": info.height,
    }
    if layer2.image_format is not None:
        image_quality["image_format"] = layer2.image_format

    package = OfflineEvidencePackage(
        analysis_id=run_id,
        image_quality=image_quality,
        classical_evidence=classical_evidence,
        check_statuses=check_statuses,
        missing_checks=missing_checks,
        classical_coverage=coverage,
        archive_matches=_archive_matches(
            active_archive, layer0, claim_id=request.claim_id
        ),
        content_checked=False,
    )
    public_result, internal_result = evaluate_offline_policy(
        package, is_blurry=layer0.is_blurry
    )
    try:
        file_structure = inspect_file_structure(raw, info.format)
    except Exception:
        logger.exception(
            "offline file structure inspection failed run_id=%s; continuing", run_id
        )
        file_structure = {}
    metadata_summary = OfflineMetadataSummary(
        metadata_state=layer1.metadata_state,
        exif_fields_count=len(layer1.exif),
        xmp_fields_count=len(layer1.xmp),
        xmp_history_events=len(layer1.xmp_history),
        editor_markers=list(layer1.editor_markers),
        messenger_markers=list(layer1.messenger_markers),
        timestamp_anomalies_count=len(layer1.timestamp_anomalies),
        dimension_mismatch_detected=any(
            finding.code == "L1_DIMENSION_MISMATCH" for finding in findings
        ),
        metadata_conflicts_count=sum(
            1
            for finding in findings
            if finding.code == "L1_METADATA_CONFLICT"
        ),
        file_structure=file_structure,
    )
    report = OfflineAnalysisReport(
        schema_version=1,
        analysis_id=run_id,
        claim_id=request.claim_id,
        image=info,
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        hotspots=list(layer2.hotspots),
        metadata_summary=metadata_summary,
        line_consistency_candidates=list(line_candidates),
        findings=findings,
        evidence_package=package,
        public_result=public_result,
        internal_result=internal_result,
        content_checked=False,
        limitations_fa=list(OFFLINE_LIMITATIONS_FA),
        errors=errors,
        durations_ms=durations,
        policy_version=POLICY_VERSION,
    )
    report = report.model_copy(update={"plain_report_fa": compose_offline_report(report)})

    logger.info(
        "offline layers completed run_id=%s statuses=%s durations_ms=%s errors=%s",
        run_id,
        {
            "layer0": layer0.status.value,
            "layer1": layer1.status.value,
            "layer2": layer2.status.value,
        },
        durations,
        errors,
    )
    analysis_ok = (
        layer0.status is not LayerStatus.ERROR
        and layer2.status is not LayerStatus.ERROR
    )
    if analysis_ok:
        try:
            _record_archive_entry(
                active_archive,
                doc_id=run_id,
                phash_hex=layer0.phash_hex,
                filename=filename,
                claim_id=request.claim_id,
                source=source,
            )
        except Exception:
            logger.exception("offline archive record failed run_id=%s", run_id)
    else:
        logger.info("offline analysis incomplete run_id=%s; archive not updated", run_id)

    report_path = active_settings.artifacts_dir / run_id / "report.json"
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        stored_report = sanitize_artifact_payload(report.model_dump(mode="json"))
        report_path.write_text(
            json.dumps(stored_report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        logger.exception(
            "offline report artifact write failed run_id=%s path=%s", run_id, report_path
        )
    else:
        logger.info(
            "offline report artifact saved run_id=%s path=%s",
            run_id,
            report_path.as_posix(),
        )
    if active_settings.store_source_document:
        extension = _SOURCE_DOCUMENT_EXTENSIONS.get(info.format, "bin")
        source_path = active_settings.artifacts_dir / run_id / f"document.{extension}"
        try:
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_bytes(raw)
        except OSError:
            logger.exception("offline source document write failed run_id=%s", run_id)
        else:
            logger.info(
                "offline source document saved run_id=%s format=%s bytes=%d",
                run_id,
                info.format,
                len(raw),
            )
    try:
        removed = prune_old_artifacts(
            active_settings.artifacts_dir, active_settings.artifact_retention_days
        )
    except Exception:
        logger.exception("offline artifact retention cleanup failed run_id=%s", run_id)
    else:
        if removed:
            logger.info(
                "offline artifact retention removed run_id=%s count=%d",
                run_id,
                len(removed),
            )
    logger.info(
        "offline analysis done run_id=%s public_status=%s verdict=%s priority=%s "
        "analysis_status=%s findings=%d errors=%d",
        run_id,
        report.public_result.status.value,
        report.internal_result.verdict.value,
        report.internal_result.priority.value,
        report.internal_result.analysis_status.value,
        len(report.findings),
        len(report.errors),
    )
    return report
