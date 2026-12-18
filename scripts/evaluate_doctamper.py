r"""Evaluate the optional DocTamper/DTD plugin on local images (stage 6 / ADR-077).

This script is a diagnostic tool: it runs the isolated worker on each sample,
saves candidate masks under the artifacts directory, and emits a JSON summary
(applicability reasons, component stats, timings, worker errors). It never
changes policy decisions and makes no accuracy claim without ground-truth masks.

Example::

    .\.venv\Scripts\python.exe scripts\evaluate_doctamper.py ^
        --model-dir C:\path\to\dtd_runtime ^
        --worker-python C:\path\to\isolated_env\Scripts\python.exe ^
        tdata\sample.jpg samples\01_pharmacy_clean.jpg
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from fraudguard.config import Settings
from fraudguard.pixel.doctamper_detector import DocTamperDetector, detect_image_format


def _slug(path: Path) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", path.stem).strip("-") or "image"
    return f"eval-{stem[:48]}"


def evaluate_images(
    images: list[Path],
    *,
    model_dir: Path,
    worker_python: Path,
    worker_script: Path | None,
    timeout_seconds: float,
    min_component_area: int,
    artifacts_dir: Path,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for image_path in images:
        raw_bytes = image_path.read_bytes()
        with Image.open(image_path) as raw_image:
            oriented = ImageOps.exif_transpose(raw_image).convert("RGB")
            rgb = np.asarray(oriented, dtype=np.uint8)
        image_format = detect_image_format(raw_bytes)
        detector = DocTamperDetector(
            enabled=True,
            model_dir=model_dir,
            worker_python=worker_python,
            worker_script=worker_script,
            source_bytes=raw_bytes,
            artifacts_dir=artifacts_dir,
            run_id=_slug(image_path),
            image_format=image_format,
            timeout_seconds=timeout_seconds,
            min_component_area=min_component_area,
        )
        result = detector.analyze(rgb)
        metrics = result.raw_metrics
        summary = {
            "image": str(image_path),
            "format": image_format,
            "width": int(rgb.shape[1]),
            "height": int(rgb.shape[0]),
            "applicable": result.applicable,
            "applicability_reason_fa": result.applicability_reason_fa,
            "score": result.score,
            "mask_path": metrics.get("mask_path"),
            "integrity_score": metrics.get("integrity_score"),
            "tampered_area_ratio": metrics.get("tampered_area_ratio"),
            "component_count": metrics.get("component_count"),
            "largest_component_bbox": metrics.get("largest_component_bbox"),
            "mean_tampered_probability": metrics.get("mean_tampered_probability"),
            "worker_duration_ms": metrics.get("worker_duration_ms"),
            "duration_ms": metrics.get("duration_ms"),
            "dct_source": metrics.get("dct_source"),
            "qt_quality": metrics.get("qt_quality"),
            "device": metrics.get("device"),
            "patch_count": metrics.get("patch_count"),
            "worker_error": metrics.get("worker_error"),
            "domain_shift_risk": metrics.get("domain_shift_risk"),
        }
        results.append(summary)
        print(
            f"{image_path}: applicable={result.applicable} "
            f"components={metrics.get('component_count')} "
            f"area_ratio={metrics.get('tampered_area_ratio')} "
            f"bbox={metrics.get('largest_component_bbox')} "
            f"duration_ms={metrics.get('duration_ms')} "
            f"reason={result.applicability_reason_fa or '-'}",
            flush=True,
        )
    return results


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Evaluate optional DocTamper/DTD plugin")
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--model-dir", type=Path, default=None)
    parser.add_argument("--worker-python", type=Path, default=None)
    parser.add_argument("--worker-script", type=Path, default=None)
    parser.add_argument("--timeout-seconds", type=float, default=None)
    parser.add_argument("--min-component-area", type=int, default=None)
    parser.add_argument("--artifacts-dir", type=Path, default=Path("artifacts/doctamper_eval"))
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    settings = Settings()
    model_dir = args.model_dir or settings.doctamper_model_dir
    worker_python = args.worker_python or settings.doctamper_worker_python
    if model_dir is None or worker_python is None:
        print(
            "model-dir and worker-python are required (args or env "
            "FRAUDGUARD_DOCTAMPER_MODEL_DIR / FRAUDGUARD_DOCTAMPER_WORKER_PYTHON)",
            file=sys.stderr,
        )
        return 2
    timeout = args.timeout_seconds or settings.doctamper_timeout_seconds
    min_area = (
        args.min_component_area
        if args.min_component_area is not None
        else settings.doctamper_min_component_area
    )
    results = evaluate_images(
        [path.resolve() for path in args.images],
        model_dir=model_dir,
        worker_python=worker_python,
        worker_script=args.worker_script or settings.doctamper_worker_script,
        timeout_seconds=timeout,
        min_component_area=min_area,
        artifacts_dir=args.artifacts_dir,
    )
    payload = {
        "model": "DTD-DocTamper",
        "note": "diagnostic only; no ground-truth accuracy claim",
        "images": results,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(f"saved summary: {args.output}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
