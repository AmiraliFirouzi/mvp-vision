"""Compare VLM providers/models on the same invoice images (ADR-042).

Example (run from the repository root with the project .env loaded):
    .\\.venv\\Scripts\\python.exe scripts\\compare_vlm_models.py \\
        --images samples/01_pharmacy_clean.jpg samples/03_hospital_paint_erased.jpg \\
        --models gemini-3.1-flash-lite gemini-3.5-flash \\
        --output compare_results

Each (model, image) run gets an isolated temporary archive so duplicate
penalties never leak between compared runs. Summary JSON and ``report.json``
are written under ``--output``; sanitized ``vlm_raw.json`` is only written when
``--store-raw-vlm`` / ``store_raw_vlm=True`` is explicitly enabled (masked PII,
no API keys). API keys are never written to the summary or artifacts.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from fraudguard.config import Settings
from fraudguard.logs import redact_secrets, register_secret
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import AnalysisRequest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "compare_results"


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-")
    return cleaned[:40] or "item"


def compare_models(
    image_paths: Sequence[Path | str],
    *,
    models: Sequence[str],
    base_url: str,
    api_key: str,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
    timeout_seconds: float = 60.0,
    max_retries: int = 1,
    typography_check: bool = True,
    store_raw_vlm: bool = False,
    today: date | None = None,
    runner: Callable[..., Any] = run_analysis,
) -> list[dict[str, object]]:
    """Run the pipeline for each (model, image) pair and return sanitized summaries."""
    register_secret(api_key)
    output = Path(output_dir)
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory() as archive_dir:
        for model_index, model in enumerate(models):
            for image_index, image_path_value in enumerate(image_paths):
                image_path = Path(image_path_value)
                run_id = (
                    f"cmp-{model_index}-{image_index}-{_slug(model)}-"
                    f"{_slug(image_path.stem)}"
                )
                settings = Settings(
                    _env_file=None,
                    vlm_mock_mode=False,
                    vlm_base_url=base_url,
                    vlm_api_key=api_key,
                    vlm_model=model,
                    vlm_timeout_seconds=timeout_seconds,
                    vlm_max_retries=max_retries,
                    vlm_typography_check=typography_check,
                    store_raw_vlm=store_raw_vlm,
                    artifacts_dir=output / "artifacts",
                    archive_path=Path(archive_dir) / f"{run_id}.json",
                )
                entry: dict[str, object] = {
                    "model": model,
                    "image": image_path.as_posix(),
                    "run_id": run_id,
                }
                try:
                    report = runner(
                        AnalysisRequest(file_path=image_path),
                        settings=settings,
                        run_id=run_id,
                        today=today,
                    )
                except Exception as exc:  # noqa: BLE001
                    entry.update(status="error", error=redact_secrets(str(exc)))
                else:
                    raw_path = output / "artifacts" / run_id / "vlm_raw.json"
                    entry.update(
                        status="ok",
                        public_status=report.public_result.status.value,
                        internal_verdict=report.internal_result.verdict.value,
                        internal_priority=report.internal_result.priority.value,
                        analysis_status=report.internal_result.analysis_status.value,
                        layer3_status=report.layer3.status.value,
                        layer3_latency_ms=report.layer3.latency_ms,
                        findings=[
                            {
                                "layer": finding.layer,
                                "code": finding.code,
                                "severity": finding.severity.value,
                            }
                            for finding in report.findings
                        ],
                        vlm_raw_path=(
                            raw_path.as_posix() if raw_path.is_file() else None
                        ),
                    )
                results.append(
                    {
                        key: (
                            redact_secrets(value) if isinstance(value, str) else value
                        )
                        for key, value in entry.items()
                    }
                )
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare VLM models on invoice images with isolated archives."
    )
    parser.add_argument("--images", nargs="+", required=True, help="Image paths")
    parser.add_argument(
        "--models",
        nargs="+",
        default=None,
        help="Model names (default: FRAUDGUARD_VLM_MODEL from .env)",
    )
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--no-typography", action="store_true")
    parser.add_argument(
        "--store-raw-vlm",
        action="store_true",
        help="Persist sanitized raw VLM responses (PII masked); off by default",
    )
    parser.add_argument("--today", default=None, help="Optional ISO date (YYYY-MM-DD)")
    args = parser.parse_args(argv)

    settings = Settings()
    models = list(args.models) if args.models else []
    if not models and settings.vlm_model.strip():
        models = [settings.vlm_model.strip()]
    if not models:
        parser.error("no models given and FRAUDGUARD_VLM_MODEL is empty")
    api_key = settings.vlm_api_key or ""
    if not settings.vlm_base_url.strip() or not api_key.strip():
        parser.error(
            "set FRAUDGUARD_VLM_BASE_URL and FRAUDGUARD_VLM_API_KEY in .env "
            "or the environment"
        )
    today = date.fromisoformat(args.today) if args.today else None
    output_dir = Path(args.output)
    results = compare_models(
        args.images,
        models=models,
        base_url=settings.vlm_base_url,
        api_key=api_key,
        output_dir=output_dir,
        timeout_seconds=settings.vlm_timeout_seconds,
        max_retries=settings.vlm_max_retries,
        typography_check=not args.no_typography,
        store_raw_vlm=args.store_raw_vlm,
        today=today,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = output_dir / "comparison.json"
    summary_path.write_text(
        json.dumps({"results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(summary_path.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
