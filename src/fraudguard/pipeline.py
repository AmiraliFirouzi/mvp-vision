"""End-to-end orchestration of layers 0 to 4 (the only module that knows every layer).

Layer failures degrade softly: each layer call is wrapped so an unexpected
error becomes a schema-valid report with ``status=ERROR`` and the remaining
layers still run. Input validation errors (unreadable image, invalid run_id,
missing VLM configuration when mock mode is off) raise before side effects.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import time
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
from PIL import Image

from fraudguard.archive import PhashArchive
from fraudguard.config import Settings
from fraudguard.imaging import load_image
from fraudguard.layers import (
    layer0_quality,
    layer1_metadata,
    layer2_pixel,
    layer3_vlm,
    layer4_audit,
    typography,
)
from fraudguard.logs import redact_secrets, register_secret
from fraudguard.pixel import line_consistency, text_consistency
from fraudguard.policy import POLICY_VERSION, evaluate_policy, validate_vlm_review
from fraudguard.privacy import sanitize_artifact_payload, sanitize_vlm_response_text
from fraudguard.report import ReportComposer
from fraudguard.retention import prune_old_artifacts
from fraudguard.schemas import (
    VLM_A_LINEAGE_ID,
    AnalysisReport,
    AnalysisRequest,
    ArchiveEntry,
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    EvidencePackage,
    ExtractedField,
    Finding,
    Hotspot,
    InvoiceExtraction,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    LayerStatus,
    MetadataState,
    ReadStatus,
    Severity,
    VerificationStatus,
)
from fraudguard.vlm.base import VLMClient
from fraudguard.vlm.factory import build_vlm_clients
from fraudguard.vlm.review_input import prepare_vlm_review_input
from fraudguard.vlm.reviewer import VLM_B_SYSTEM_PROMPT_VERSION, review_evidence

logger = logging.getLogger(__name__)

_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_PLACEHOLDER_PHASH = "0" * 16
_MAX_CONDITIONAL_REREADS = 3
_MIME_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png"}
_SOURCE_DOCUMENT_EXTENSIONS = {"JPEG": "jpg", "PNG": "png"}
_SEVERITY_RANK: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000.0)))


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


def _fallback_layer3(client: VLMClient) -> Layer3Report:
    return Layer3Report(status=LayerStatus.ERROR, model=client.model, mock=client.is_mock)


def _hotspot_location(
    hotspot: Hotspot, image_size: tuple[int, int] | None
) -> str:
    x, y, w, h = hotspot.bbox
    if image_size is None or image_size[0] <= 0 or image_size[1] <= 0:
        return f"کادر ({x}, {y}, {w}, {h})"
    width, height = image_size
    cx = x + w / 2
    cy = y + h / 2
    vertical = "بالا" if cy < height / 3 else ("پایین" if cy > 2 * height / 3 else "میانه")
    horizontal = "چپ" if cx < width / 3 else ("راست" if cx > 2 * width / 3 else "میانه")
    label = f"{vertical}-{horizontal}" if not (vertical == horizontal == "میانه") else "میانه"
    return f"{label} (کادر {x}, {y}, {w}, {h})"


def _build_layer3_context(
    layer0: Layer0Report,
    layer1: Layer1Report,
    layer2: Layer2Report,
    *,
    image_size: tuple[int, int] | None = None,
) -> str:
    if layer0.status is LayerStatus.ERROR:
        quality = "بررسی کیفیت تصویر انجام نشد."
    else:
        quality = "تصویر تار است." if layer0.is_blurry else "وضوح تصویر قابل قبول است."
        if layer0.duplicate_candidates:
            quality += " سند مشابه در آرشیو پیدا شد."
        else:
            quality += " سند مشابهی در آرشیو پیدا نشد."

    if layer1.status is LayerStatus.ERROR:
        metadata = "بررسی متادیتا انجام نشد."
    else:
        camera = " ".join(
            part
            for part in (
                layer1.exif.get("Make", "").strip(),
                layer1.exif.get("Model", "").strip(),
            )
            if part
        )
        parts = [f"وضعیت متادیتا={layer1.metadata_state.value}"]
        parts.append(f"دوربین={camera}" if camera else "دوربین=نامشخص")
        software = layer1.exif.get("Software", "").strip()
        if software:
            parts.append(f"نرم‌افزار={software}")
        parts.append(
            "نشانه‌های ویرایش="
            + (", ".join(layer1.editor_markers) if layer1.editor_markers else "ندارد")
        )
        parts.append(
            "نشانه‌های پیام‌رسان="
            + (", ".join(layer1.messenger_markers) if layer1.messenger_markers else "ندارد")
        )
        if layer1.timestamp_anomalies:
            parts.append(
                "ناهنجاری‌های زمانی="
                + "; ".join(
                    f"{anomaly.field}: {anomaly.reason_fa}"
                    for anomaly in layer1.timestamp_anomalies
                )
            )
        metadata = "؛ ".join(parts)

    if layer2.status is LayerStatus.ERROR:
        pixel = "تحلیل پیکسلی انجام نشد."
    elif layer2.hotspots:
        locations = "، ".join(
            _hotspot_location(hotspot, image_size) for hotspot in layer2.hotspots
        )
        pixel = (
            f"pixel_risk={layer2.pixel_risk:.2f}؛ الگوی ناهمگن موضعی در این موقعیت‌های "
            f"تقریبی گزارش شد: {locations}. خودت این نواحی از تصویر را با دقت بصری "
            "بررسی کن؛ این فقط یک سرنخ است و به‌تنهایی حکم نیست."
        )
    else:
        pixel = (
            f"pixel_risk={layer2.pixel_risk:.2f}؛ "
            "تحلیل پیکسلی الگوی ناهمگن موضعی پیدا نکرد."
        )
    return (
        f"- کیفیت تصویر: {quality}\n"
        f"- متادیتا: {metadata}\n"
        f"- تحلیل پیکسلی: {pixel}"
    )


def _decimal_text(value: object) -> str | None:
    return None if value is None else str(value)


def _extraction_numbers(extraction: InvoiceExtraction | None) -> dict[str, object] | None:
    if extraction is None:
        return None
    return {
        "issue_date_raw": extraction.issue_date_raw,
        "declared_total": _decimal_text(extraction.declared_total),
        "items": [
            {
                "quantity": _decimal_text(item.quantity),
                "unit_price": _decimal_text(item.unit_price),
                "line_total": _decimal_text(item.line_total),
            }
            for item in extraction.items
        ],
    }


def _log_evidence(run_id: str, report: AnalysisReport) -> None:
    hotspots = [
        {"bbox": list(hotspot.bbox), "score": round(hotspot.score, 2), "method": hotspot.method}
        for hotspot in report.layer2.hotspots
    ]
    findings = [
        {"layer": finding.layer, "code": finding.code, "severity": finding.severity.value}
        for finding in report.findings
    ]
    logger.info(
        "analysis evidence run_id=%s pixel_risk=%.2f hotspots=%s extracted_numbers=%s "
        "findings=%s",
        run_id,
        report.layer2.pixel_risk,
        json.dumps(hotspots, ensure_ascii=False),
        json.dumps(_extraction_numbers(report.layer3.extraction), ensure_ascii=False),
        json.dumps(findings, ensure_ascii=False),
    )


def _record_archive_entry(
    archive: PhashArchive,
    *,
    doc_id: str,
    phash_hex: str,
    filename: str,
    claim_id: str | None,
) -> bool:
    """Append one archive entry for a completed analysis (ADR-041).

    Returns ``True`` when a new row was written, ``False`` when an identical
    ``(phash_hex, claim_id)`` row already exists (retry/re-upload).
    """
    existing = archive.entries()
    if any(
        entry.phash_hex == phash_hex and entry.claim_id == claim_id
        for entry in existing
    ):
        logger.info(
            "archive entry already exists run_id=%s claim_id=%s; skipping",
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
            source="ui",
            claim_id=claim_id,
        )
    )
    return True


def _masked_filename(filename: str) -> str:
    """Avoid writing a possibly personal filename into logs."""
    if filename == "upload":
        return filename
    suffix = Path(filename).suffix[:10]
    digest = hashlib.sha256(filename.encode("utf-8")).hexdigest()[:8]
    return f"file-{digest}{suffix}"


def _sanitize_vlm_trace(
    trace: list[dict[str, object]],
) -> list[dict[str, object]]:
    sanitized: list[dict[str, object]] = []
    for item in trace:
        entry: dict[str, object] = {}
        for key, value in item.items():
            if not isinstance(value, str):
                entry[key] = value
                continue
            redacted = redact_secrets(value)
            if key == "response_text":
                entry[key] = sanitize_vlm_response_text(redacted)
            else:
                entry[key] = redacted
        sanitized.append(entry)
    return sanitized


def _write_vlm_raw_artifact(
    path: Path,
    *,
    run_id: str,
    report: AnalysisReport,
    trace: list[dict[str, object]],
) -> None:
    payload = {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "model": report.layer3.model,
        "mock": report.layer3.mock,
        "latency_ms": report.layer3.latency_ms,
        "calls": _sanitize_vlm_trace(trace),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _collect_findings(
    reports: tuple[
        Layer0Report, Layer1Report, Layer2Report, Layer3Report, Layer4Report
    ],
) -> list[Finding]:
    findings = [finding for report in reports for finding in report.findings]
    findings.sort(key=lambda finding: (-_SEVERITY_RANK[finding.severity], finding.layer))
    return findings


_CORE_CHECK_NAMES = (
    "layer0_quality",
    "layer1_metadata",
    "layer2_pixel",
    "extraction",
    "math_audit",
    "date_audit",
)
_LAYER_EVIDENCE_SOURCES = {0: "quality", 1: "metadata", 2: "pixel", 3: "vlm", 4: "audit"}
_UNAVAILABLE_STATUSES = (LayerStatus.ERROR, LayerStatus.SKIPPED)


def _finding_source(finding: Finding) -> str:
    if finding.layer == 2:
        method = finding.evidence.get("method")
        if isinstance(method, str) and method:
            return f"pixel_{method}"
    if finding.layer == 3:
        evidence_source = finding.evidence.get("source")
        if evidence_source == "typography_pass":
            return "typography"
        if evidence_source == "digit_script_pass":
            return "digit_scripts"
        if "anomaly_code" in finding.evidence:
            return "vlm_visual"
        if "issues" in finding.evidence:
            return "vlm_extraction"
    if finding.layer == 4:
        return "audit"
    return _LAYER_EVIDENCE_SOURCES.get(finding.layer, f"layer{finding.layer}")


def _finding_lineage(
    finding: Finding, source: str, bbox: tuple[int, int, int, int] | None
) -> tuple[
    EvidenceKind, str, str, VerificationStatus, list[str]
]:
    """Classify one finding by origin, lineage, independence and verification."""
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
    if finding.layer == 3:
        kind = (
            EvidenceKind.VLM_EXTRACTION
            if source == "vlm_extraction"
            else EvidenceKind.VLM_VISUAL
        )
        derived_from = ["extraction"] if source in {"typography", "digit_scripts"} else []
        return (
            kind,
            VLM_A_LINEAGE_ID,
            VLM_A_LINEAGE_ID,
            VerificationStatus.UNVERIFIED,
            derived_from,
        )
    if finding.layer == 4:
        return (
            EvidenceKind.DETERMINISTIC_AUDIT,
            VLM_A_LINEAGE_ID,
            VLM_A_LINEAGE_ID,
            VerificationStatus.NOT_REQUIRED,
            ["extraction"],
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
    kind, lineage_id, independence_group, verification, derived_from = (
        _finding_lineage(finding, source, bbox)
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
        evidence_kind=kind,
        lineage_id=lineage_id,
        independence_group=independence_group,
        derived_from=derived_from,
        verification_status=verification,
    )


def _encode_rgb_png(rgb: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="PNG")
    return buffer.getvalue()


def _field_has_value(field: ExtractedField) -> bool:
    return any(
        isinstance(value, str) and value.strip()
        for value in (field.value_normalized, field.value_raw)
    )


def _append_reread_evidence(
    classical_evidence: list[EvidenceItem],
    *,
    layer3: Layer3Report,
    image_size: tuple[int, int] | None,
) -> None:
    """Add conditional crop re-reads as non-independent VLM-A evidence."""
    if not layer3.field_rereads or layer3.extraction is None:
        return
    width, height = image_size if image_size is not None else (0, 0)
    for index, field_name in enumerate(sorted(layer3.field_rereads), start=1):
        reread = layer3.field_rereads[field_name]
        original = layer3.extraction.field_metadata.get(field_name)
        if original is None:
            continue
        original_has_value = _field_has_value(original)
        reread_has_value = _field_has_value(reread)
        inconclusive = reread.read_status in (
            ReadStatus.UNREADABLE,
            ReadStatus.MISSING,
        ) or (original_has_value and not reread_has_value)
        agrees: bool | None
        if inconclusive:
            agrees = None
            code = "L3_FIELD_REREAD_INCONCLUSIVE"
            status = CheckStatus.ERROR
            severity = Severity.INFO
            summary_fa = (
                f"بازخوانی مشروط برش فیلد «{field_name}» نتیجهٔ قطعی نداد "
                f"({reread.read_status.value})؛ شاهد تأیید یا اختلاف محسوب نمی‌شود "
                "(تبار: vlm-a-crop-reread؛ شاهد مستقل نیست)."
            )
        else:
            agrees = layer3_vlm.field_values_agree(field_name, original, reread)
            if agrees:
                code = "L3_FIELD_REREAD_AGREEMENT"
                status = CheckStatus.PASSED
                severity = Severity.INFO
                summary_fa = (
                    f"بازخوانی مشروط برش فیلد «{field_name}» با مقدار استخراج اولیه "
                    "هم‌خوان بود (تبار: vlm-a-crop-reread؛ شاهد مستقل نیست)."
                )
            else:
                code = "L3_FIELD_REREAD_DISAGREEMENT"
                status = CheckStatus.FOUND
                severity = Severity.MEDIUM
                summary_fa = (
                    f"بازخوانی مشروط برش فیلد «{field_name}» با مقدار استخراج اولیه "
                    "ناهم‌خوان بود؛ این شاهد مستقل نیست و می‌تواند ناشی از خطای خوانش یا "
                    "برش باشد؛ نیازمند بازبینی انسانی است (تبار: vlm-a-crop-reread)."
                )
        if original.read_status is ReadStatus.AMBIGUOUS:
            reason = layer3_vlm.REREAD_REASON_AMBIGUOUS
        elif original.read_status is ReadStatus.UNREADABLE:
            reason = layer3_vlm.REREAD_REASON_UNREADABLE
        else:
            reason = layer3_vlm.REREAD_REASON_CONTRADICTION
        bbox = (
            original.clamp_bbox_pixels(width, height)
            if image_size is not None
            else None
        )
        crop_bbox = (
            original.padded_bbox_pixels(
                width,
                height,
                padding_ratio=layer3_vlm.CROP_REREAD_PADDING_RATIO,
                min_padding=layer3_vlm.CROP_REREAD_MIN_PADDING,
            )
            if image_size is not None
            else None
        )
        raw_metrics: dict[str, object] = {
            "field": field_name,
            "reason": reason,
            "agrees": agrees,
            "original_read_status": original.read_status.value,
            "reread_read_status": reread.read_status.value,
            "lineage_id": reread.lineage_id,
        }
        if crop_bbox is not None:
            raw_metrics["crop_bbox"] = list(crop_bbox)
        if field_name not in layer3_vlm.PII_REREAD_FIELDS:
            raw_metrics.update(
                {
                    "original_value_raw": original.value_raw,
                    "original_value_normalized": original.value_normalized,
                    "reread_value_raw": reread.value_raw,
                    "reread_value_normalized": reread.value_normalized,
                }
            )
        classical_evidence.append(
            EvidenceItem(
                evidence_id=f"ev-l3-reread-{index}",
                source="vlm_a_crop_reread",
                code=code,
                status=status,
                severity=severity,
                summary_fa=summary_fa,
                raw_metrics=raw_metrics,
                bbox=bbox,
                image_artifact_path=None,
                applicable=True,
                applicability_reason_fa=None,
                limitations_fa=(
                    "بازخوانی با همان VLM-A روی برش فیلد انجام شده است؛ شاهد مستقل جدید "
                    "نیست؛ اختلاف یا نتیجهٔ نامشخص می‌تواند ناشی از خطای خوانش یا برش ناقص "
                    "باشد و به‌تنهایی نشانهٔ دست‌کاری نیست."
                ),
                evidence_kind=EvidenceKind.VLM_EXTRACTION,
                lineage_id=reread.lineage_id,
                independence_group=reread.lineage_id,
                derived_from=[f"field_metadata.{field_name}"],
                verification_status=VerificationStatus.UNVERIFIED,
            )
        )


def _run_typography_visual_check(
    *,
    raw: bytes,
    settings: Settings,
    run_id: str,
    layer3: Layer3Report,
    client: VLMClient,
    trace: list[dict[str, object]],
) -> Layer3Report:
    """Run the focused A/B typography pass in the VLM-B visual stage (ADR-085).

    VLM-A stays extraction-only. The existing typography module builds the
    labelled contact sheet and A=holder/B/C=reference strip and asks the VLM-B
    role to compare them; the finding remains VLM_VISUAL/UNVERIFIED (never a
    strong independent signal). Disabled or mock runs skip it without calling
    the client so deterministic mock replay stays network-free.
    """
    if (
        not settings.vlm_review_enabled
        or not settings.vlm_typography_check
        or client.is_mock
        or layer3.status is not LayerStatus.OK
        or layer3.extraction is None
    ):
        return layer3
    holder_name = layer3.extraction.holder_name
    if not (isinstance(holder_name, str) and holder_name.strip()):
        return layer3.model_copy(
            update={
                "subcheck_status": {
                    **layer3.subcheck_status,
                    "typography": CheckStatus.NOT_APPLICABLE,
                }
            }
        )
    started = time.perf_counter()
    try:
        status, extra_findings = typography.inspect_identity_typography(
            raw,
            client=client,
            trace=trace,
            artifact_dir=settings.artifacts_dir / run_id / "typography",
        )
    except Exception:
        logger.exception(
            "typography visual check failed run_id=%s; continuing without it", run_id
        )
        status, extra_findings = CheckStatus.ERROR, []
    existing_codes = {finding.code for finding in layer3.findings}
    merged_findings = list(layer3.findings)
    for finding in extra_findings:
        if finding.code not in existing_codes:
            merged_findings.append(finding)
            existing_codes.add(finding.code)
    subcheck_status = {**layer3.subcheck_status, "typography": status}
    logger.info(
        "typography visual check run_id=%s status=%s findings_added=%d model=%s "
        "mock=%s latency_ms=%d",
        run_id,
        status.value,
        len(merged_findings) - len(layer3.findings),
        client.model,
        client.is_mock,
        _elapsed_ms(started),
    )
    return layer3.model_copy(
        update={
            "findings": merged_findings,
            "subcheck_status": subcheck_status,
        }
    )


def build_evidence_package(
    *,
    analysis_id: str,
    layer0: Layer0Report,
    layer1: Layer1Report,
    layer2: Layer2Report,
    layer3: Layer3Report,
    layer4: Layer4Report,
    archive: PhashArchive | None = None,
    image_size: tuple[int, int] | None = None,
    claim_id: str | None = None,
) -> EvidencePackage:
    """Assemble the standard EvidencePackage consumed by VLM-B/policy (plan §5.5)."""
    classical_evidence: list[EvidenceItem] = list(layer2.detector_evidence)
    for layer_report in (layer0, layer1, layer2, layer3, layer4):
        layer_index = 0
        for finding in layer_report.findings:
            layer_index += 1
            classical_evidence.append(
                _evidence_item_from_finding(finding, layer_index, layer2=layer2)
            )
    _append_reread_evidence(
        classical_evidence, layer3=layer3, image_size=image_size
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
    }
    if layer2.image_format is not None:
        image_quality["image_format"] = layer2.image_format
    if image_size is not None:
        image_quality["width"] = image_size[0]
        image_quality["height"] = image_size[1]

    entries: dict[str, ArchiveEntry] = {}
    if archive is not None:
        try:
            entries = {entry.doc_id: entry for entry in archive.entries()}
        except Exception:
            logger.exception("evidence package: archive read failed")
    archive_matches: list[dict[str, object]] = []
    for candidate in layer0.duplicate_candidates:
        entry = entries.get(candidate.doc_id)
        matched_claim_id = entry.claim_id if entry is not None else None
        archive_matches.append(
            {
                "doc_id": candidate.doc_id,
                "filename": candidate.filename,
                "hamming_distance": candidate.hamming_distance,
                "created_at": candidate.created_at.isoformat(),
                "matched_claim_id": matched_claim_id,
                "same_claim": bool(
                    claim_id is not None and matched_claim_id == claim_id
                ),
            }
        )

    completed: dict[str, bool] = {
        "layer0_quality": layer0.status not in _UNAVAILABLE_STATUSES,
        "layer1_metadata": layer1.status not in _UNAVAILABLE_STATUSES,
        "layer2_pixel": layer2.status not in _UNAVAILABLE_STATUSES,
        "extraction": (
            layer3.status is LayerStatus.OK and layer3.extraction is not None
        ),
        "math_audit": (
            layer4.status not in _UNAVAILABLE_STATUSES and layer4.math_ok is not None
        ),
        "date_audit": (
            layer4.status not in _UNAVAILABLE_STATUSES
            and layer4.date_valid is not None
        ),
    }
    missing_checks = [name for name in _CORE_CHECK_NAMES if not completed[name]]
    attempted = len(_CORE_CHECK_NAMES)
    completed_count = sum(completed.values())
    for name, status in layer3.subcheck_status.items():
        if status in (CheckStatus.PASSED, CheckStatus.FOUND, CheckStatus.ERROR):
            attempted += 1
            if status is CheckStatus.ERROR:
                missing_checks.append(name)
            else:
                completed_count += 1
    coverage = round(completed_count / attempted, 4) if attempted else 0.0
    return EvidencePackage(
        analysis_id=analysis_id,
        image_quality=image_quality,
        classical_evidence=classical_evidence,
        extraction=layer3.extraction,
        audit_checks=list(layer4.audit_checks),
        missing_checks=missing_checks,
        analysis_coverage=coverage,
        archive_matches=archive_matches,
    )


def run_analysis(
    request: AnalysisRequest,
    *,
    settings: Settings,
    archive: PhashArchive | None = None,
    client: VLMClient | None = None,
    run_id: str | None = None,
    today: date | None = None,
) -> AnalysisReport:
    """Run layers 0-4, apply the single policy engine and compose the report."""
    for api_key in settings.vlm_api_keys():
        register_secret(api_key)
    if run_id is None:
        run_id = uuid.uuid4().hex
    elif not _RUN_ID_PATTERN.fullmatch(run_id):
        logger.warning("analysis rejected: invalid run_id")
        raise ValueError("run_id must match [A-Za-z0-9_-]+")

    if request.file_bytes is not None:
        raw = bytes(request.file_bytes)
        filename = "upload"
    else:
        path = request.file_path
        if path is None:  # pragma: no cover - AnalysisRequest enforces one source
            raise ValueError("AnalysisRequest requires file_path or file_bytes")
        raw = path.read_bytes()
        filename = path.name

    connection_a = settings.vlm_connection("a")
    connection_b = settings.vlm_connection("b")
    logger.info(
        "analysis start run_id=%s filename=%s bytes=%d mock=%s model_a=%s model_b=%s",
        run_id,
        _masked_filename(filename),
        len(raw),
        settings.vlm_mock_mode,
        connection_a.model or "-",
        connection_b.model or "-",
    )
    try:
        info, rgb = load_image(raw, settings)
    except Exception:
        logger.exception(
            "image load failed run_id=%s filename=%s", run_id, _masked_filename(filename)
        )
        raise
    mime_type = _MIME_TYPES[info.format]
    try:
        if client is not None:
            vlm_a_client = client
            vlm_b_client = client
        else:
            vlm_a_client, vlm_b_client = build_vlm_clients(settings)
    except Exception:
        logger.exception(
            "VLM client setup failed run_id=%s mock=%s model_a=%s model_b=%s",
            run_id,
            settings.vlm_mock_mode,
            connection_a.model or "-",
            connection_b.model or "-",
        )
        raise
    active_archive = archive if archive is not None else PhashArchive(settings.archive_path)

    started = time.perf_counter()
    try:
        layer0 = layer0_quality.analyze(
            rgb,
            active_archive,
            settings,
            doc_id=run_id,
            filename=filename,
            claim_id=request.claim_id,
            record=False,
        )
    except Exception:
        logger.exception("layer0 failed run_id=%s; using error fallback", run_id)
        layer0 = _fallback_layer0()
    duration0 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        layer1 = layer1_metadata.analyze(raw, filename=filename)
    except Exception:
        logger.exception("layer1 failed run_id=%s; using error fallback", run_id)
        layer1 = _fallback_layer1()
    duration1 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        layer2 = layer2_pixel.analyze(
            rgb,
            settings,
            run_id=run_id,
            image_format=info.format,
            source_bytes=raw,
        )
    except Exception:
        logger.exception("layer2 failed run_id=%s; using error fallback", run_id)
        layer2 = _fallback_layer2()
    duration2 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        line_findings, line_evidence = line_consistency.analyze_document_lines(
            rgb,
            image_size=(info.width, info.height),
        )
    except Exception:
        logger.exception("line consistency analysis failed run_id=%s; continuing", run_id)
        line_findings, line_evidence = [], []
    if line_evidence:
        line_updates: dict[str, object] = {
            "detector_evidence": [*layer2.detector_evidence, *line_evidence],
            "findings": [*layer2.findings, *line_findings],
        }
        if line_findings and layer2.status is LayerStatus.OK:
            line_updates["status"] = LayerStatus.WARNING
        layer2 = layer2.model_copy(update=line_updates)
        logger.info(
            "line consistency run_id=%s lines=%d candidates=%d",
            run_id,
            len(line_evidence),
            len(line_findings),
        )
    duration2 += _elapsed_ms(started)

    vlm_trace: list[dict[str, object]] = []
    started = time.perf_counter()
    try:
        layer3 = layer3_vlm.analyze(
            raw,
            client=vlm_a_client,
            mime_type=mime_type,
            trace=vlm_trace,
        )
    except Exception:
        logger.exception("layer3 failed run_id=%s; using error fallback", run_id)
        layer3 = _fallback_layer3(vlm_a_client)
    duration3 = _elapsed_ms(started)

    started = time.perf_counter()
    try:
        layer4 = layer4_audit.audit(
            layer3.extraction,
            declared_total=request.declared_total,
            declared_date=request.declared_date,
            today=today,
            max_age_days=settings.max_invoice_age_days,
        )
    except Exception:
        logger.exception("layer4 failed run_id=%s; using error fallback", run_id)
        layer4 = Layer4Report(status=LayerStatus.ERROR)
    duration4 = _elapsed_ms(started)

    reread_started = time.perf_counter()
    if layer3.status is LayerStatus.OK and layer3.extraction is not None:
        targets = layer3_vlm.crop_reread_targets(
            layer3.extraction, layer4.audit_checks
        )
        field_rereads: dict[str, ExtractedField] = {}
        for field_name, _reason in targets[:_MAX_CONDITIONAL_REREADS]:
            field = layer3.extraction.field_metadata.get(field_name)
            if field is None:
                continue
            bbox = field.padded_bbox_pixels(
                info.width,
                info.height,
                padding_ratio=layer3_vlm.CROP_REREAD_PADDING_RATIO,
                min_padding=layer3_vlm.CROP_REREAD_MIN_PADDING,
            )
            if bbox is None:
                continue
            x, y, w, h = bbox
            try:
                crop_png = _encode_rgb_png(rgb[y : y + h, x : x + w])
            except Exception:
                logger.exception(
                    "conditional crop reread encode failed run_id=%s field=%s",
                    run_id,
                    field_name,
                )
                continue
            reread = layer3_vlm.reread_field_crop(
                crop_png,
                client=vlm_a_client,
                field_name=field_name,
                trace=vlm_trace,
            )
            if reread is not None:
                field_rereads[field_name] = reread
        if field_rereads:
            layer3 = layer3.model_copy(update={"field_rereads": field_rereads})
        if targets:
            logger.info(
                "conditional crop reread run_id=%s targets=%d done=%d fields=%s",
                run_id,
                len(targets),
                len(field_rereads),
                ",".join(sorted(field_rereads)) or "-",
            )
    duration3 += _elapsed_ms(reread_started)
    layer3 = _run_typography_visual_check(
        raw=raw,
        settings=settings,
        run_id=run_id,
        layer3=layer3,
        client=vlm_b_client,
        trace=vlm_trace,
    )
    consistency_started = time.perf_counter()
    if layer3.extraction is not None:
        try:
            field_findings, field_evidence = text_consistency.analyze_extracted_fields(
                rgb,
                layer3.extraction,
                image_size=(info.width, info.height),
            )
        except Exception:
            logger.exception(
                "field consistency analysis failed run_id=%s; continuing", run_id
            )
            field_findings, field_evidence = [], []
        if field_evidence:
            layer2_updates: dict[str, object] = {
                "detector_evidence": [*layer2.detector_evidence, *field_evidence],
                "findings": [*layer2.findings, *field_findings],
            }
            if field_findings and layer2.status is LayerStatus.OK:
                layer2_updates["status"] = LayerStatus.WARNING
            layer2 = layer2.model_copy(update=layer2_updates)
            logger.info(
                "field consistency run_id=%s fields=%d candidates=%d",
                run_id,
                len(field_evidence),
                len(field_findings),
            )
    duration2 += _elapsed_ms(consistency_started)

    durations = {
        "layer0": duration0,
        "layer1": duration1,
        "layer2": duration2,
        "layer3": duration3,
        "layer4": duration4,
    }
    logger.info(
        "layers completed run_id=%s statuses=%s durations_ms=%s",
        run_id,
        {
            "layer0": layer0.status.value,
            "layer1": layer1.status.value,
            "layer2": layer2.status.value,
            "layer3": layer3.status.value,
            "layer4": layer4.status.value,
        },
        durations,
    )
    evidence_package = build_evidence_package(
        analysis_id=run_id,
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        layer3=layer3,
        layer4=layer4,
        archive=active_archive,
        image_size=(info.width, info.height),
        claim_id=request.claim_id,
    )
    review_input = None
    try:
        review_input = prepare_vlm_review_input(
            package=evidence_package,
            rgb=rgb,
            heatmap_file=settings.artifacts_dir / run_id / "heatmap.png",
            overlay_file=settings.artifacts_dir / run_id / "overlay.png",
            mask_file=settings.artifacts_dir / run_id / "doctamper_mask.png",
        )
    except Exception:
        logger.exception("vlm review input preparation failed run_id=%s", run_id)
    else:
        logger.info(
            "vlm review input prepared run_id=%s panels=%s crops=%d review_text_chars=%d",
            run_id,
            ",".join(review_input.panels),
            len(review_input.crops),
            len(review_input.review_text),
        )
    vlm_review = None
    vlm_review_model: str | None = None
    vlm_review_mock: bool | None = None
    review_errors: tuple[str, ...] = ()
    if settings.vlm_review_enabled and review_input is not None:
        try:
            review_outcome = review_evidence(
                client=vlm_b_client,
                review_input=review_input,
                trace=vlm_trace,
                validator=lambda candidate: validate_vlm_review(
                    candidate, evidence_package
                ),
            )
        except Exception:
            logger.exception(
                "vlm review failed run_id=%s; continuing without review", run_id
            )
            review_errors = ("vlm_review_exception",)
        else:
            vlm_review = review_outcome.review
            vlm_review_model = review_outcome.model
            vlm_review_mock = review_outcome.mock
            review_errors = review_outcome.validation_errors
            logger.info(
                "vlm review done run_id=%s status=%s model=%s mock=%s latency_ms=%d assessment=%s",
                run_id,
                review_outcome.status.value,
                review_outcome.model,
                review_outcome.mock,
                review_outcome.latency_ms,
                review_outcome.review.assessment.value if review_outcome.review else "-",
            )
    elif settings.vlm_review_enabled:
        logger.info("vlm review skipped run_id=%s reason=review_input_unavailable", run_id)
        review_errors = ("vlm_review_input_unavailable",)
    else:
        review_errors = ("vlm_review_disabled",)
    public_result, internal_result = evaluate_policy(
        evidence_package,
        vlm_review=vlm_review,
        vlm_review_errors=review_errors,
    )
    logger.info(
        "policy decided run_id=%s public_status=%s verdict=%s priority=%s "
        "analysis_status=%s coverage=%.4f",
        run_id,
        public_result.status.value,
        internal_result.verdict.value,
        internal_result.priority.value,
        internal_result.analysis_status.value,
        internal_result.evidence_coverage,
    )
    plain_report = ReportComposer().compose(
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        layer3=layer3,
        layer4=layer4,
        public_result=public_result,
        internal_result=internal_result,
        claim_id=request.claim_id,
    )
    report = AnalysisReport(
        run_id=run_id,
        created_at=datetime.now(UTC),
        claim_id=request.claim_id,
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        layer3=layer3,
        layer4=layer4,
        findings=_collect_findings((layer0, layer1, layer2, layer3, layer4)),
        plain_report_fa=plain_report,
        durations_ms=durations,
        evidence_package=evidence_package,
        vlm_review=vlm_review,
        public_result=public_result,
        internal_result=internal_result,
        source_document_id=info.sha256,
        vlm_review_model=vlm_review_model,
        vlm_review_mock=vlm_review_mock,
        prompt_versions={
            "vlm_a_extraction": layer3_vlm.SYSTEM_PROMPT_VERSION,
            "vlm_a_crop_reread": layer3_vlm.CROP_REREAD_PROMPT_VERSION,
            "vlm_b_review": VLM_B_SYSTEM_PROMPT_VERSION,
            "typography_locator": typography.LOCATOR_PROMPT_VERSION,
            "typography_comparator": typography.COMPARATOR_PROMPT_VERSION,
        },
        policy_version=POLICY_VERSION,
    )
    analysis_ok = (
        layer0.status is not LayerStatus.ERROR
        and layer3.status is LayerStatus.OK
        and layer3.extraction is not None
        and layer4.status is not LayerStatus.ERROR
    )
    if analysis_ok:
        try:
            _record_archive_entry(
                active_archive,
                doc_id=run_id,
                phash_hex=layer0.phash_hex,
                filename=filename,
                claim_id=request.claim_id,
            )
        except Exception:
            logger.exception("archive record failed run_id=%s", run_id)
    else:
        logger.info("analysis incomplete run_id=%s; archive not updated", run_id)
    _log_evidence(run_id, report)
    report_path = settings.artifacts_dir / run_id / "report.json"
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        stored_report = sanitize_artifact_payload(report.model_dump(mode="json"))
        report_path.write_text(
            json.dumps(stored_report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        logger.exception("report artifact write failed run_id=%s path=%s", run_id, report_path)
    else:
        logger.info("report artifact saved run_id=%s path=%s", run_id, report_path.as_posix())
    if settings.store_source_document:
        extension = _SOURCE_DOCUMENT_EXTENSIONS.get(info.format, "bin")
        source_path = settings.artifacts_dir / run_id / f"document.{extension}"
        try:
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_bytes(raw)
        except OSError:
            logger.exception("source document artifact write failed run_id=%s", run_id)
        else:
            logger.info(
                "source document artifact saved run_id=%s format=%s bytes=%d",
                run_id,
                info.format,
                len(raw),
            )
    raw_path = settings.artifacts_dir / run_id / "vlm_raw.json"
    if settings.store_raw_vlm:
        try:
            _write_vlm_raw_artifact(
                raw_path, run_id=run_id, report=report, trace=vlm_trace
            )
        except OSError:
            logger.exception(
                "vlm raw artifact write failed run_id=%s path=%s", run_id, raw_path
            )
        else:
            logger.info(
                "vlm raw artifact saved run_id=%s path=%s calls=%d",
                run_id,
                raw_path.as_posix(),
                len(vlm_trace),
            )
    else:
        logger.info(
            "vlm raw artifact skipped run_id=%s reason=store_raw_vlm_disabled",
            run_id,
        )
    try:
        removed = prune_old_artifacts(
            settings.artifacts_dir, settings.artifact_retention_days
        )
    except Exception:
        logger.exception("artifact retention cleanup failed run_id=%s", run_id)
    else:
        if removed:
            logger.info(
                "artifact retention removed run_id=%s count=%d entries=%s",
                run_id,
                len(removed),
                ",".join(removed),
            )
    logger.info(
        "analysis done run_id=%s public_status=%s verdict=%s priority=%s "
        "analysis_status=%s findings=%d",
        run_id,
        report.public_result.status.value,
        report.internal_result.verdict.value,
        report.internal_result.priority.value,
        report.internal_result.analysis_status.value,
        len(report.findings),
    )
    return report
