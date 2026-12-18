"""Pure offline/classical diagnostic evaluator (no VLM, no network; A5 step 1).

Runs layers 0-2 plus the VLM-free line-consistency analyzer on local images with
isolated temporary artifacts/archive, and returns a JSON-safe summary. It is a
diagnostic baseline only: without labeled ground truth it makes no accuracy
claim and does not change any thresholds or detector behavior.
"""

from __future__ import annotations

import io
import tempfile
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image

from fraudguard.archive import PhashArchive
from fraudguard.config import Settings
from fraudguard.imaging import load_image
from fraudguard.layers import layer0_quality, layer1_metadata, layer2_pixel
from fraudguard.pixel.line_consistency import CODE as LINE_CONSISTENCY_CODE
from fraudguard.pixel.line_consistency import analyze_document_lines

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})
SCHEMA_VERSION = 1
SUPPORTED_VARIANTS: tuple[str, ...] = ("orig", "jpeg_q60", "downscale_half")
ROBUSTNESS_VARIANTS: tuple[str, ...] = SUPPORTED_VARIANTS
DIAGNOSTIC_NOTE = (
    "Offline classical diagnostic only (no VLM/OCR, no ground truth): "
    "no accuracy claim; does not tune thresholds or detectors."
)


def apply_variant(raw: bytes, variant: str) -> bytes:
    """Apply a deterministic diagnostic transform (no thresholds/decisions)."""
    if variant not in SUPPORTED_VARIANTS:
        raise ValueError(f"unsupported variant: {variant}")
    if variant == "orig":
        return raw
    try:
        with Image.open(io.BytesIO(raw)) as image:
            rgb = image.convert("RGB")
            if variant == "jpeg_q60":
                buffer = io.BytesIO()
                rgb.save(buffer, format="JPEG", quality=60)
                return buffer.getvalue()
            width = max(1, rgb.width // 2)
            height = max(1, rgb.height // 2)
            resized = rgb.resize((width, height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            resized.save(buffer, format="PNG")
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


def _evaluate_one(
    path: Path,
    *,
    index: int,
    settings: Settings,
    archive: PhashArchive,
    variant: str = "orig",
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "file": path.name,
        "path": str(path),
        "variant": variant,
        "errors": [],
        "durations_ms": {},
    }
    try:
        raw = path.read_bytes()
        raw = apply_variant(raw, variant)
        record["size_bytes"] = len(raw)
        image_info, rgb = load_image(raw, settings)
    except Exception as exc:  # noqa: BLE001 - diagnostic should continue per file
        record["errors"].append(f"{type(exc).__name__}: {str(exc)[:160]}")
        return record
    record["format"] = image_info.format
    record["width"] = image_info.width
    record["height"] = image_info.height

    started = time.perf_counter()
    try:
        layer0 = layer0_quality.analyze(
            rgb,
            archive,
            settings,
            doc_id=f"eval-{variant}-{index:04d}",
            filename=path.name,
            record=True,
        )
        record["layer0"] = {
            "status": layer0.status.value,
            "blur_score": round(layer0.blur_score, 2),
            "is_blurry": layer0.is_blurry,
            "duplicate_candidates": len(layer0.duplicate_candidates),
            "findings": _finding_summary(layer0.findings),
        }
    except Exception as exc:  # noqa: BLE001 - soft diagnostic failure
        record["errors"].append(f"layer0:{type(exc).__name__}: {str(exc)[:120]}")
    record["durations_ms"]["layer0"] = round((time.perf_counter() - started) * 1000.0, 1)

    started = time.perf_counter()
    try:
        layer1 = layer1_metadata.analyze(raw, filename=path.name)
        record["layer1"] = {
            "status": layer1.status.value,
            "metadata_state": layer1.metadata_state.value,
            "exif_count": len(layer1.exif),
            "editor_markers": list(layer1.editor_markers),
            "messenger_markers": list(layer1.messenger_markers),
            "xmp_history_count": len(layer1.xmp_history),
            "timestamp_anomaly_count": len(layer1.timestamp_anomalies),
            "findings": _finding_summary(layer1.findings),
        }
    except Exception as exc:  # noqa: BLE001 - soft diagnostic failure
        record["errors"].append(f"layer1:{type(exc).__name__}: {str(exc)[:120]}")
    record["durations_ms"]["layer1"] = round((time.perf_counter() - started) * 1000.0, 1)

    started = time.perf_counter()
    try:
        layer2 = layer2_pixel.analyze(
            rgb,
            settings,
            run_id=f"eval-{variant}-{index:04d}",
            image_format=image_info.format,
            source_bytes=raw,
        )
        record["layer2"] = {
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
        }
    except Exception as exc:  # noqa: BLE001 - soft diagnostic failure
        record["errors"].append(f"layer2:{type(exc).__name__}: {str(exc)[:120]}")
    record["durations_ms"]["layer2"] = round((time.perf_counter() - started) * 1000.0, 1)

    started = time.perf_counter()
    try:
        line_findings, line_evidence = analyze_document_lines(
            rgb,
            image_size=(image_info.width, image_info.height),
            extreme_geometry_outlier=True,
        )
        record["line_consistency"] = {
            "candidate_count": len(line_findings),
            "evidence_count": len(line_evidence),
            "candidates": [
                {
                    "line_index": finding.evidence.get("line_index"),
                    "bbox": finding.evidence.get("bbox"),
                    "severity": finding.severity.value,
                    "flagged_metrics": finding.evidence.get("flagged_metrics", []),
                }
                for finding in line_findings
            ],
        }
    except Exception as exc:  # noqa: BLE001 - soft diagnostic failure
        record["errors"].append(
            f"line_consistency:{type(exc).__name__}: {str(exc)[:120]}"
        )
    record["durations_ms"]["line_consistency"] = round(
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
    line_candidates = 0
    files_read_ok = 0
    for record in records:
        if "format" in record:
            files_read_ok += 1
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
        for finding in line_info.get("candidates", []):
            finding_counts[
                f"2:{LINE_CONSISTENCY_CODE}:{finding['severity']}"
            ] += 1
    return {
        "files_total": len(records),
        "files_read_ok": files_read_ok,
        "files_with_errors": sum(1 for record in records if record.get("errors")),
        "layer_statuses": {
            key: dict(sorted(value.items())) for key, value in layer_statuses.items()
        },
        "findings_by_code_severity": dict(sorted(finding_counts.items())),
        "detector_statuses": {
            source: dict(sorted(counts.items()))
            for source, counts in sorted(detector_statuses.items())
        },
        "line_consistency_candidates": line_candidates,
    }


def evaluate_inputs(
    inputs: Sequence[Path | str],
    *,
    variants: Sequence[str] = ("orig",),
) -> dict[str, Any]:
    """Evaluate local image files/directories offline and return JSON-safe report.

    ``variants`` may add deterministic robustness transforms (``jpeg_q60``,
    ``downscale_half``). Originals share one temp archive (duplicate baseline);
    each transformed record uses its own empty temp archive so it cannot match
    the original or another variant as a duplicate.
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
        settings = Settings(
            _env_file=None,
            artifacts_dir=root / "artifacts",
            archive_path=root / "archive.json",
        )
        records: list[dict[str, Any]] = []
        for variant in normalized_variants:
            if variant == "orig":
                archive = PhashArchive(settings.archive_path)
                for index, path in enumerate(paths, start=1):
                    records.append(
                        _evaluate_one(
                            path,
                            index=index,
                            settings=settings,
                            archive=archive,
                            variant=variant,
                        )
                    )
            else:
                for index, path in enumerate(paths, start=1):
                    archive_path = root / f"archive-{variant}-{index:04d}.json"
                    archive = PhashArchive(archive_path)
                    records.append(
                        _evaluate_one(
                            path,
                            index=index,
                            settings=settings,
                            archive=archive,
                            variant=variant,
                        )
                    )
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": "offline_classical_diagnostic",
        "note": DIAGNOSTIC_NOTE,
        "variants": normalized_variants,
        "summary": _aggregate(records),
        "files": records,
    }
