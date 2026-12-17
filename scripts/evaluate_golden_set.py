"""Evaluate the reproducible multi-type Golden Set with mock sidecars or a real VLM.

Run offline (default, no network):
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_golden_set.py

Run against the real VLM configured in .env (diagnostic, needs network):
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_golden_set.py --real

The evaluator runs every case with an isolated archive and checks the expected
decision, document type, required findings and forbidden findings. It writes a
JSON summary with overall/per-document-type precision and recall for the
"flagged" (anything except approve) decision. In mock mode it uses the
deterministic ``MockVLMClient(sidecar_dir=samples)`` (no network) and temporary
artifacts; in real mode it uses ``Settings()`` (or ``--model`` override) and
keeps ``report.json``/``vlm_raw.json`` under ``--artifacts`` for inspection.
Exit code is 0 only when all cases pass.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fraudguard.config import Settings, missing_vlm_fields
from fraudguard.logs import redact_secrets, register_secret
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import AnalysisReport, AnalysisRequest
from fraudguard.vlm.mock import MockVLMClient

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLES_DIR = ROOT / "samples"
DEFAULT_OUTPUT_PATH = ROOT / "artifacts" / "golden_set_results.json"
DEFAULT_TODAY = date(2026, 12, 17)

GOLDEN_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "pharmacy_clean_fa",
        "file": "01_pharmacy_clean.jpg",
        "document_type": "medical_prescription",
        "expected_decision": "approve",
        "required_findings": [],
        "forbidden_findings": [
            "L0_DUPLICATE_CANDIDATE",
            "L3_AMOUNT_DISAGREEMENT",
            "L4_TOTAL_MISMATCH",
            "L4_PAYMENT_ROLE_SWAP_SUSPECTED",
        ],
    },
    {
        "id": "auto_repair_edited_exif_fa",
        "file": "02_auto_repair_edited_exif.jpg",
        "document_type": "auto_repair",
        "expected_decision": "reject",
        "required_findings": ["L1_EDITOR_MARKERS", "L4_LINE_TOTAL_MISMATCH"],
        "forbidden_findings": [],
    },
    {
        "id": "hospital_paint_erased_fa",
        "file": "03_hospital_paint_erased.jpg",
        "document_type": "hospital_bill",
        "expected_decision": "reject",
        "required_findings": [
            "L2_SUSPICIOUS_REGION",
            "L3_WHITE_OUT_ERASE",
            "L4_TOTAL_MISMATCH",
        ],
        "forbidden_findings": [],
    },
    {
        "id": "police_report_fa",
        "file": "04_police_report.jpg",
        "document_type": "police_report",
        "expected_decision": "manual_review",
        "required_findings": ["L4_NON_FINANCIAL_DOCUMENT"],
        "forbidden_findings": [],
    },
    {
        "id": "english_general_invoice_clean",
        "file": "05_english_general_invoice_clean.jpg",
        "document_type": "general_invoice",
        "expected_decision": "approve",
        "required_findings": [],
        "forbidden_findings": [
            "L0_DUPLICATE_CANDIDATE",
            "L3_AMOUNT_DISAGREEMENT",
            "L4_TOTAL_MISMATCH",
            "L4_PAYMENT_ROLE_SWAP_SUSPECTED",
            "L4_NUMERAL_SCRIPT_MISMATCH",
        ],
    },
    {
        "id": "english_invoice_roles_swapped",
        "file": "06_english_invoice_roles_swapped.jpg",
        "document_type": "general_invoice",
        "expected_decision": "manual_review",
        "required_findings": [
            "L3_AMOUNT_DISAGREEMENT",
            "L4_PAYMENT_ROLE_SWAP_SUSPECTED",
        ],
        "forbidden_findings": ["L4_TOTAL_MISMATCH"],
    },
    {
        "id": "whatsapp_pharmacy_digit_tamper",
        "file": "07_whatsapp_pharmacy_digit_tamper.jpg",
        "document_type": "medical_prescription",
        "expected_decision": "reject",
        "required_findings": [
            "L1_METADATA_STRIPPED_MESSENGER",
            "L3_DIGIT_TAMPERING",
            "L4_TOTAL_MISMATCH",
        ],
        "real_required_findings": [
            "L1_METADATA_STRIPPED_MESSENGER",
            "L4_TOTAL_MISMATCH",
        ],
        "forbidden_findings": ["L0_DUPLICATE_CANDIDATE"],
    },
    {
        "id": "medical_certificate_name_font_mismatch",
        "file": "08_medical_certificate_font_mismatch.jpg",
        "document_type": "medical_certificate",
        "expected_decision": "reject",
        "required_findings": [
            "L3_NAME_FONT_MISMATCH",
            "L4_NON_FINANCIAL_DOCUMENT",
        ],
        "forbidden_findings": [
            "L0_DUPLICATE_CANDIDATE",
            "L4_TOTAL_MISMATCH",
        ],
    },
)


def _evaluate_case(
    case: dict[str, Any],
    samples_dir: Path,
    *,
    mode: str,
    base_settings: Settings | None,
    artifacts_dir: Path,
    runner: Callable[..., AnalysisReport],
    today: date,
    workdir: Path,
) -> dict[str, Any]:
    case_id = str(case["id"])
    image_path = samples_dir / str(case["file"])
    archive_path = workdir / "archives" / f"{case_id}.json"
    if mode == "real":
        assert base_settings is not None
        settings = base_settings.model_copy(
            update={
                "vlm_mock_mode": False,
                "artifacts_dir": artifacts_dir / case_id,
                "archive_path": archive_path,
            }
        )
        client = None
    else:
        settings = Settings(
            _env_file=None,
            vlm_mock_mode=True,
            artifacts_dir=artifacts_dir / case_id,
            archive_path=archive_path,
        )
        client = MockVLMClient(sidecar_dir=samples_dir)
    if mode == "real" and "real_required_findings" in case:
        required = set(case["real_required_findings"])
    else:
        required = set(case.get("required_findings", []))
    if mode == "real" and "real_forbidden_findings" in case:
        forbidden = set(case["real_forbidden_findings"])
    else:
        forbidden = set(case.get("forbidden_findings", []))
    expected_flagged = case["expected_decision"] != "approve"
    case_artifacts = (artifacts_dir / case_id).as_posix()
    try:
        report = runner(
            AnalysisRequest(file_path=image_path, claim_id=f"GOLD-{case_id}"),
            settings=settings,
            client=client,
            run_id=f"golden-{case_id}",
            today=today,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "id": case_id,
            "file": str(case["file"]),
            "document_type": None,
            "expected_decision": case["expected_decision"],
            "actual_decision": None,
            "risk_level": None,
            "risk_score": None,
            "math_ok": None,
            "found_findings": [],
            "required_findings": sorted(required),
            "forbidden_findings": sorted(forbidden),
            "expected_flagged": expected_flagged,
            "actual_flagged": False,
            "artifacts_dir": case_artifacts,
            "passed": False,
            "failures": [f"runner_error: {redact_secrets(str(exc))}"],
        }
    extraction = report.layer3.extraction
    actual_document_type = (
        extraction.document_type.value if extraction is not None else None
    )
    actual_decision = report.decision.value
    found = sorted({finding.code for finding in report.findings})
    failures: list[str] = []
    if actual_decision != case["expected_decision"]:
        failures.append(
            f"decision: expected {case['expected_decision']}, got {actual_decision}"
        )
    if (
        case.get("document_type") is not None
        and actual_document_type != case["document_type"]
    ):
        failures.append(
            f"document_type: expected {case['document_type']}, got {actual_document_type}"
        )
    missing = sorted(required - set(found))
    if missing:
        failures.append("missing_findings: " + ",".join(missing))
    unexpected = sorted(forbidden & set(found))
    if unexpected:
        failures.append("forbidden_findings: " + ",".join(unexpected))
    return {
        "id": case_id,
        "file": str(case["file"]),
        "document_type": actual_document_type,
        "expected_decision": case["expected_decision"],
        "actual_decision": actual_decision,
        "risk_level": report.risk_level.value,
        "risk_score": report.risk_score,
        "math_ok": report.layer4.math_ok,
        "found_findings": found,
        "required_findings": sorted(required),
        "forbidden_findings": sorted(forbidden),
        "expected_flagged": expected_flagged,
        "actual_flagged": actual_decision != "approve",
        "artifacts_dir": case_artifacts,
        "passed": not failures,
        "failures": failures,
    }


def _metrics(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    tp = sum(
        1 for item in results if item["expected_flagged"] and item["actual_flagged"]
    )
    fp = sum(
        1 for item in results if not item["expected_flagged"] and item["actual_flagged"]
    )
    fn = sum(
        1 for item in results if item["expected_flagged"] and not item["actual_flagged"]
    )
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else None,
        "flagged_precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "flagged_recall": round(tp / (tp + fn), 4) if tp + fn else None,
    }


def evaluate_golden_set(
    samples_dir: Path | str = DEFAULT_SAMPLES_DIR,
    *,
    cases: Sequence[dict[str, Any]] | None = None,
    today: date = DEFAULT_TODAY,
    runner: Callable[..., AnalysisReport] = run_analysis,
    mode: str = "mock",
    settings: Settings | None = None,
    artifacts_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run all Golden Set cases and return a JSON-serializable summary.

    ``mode="mock"`` runs offline with mock sidecars and temporary artifacts.
    ``mode="real"`` uses ``settings`` (default ``Settings()``) with the real VLM
    and persists artifacts under ``artifacts_dir`` when provided.
    """
    if mode not in {"mock", "real"}:
        raise ValueError("mode must be 'mock' or 'real'")
    samples_path = Path(samples_dir)
    selected = tuple(cases) if cases is not None else GOLDEN_CASES
    base_settings: Settings | None = None
    if mode == "real":
        base_settings = settings if settings is not None else Settings()
        register_secret(base_settings.vlm_api_key or "")
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        if mode == "real" and artifacts_dir is not None:
            artifacts_root = Path(artifacts_dir)
            artifacts_root.mkdir(parents=True, exist_ok=True)
        else:
            artifacts_root = workdir / "artifacts"
        for case in selected:
            results.append(
                _evaluate_case(
                    case,
                    samples_path,
                    mode=mode,
                    base_settings=base_settings,
                    artifacts_dir=artifacts_root,
                    runner=runner,
                    today=today,
                    workdir=workdir,
                )
            )
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in results:
        by_type[str(item["document_type"] or "unknown")].append(item)
    overall = _metrics(results)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "today": today.isoformat(),
        "mode": mode,
        "model": "mock-vlm" if mode == "mock" else base_settings.vlm_model,
        **overall,
        "by_document_type": {
            doc_type: _metrics(items) for doc_type, items in sorted(by_type.items())
        },
        "cases": results,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate the Golden Set offline with mock sidecars, or with --real "
            "against the VLM configured in .env."
        )
    )
    parser.add_argument("--samples", default=str(DEFAULT_SAMPLES_DIR))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_PATH))
    parser.add_argument("--today", default=None, help="Optional ISO date (YYYY-MM-DD)")
    parser.add_argument(
        "--real",
        action="store_true",
        help="Use the configured real VLM from .env instead of mock sidecars",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override FRAUDGUARD_VLM_MODEL when --real is set",
    )
    parser.add_argument(
        "--artifacts",
        default=None,
        help="Persistent artifacts dir for --real (default: <output dir>/golden_set_artifacts)",
    )
    args = parser.parse_args(argv)
    today = date.fromisoformat(args.today) if args.today else DEFAULT_TODAY
    output_path = Path(args.output)
    if args.real:
        base_settings = Settings()
        if args.model and args.model.strip():
            base_settings = base_settings.model_copy(
                update={"vlm_model": args.model.strip()}
            )
        missing = missing_vlm_fields(
            base_url=base_settings.vlm_base_url,
            api_key=base_settings.vlm_api_key,
            model=base_settings.vlm_model,
        )
        if missing:
            parser.error("--real requires configured VLM settings: " + ", ".join(missing))
        register_secret(base_settings.vlm_api_key or "")
        artifacts_root = (
            Path(args.artifacts)
            if args.artifacts
            else output_path.parent / "golden_set_artifacts"
        )
        summary = evaluate_golden_set(
            args.samples,
            today=today,
            mode="real",
            settings=base_settings,
            artifacts_dir=artifacts_root,
        )
    else:
        summary = evaluate_golden_set(args.samples, today=today)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "mode": summary["mode"],
                "model": summary["model"],
                "total": summary["total"],
                "passed": summary["passed"],
                "pass_rate": summary["pass_rate"],
                "flagged_precision": summary["flagged_precision"],
                "flagged_recall": summary["flagged_recall"],
            },
            ensure_ascii=False,
        )
    )
    print(output_path.as_posix())
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
