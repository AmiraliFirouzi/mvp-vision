"""Pure offline/classical diagnostic evaluator (no VLM, no network; ADR-092/105).

Runs the real offline pipeline (layers 0-2 + line consistency + offline policy)
on local images with isolated temporary artifacts/archive, and returns a
JSON-safe diagnostic summary. It is a diagnostic baseline only: without labeled
ground truth it makes no accuracy claim and does not change thresholds or
detector behavior.
"""

from __future__ import annotations

import io
import tempfile
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter

from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_schemas import OfflineAnalysisReport, OfflineAnalysisRequest
from fraudguard.pixel.line_consistency import CODE as LINE_CONSISTENCY_CODE

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})
SCHEMA_VERSION = 2
CORE_VARIANTS: tuple[str, ...] = ("orig", "jpeg_q60", "downscale_half")
SUPPORTED_VARIANTS: tuple[str, ...] = (
    "orig",
    "jpeg_q60",
    "downscale_half",
    "messenger_like",
    "blur_gaussian",
    "rotate_small",
    "brightness_contrast",
)
ROBUSTNESS_VARIANTS: tuple[str, ...] = SUPPORTED_VARIANTS
DIAGNOSTIC_NOTE = (
    "Offline classical diagnostic only (no VLM/OCR, no ground truth): "
    "no accuracy claim; does not tune thresholds or detectors. Runs the real "
    "offline pipeline/policy on each variant with isolated temp artifacts."
)


def _open_rgb(raw: bytes) -> Image.Image:
    with Image.open(io.BytesIO(raw)) as image:
        return image.convert("RGB")


def apply_variant(raw: bytes, variant: str) -> bytes:
    """Apply a deterministic diagnostic transform (no thresholds/decisions)."""
    if variant not in SUPPORTED_VARIANTS:
        raise ValueError(f"unsupported variant: {variant}")
    if variant == "orig":
        return raw
    try:
        rgb = _open_rgb(raw)
        if variant == "jpeg_q60":
            buffer = io.BytesIO()
            rgb.save(buffer, format="JPEG", quality=60)
            return buffer.getvalue()
        if variant == "downscale_half":
            width = max(1, rgb.width // 2)
            height = max(1, rgb.height // 2)
            resized = rgb.resize((width, height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            resized.save(buffer, format="PNG")
            return buffer.getvalue()
        if variant == "messenger_like":
            width = max(1, int(round(rgb.width * 0.6)))
            height = max(1, int(round(rgb.height * 0.6)))
            resized = rgb.resize((width, height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            resized.save(buffer, format="JPEG", quality=70)
            return buffer.getvalue()
        if variant == "blur_gaussian":
            blurred = rgb.filter(ImageFilter.GaussianBlur(radius=1.2))
            buffer = io.BytesIO()
            blurred.save(buffer, format="PNG")
            return buffer.getvalue()
        if variant == "rotate_small":
            rotated = rgb.rotate(
                1.5,
                resample=Image.Resampling.BICUBIC,
                expand=False,
                fillcolor=(255, 255, 255),
            )
            buffer = io.BytesIO()
            rotated.save(buffer, format="PNG")
            return buffer.getvalue()
        if variant == "brightness_contrast":
            adjusted = ImageEnhance.Contrast(
                ImageEnhance.Brightness(rgb).enhance(1.1)
            ).enhance(1.15)
            buffer = io.BytesIO()
            adjusted.save(buffer, format="PNG")
            return buffer.getvalue()
    except Exception as exc:
        raise ValueError(f"cannot apply variant {variant}: {exc}") from exc
    raise ValueError(f"unsupported variant: {variant}")  # pragma: no cover


def collect_image_paths(inputs: Sequence[Path | str]) -> list[Path]:
    """Expand files/directories into a deterministic image-path list."""
    paths: list[Path] = []
    for raw_input in inputs:
        path = Path(raw_input)
        if path.is_dir():
            paths.extend(
                sorted(
                    candidate
                    for candidate in path.rglob("*")
                    if candidate.is_file()
                    and candidate.suffix.lower() in IMAGE_SUFFIXES
                )
            )
        else:
            paths.append(path)
    return paths


def _finding_summary(findings: Sequence[Any]) -> list[dict[str, object]]:
    return [
        {
            "code": finding.code,
            "severity": finding.severity.value,
            "layer": finding.layer,
        }
        for finding in findings
    ]


def _record_from_report(
    path: Path,
    *,
    variant: str,
    raw_size: int,
    report: OfflineAnalysisReport,
) -> dict[str, Any]:
    layer0 = report.layer0
    layer1 = report.layer1
    layer2 = report.layer2
    internal = report.internal_result
    line_candidates = report.line_consistency_candidates
    return {
        "file": path.name,
        "path": str(path),
        "variant": variant,
        "errors": list(report.errors),
        "durations_ms": dict(report.durations_ms),
        "size_bytes": raw_size,
        "format": report.image.format,
        "width": report.image.width,
        "height": report.image.height,
        "layer0": {
            "status": layer0.status.value,
            "blur_score": round(layer0.blur_score, 2),
            "is_blurry": layer0.is_blurry,
            "duplicate_candidates": len(layer0.duplicate_candidates),
            "findings": _finding_summary(layer0.findings),
        },
        "layer1": {
            "status": layer1.status.value,
            "metadata_state": layer1.metadata_state.value,
            "exif_count": len(layer1.exif),
            "editor_markers": list(layer1.editor_markers),
            "messenger_markers": list(layer1.messenger_markers),
            "xmp_history_count": len(layer1.xmp_history),
            "timestamp_anomaly_count": len(layer1.timestamp_anomalies),
            "findings": _finding_summary(layer1.findings),
        },
        "layer2": {
            "status": layer2.status.value,
            "pixel_risk": round(layer2.pixel_risk, 2),
            "image_format": layer2.image_format,
            "hotspots": [
                {
                    "bbox": list(hotspot.bbox),
                    "score": round(hotspot.score, 2),
                    "method": hotspot.method,
                }
                for hotspot in layer2.hotspots
            ],
            "detector_scores": {
                key: round(value, 2)
                for key, value in sorted(layer2.detector_scores.items())
            },
            "detectors": [
                {
                    "source": item.source,
                    "status": item.status.value,
                    "severity": item.severity.value,
                    "applicable": item.applicable,
                    "bbox": list(item.bbox) if item.bbox is not None else None,
                }
                for item in layer2.detector_evidence
            ],
            "findings": _finding_summary(layer2.findings),
        },
        "line_consistency": {
            "candidate_count": len(line_candidates),
            "evidence_count": len(line_candidates),
            "candidates": [
                {
                    "line_index": item.raw_metrics.get("line_index"),
                    "bbox": list(item.bbox) if item.bbox is not None else None,
                    "severity": item.severity.value,
                    "candidate_rule": item.raw_metrics.get("candidate_rule"),
                    "extreme_geometry_outlier": item.raw_metrics.get(
                        "extreme_geometry_outlier"
                    ),
                    "flagged_metrics": item.raw_metrics.get("flagged_metrics", []),
                }
                for item in line_candidates
            ],
        },
        "metadata_summary": report.metadata_summary.model_dump(mode="json"),
        "offline_policy": {
            "public_status": report.public_result.status.value,
            "verdict": internal.verdict.value,
            "priority": internal.priority.value,
            "analysis_status": internal.analysis_status.value,
            "classical_coverage": internal.classical_coverage,
            "strong_group_count": len(internal.strong_evidence_groups),
            "strong_evidence_ids": [
                evidence_id
                for group in internal.strong_evidence_groups
                for evidence_id in group
            ],
            "weak_evidence_ids": list(internal.weak_evidence_ids),
            "auxiliary_evidence_ids": list(internal.auxiliary_evidence_ids),
            "content_checked": report.content_checked,
        },
    }


def _evaluate_one(
    path: Path,
    *,
    index: int,
    settings: OfflineSettings,
    variant: str = "orig",
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "file": path.name,
        "path": str(path),
        "variant": variant,
        "errors": [],
        "durations_ms": {},
    }
    started = time.perf_counter()
    try:
        raw = path.read_bytes()
        raw = apply_variant(raw, variant)
    except Exception as exc:  # noqa: BLE001 - diagnostic should continue per file
        record["errors"].append(f"{type(exc).__name__}: {str(exc)[:160]}")
        record["durations_ms"]["total"] = round(
            (time.perf_counter() - started) * 1000.0, 1
        )
        return record
    run_id = f"eval-{variant}-{index:04d}"
    try:
        report = run_offline_analysis(
            OfflineAnalysisRequest(file_bytes=raw),
            settings=settings,
            run_id=run_id,
            source="offline_eval",
        )
    except Exception as exc:  # noqa: BLE001 - diagnostic should continue per file
        record["errors"].append(f"{type(exc).__name__}: {str(exc)[:160]}")
        record["durations_ms"]["total"] = round(
            (time.perf_counter() - started) * 1000.0, 1
        )
        return record
    record = _record_from_report(
        path, variant=variant, raw_size=len(raw), report=report
    )
    record["durations_ms"]["total"] = round(
        (time.perf_counter() - started) * 1000.0, 1
    )
    return record


def _aggregate(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    layer_statuses: dict[str, Counter[str]] = {
        "layer0": Counter(),
        "layer1": Counter(),
        "layer2": Counter(),
    }
    finding_counts: Counter[str] = Counter()
    detector_statuses: dict[str, Counter[str]] = {}
    public_statuses: Counter[str] = Counter()
    verdicts: Counter[str] = Counter()
    priorities: Counter[str] = Counter()
    analysis_statuses: Counter[str] = Counter()
    metadata_states: Counter[str] = Counter()
    file_formats: Counter[str] = Counter()
    line_candidates = 0
    files_read_ok = 0
    strong_group_total = 0
    files_with_strong_evidence = 0
    files_with_weak_evidence = 0
    files_with_auxiliary_evidence = 0
    files_with_trailing_bytes = 0
    for record in records:
        if "format" in record:
            files_read_ok += 1
            file_formats[str(record.get("format", "UNKNOWN"))] += 1
        if "layer0" in record:
            layer_statuses["layer0"][record["layer0"]["status"]] += 1
        if "layer1" in record:
            layer_statuses["layer1"][record["layer1"]["status"]] += 1
        if "layer2" in record:
            layer_statuses["layer2"][record["layer2"]["status"]] += 1
            for detector in record["layer2"]["detectors"]:
                detector_statuses.setdefault(detector["source"], Counter())[
                    detector["status"]
                ] += 1
        for key in ("layer0", "layer1", "layer2"):
            for finding in record.get(key, {}).get("findings", []):
                finding_counts[
                    f"{finding['layer']}:{finding['code']}:{finding['severity']}"
                ] += 1
        line_info = record.get("line_consistency") or {}
        line_candidates += int(line_info.get("candidate_count") or 0)
        for candidate in line_info.get("candidates", []):
            finding_counts[
                f"2:{LINE_CONSISTENCY_CODE}:{candidate['severity']}"
            ] += 1
        policy = record.get("offline_policy") or {}
        if policy:
            public_statuses[str(policy.get("public_status", ""))] += 1
            verdicts[str(policy.get("verdict", ""))] += 1
            priorities[str(policy.get("priority", ""))] += 1
            analysis_statuses[str(policy.get("analysis_status", ""))] += 1
            strong_groups = int(policy.get("strong_group_count", 0) or 0)
            strong_group_total += strong_groups
            if strong_groups > 0:
                files_with_strong_evidence += 1
            if policy.get("weak_evidence_ids"):
                files_with_weak_evidence += 1
            if policy.get("auxiliary_evidence_ids"):
                files_with_auxiliary_evidence += 1
        metadata = record.get("metadata_summary") or {}
        if metadata:
            metadata_states[str(metadata.get("metadata_state", ""))] += 1
            structure = metadata.get("file_structure") or {}
            if isinstance(structure, dict) and int(
                structure.get("trailing_bytes", 0) or 0
            ) > 0:
                files_with_trailing_bytes += 1
    return {
        "files_total": len(records),
        "files_read_ok": files_read_ok,
        "files_with_errors": sum(1 for record in records if record.get("errors")),
        "file_formats": dict(sorted(file_formats.items())),
        "layer_statuses": {
            key: dict(sorted(value.items())) for key, value in layer_statuses.items()
        },
        "findings_by_code_severity": dict(sorted(finding_counts.items())),
        "detector_statuses": {
            source: dict(sorted(counts.items()))
            for source, counts in sorted(detector_statuses.items())
        },
        "line_consistency_candidates": line_candidates,
        "public_statuses": dict(sorted(public_statuses.items())),
        "verdicts": dict(sorted(verdicts.items())),
        "priorities": dict(sorted(priorities.items())),
        "analysis_statuses": dict(sorted(analysis_statuses.items())),
        "metadata_states": dict(sorted(metadata_states.items())),
        "strong_evidence_groups_total": strong_group_total,
        "files_with_strong_evidence": files_with_strong_evidence,
        "files_with_weak_evidence": files_with_weak_evidence,
        "files_with_auxiliary_evidence": files_with_auxiliary_evidence,
        "files_with_trailing_bytes": files_with_trailing_bytes,
    }


def evaluate_inputs(
    inputs: Sequence[Path | str],
    *,
    variants: Sequence[str] = ("orig",),
) -> dict[str, Any]:
    """Evaluate local image files/directories offline and return JSON-safe report.

    ``variants`` may add deterministic robustness transforms (``jpeg_q60``,
    ``downscale_half``, ``messenger_like``, ``blur_gaussian``, ``rotate_small``,
    ``brightness_contrast``). Originals share one temp archive (duplicate
    baseline); each transformed record uses its own empty temp archive so it
    cannot match the original or another variant as a duplicate.
    """
    if not variants:
        raise ValueError("variants must not be empty")
    normalized_variants: list[str] = []
    for variant in variants:
        if variant not in SUPPORTED_VARIANTS:
            raise ValueError(f"unsupported variant: {variant}")
        if variant not in normalized_variants:
            normalized_variants.append(variant)
    paths = collect_image_paths(inputs)
    with tempfile.TemporaryDirectory(prefix="fraudguard-offline-eval-") as tmp:
        root = Path(tmp)
        records: list[dict[str, Any]] = []
        for variant in normalized_variants:
            for index, path in enumerate(paths, start=1):
                if variant == "orig":
                    archive_path = root / "archive.json"
                else:
                    archive_path = root / f"archive-{variant}-{index:04d}.json"
                settings = OfflineSettings(
                    artifacts_dir=root / "artifacts",
                    archive_path=archive_path,
                    log_dir=root / "logs",
                    store_source_document=False,
                )
                records.append(
                    _evaluate_one(
                        path,
                        index=index,
                        settings=settings,
                        variant=variant,
                    )
                )
    by_variant = {
        variant: _aggregate(
            [record for record in records if record.get("variant") == variant]
        )
        for variant in normalized_variants
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "offline_classical_diagnostic",
        "note": DIAGNOSTIC_NOTE,
        "variants": normalized_variants,
        "summary": _aggregate(records),
        "by_variant": by_variant,
        "files": records,
    }
