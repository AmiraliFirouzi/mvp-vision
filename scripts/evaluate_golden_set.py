"""Evaluate the reproducible multi-type Golden Set with mock sidecars or a real VLM.

Run offline (default, no network):
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_golden_set.py

Run against the real VLM configured in .env (diagnostic, needs network):
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_golden_set.py --real

The evaluator runs every case with an isolated archive and checks the expected
decision, document type, required findings and forbidden findings. It writes a
JSON summary with overall/per-document-type precision and recall for the
"flagged" (anything except approve) decision. In mock mode it uses the shared
client factory with ``vlm_mock_sidecar_dir=samples`` (no network) and temporary
artifacts; in real mode it uses ``Settings()`` (or ``--model`` override) and
keeps ``report.json``/``vlm_raw.json`` under ``--artifacts`` for inspection.
Exit code is 0 only when all cases pass.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fraudguard.config import Settings, missing_vlm_fields
from fraudguard.logs import redact_secrets, register_secret
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import AnalysisReport, AnalysisRequest
from fraudguard.vlm.factory import build_vlm_client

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
    repeat_index: int = 1,
    repeats: int = 1,
) -> dict[str, Any]:
    case_id = str(case["id"])
    image_path = samples_dir / str(case["file"])
    archive_name = (
        f"{case_id}.json" if repeats == 1 else f"{case_id}-r{repeat_index}.json"
    )
    archive_path = workdir / "archives" / archive_name
    run_id = (
        f"golden-{case_id}"
        if repeats == 1
        else f"golden-{case_id}-r{repeat_index}"
    )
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
            vlm_mock_sidecar_dir=samples_dir,
            artifacts_dir=artifacts_dir / case_id,
            archive_path=archive_path,
        )
        client = build_vlm_client(settings)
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
            run_id=run_id,
            today=today,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "id": case_id,
            "file": str(case["file"]),
            "repeat_index": repeat_index,
            "expected_document_type": case.get("document_type"),
            "document_type": None,
            "expected_decision": case["expected_decision"],
            "public_status": None,
            "internal_verdict": None,
            "internal_priority": None,
            "analysis_status": None,
            "policy_version": None,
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
    public_status = report.public_result.status.value
    internal_verdict = report.internal_result.verdict.value
    found = sorted({finding.code for finding in report.findings})
    expected_public = (
        "NO_SIGNIFICANT_SIGNAL"
        if case["expected_decision"] == "approve"
        else "UNDER_REVIEW"
    )
    expected_verdicts = (
        {"NO_SIGNIFICANT_SIGNAL"}
        if case["expected_decision"] == "approve"
        else {"SUSPICIOUS", "HIGH_SUSPICION"}
    )
    failures: list[str] = []
    if public_status != expected_public:
        failures.append(
            f"public_status: expected {expected_public}, got {public_status}"
        )
    if internal_verdict not in expected_verdicts:
        failures.append(
            "internal_verdict: expected "
            + "/".join(sorted(expected_verdicts))
            + f", got {internal_verdict}"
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
    actual_flagged = internal_verdict in {"SUSPICIOUS", "HIGH_SUSPICION"}
    return {
        "id": case_id,
        "file": str(case["file"]),
        "repeat_index": repeat_index,
        "expected_document_type": case.get("document_type"),
        "document_type": actual_document_type,
        "expected_decision": case["expected_decision"],
        "public_status": public_status,
        "internal_verdict": internal_verdict,
        "internal_priority": report.internal_result.priority.value,
        "analysis_status": report.internal_result.analysis_status.value,
        "policy_version": report.policy_version,
        "math_ok": report.layer4.math_ok,
        "found_findings": found,
        "required_findings": sorted(required),
        "forbidden_findings": sorted(forbidden),
        "expected_flagged": expected_flagged,
        "actual_flagged": actual_flagged,
        "artifacts_dir": case_artifacts,
        "passed": not failures,
        "failures": failures,
    }


def _aggregate_case(
    case: dict[str, Any], runs: list[dict[str, Any]]
) -> dict[str, Any]:
    if len(runs) == 1:
        aggregate = dict(runs[0])
        outcome_key = f"{runs[0]['public_status']}|{runs[0]['internal_verdict']}"
        aggregate.update(
            {
                "runs": 1,
                "runs_passed": 1 if runs[0]["passed"] else 0,
                "pass_rate": 1.0 if runs[0]["passed"] else 0.0,
                "outcome_stable": True,
                "findings_stable": True,
                "outcome_counts": {outcome_key: 1},
                "finding_frequency": {
                    code: 1 for code in runs[0]["found_findings"]
                },
                "run_records": runs,
            }
        )
        return aggregate
    outcomes = [
        (run["public_status"], run["internal_verdict"]) for run in runs
    ]
    findings = [tuple(run["found_findings"]) for run in runs]
    priorities = [run["internal_priority"] for run in runs]
    analysis_statuses = [run["analysis_status"] for run in runs]
    math_values = {run["math_ok"] for run in runs}
    doc_types = [run["document_type"] for run in runs]
    unique_outcomes = list(dict.fromkeys(outcomes))
    unique_priorities = list(dict.fromkeys(priorities))
    unique_analysis = list(dict.fromkeys(analysis_statuses))
    unique_doc_types = list(dict.fromkeys(doc_types))
    public_status = (
        unique_outcomes[0][0] if len(unique_outcomes) == 1 else "mixed"
    )
    internal_verdict = (
        unique_outcomes[0][1] if len(unique_outcomes) == 1 else "mixed"
    )
    actual_flagged = (
        internal_verdict in {"SUSPICIOUS", "HIGH_SUSPICION"}
        if len(unique_outcomes) == 1
        else True
    )
    runs_passed = sum(1 for run in runs if run["passed"])
    first = runs[0]
    return {
        "id": first["id"],
        "file": first["file"],
        "expected_document_type": first.get("expected_document_type"),
        "document_type": (
            unique_doc_types[0] if len(unique_doc_types) == 1 else "mixed"
        ),
        "expected_decision": first["expected_decision"],
        "public_status": public_status,
        "internal_verdict": internal_verdict,
        "internal_priority": (
            unique_priorities[0] if len(unique_priorities) == 1 else "mixed"
        ),
        "analysis_status": (
            unique_analysis[0] if len(unique_analysis) == 1 else "mixed"
        ),
        "policy_version": first["policy_version"],
        "math_ok": next(iter(math_values)) if len(math_values) == 1 else None,
        "found_findings": sorted(
            {code for run in runs for code in run["found_findings"]}
        ),
        "common_findings": sorted(
            set.intersection(*(set(run["found_findings"]) for run in runs))
        ),
        "required_findings": first["required_findings"],
        "forbidden_findings": first["forbidden_findings"],
        "expected_flagged": first["expected_flagged"],
        "actual_flagged": actual_flagged,
        "artifacts_dir": first["artifacts_dir"],
        "passed": runs_passed == len(runs),
        "failures": [
            failure for run in runs for failure in run["failures"]
        ],
        "outcome_counts": {
            f"{key[0]}|{key[1]}": value
            for key, value in Counter(outcomes).items()
        },
        "finding_frequency": dict(
            Counter(
                code for run in runs for code in run["found_findings"]
            )
        ),
        "runs": len(runs),
        "runs_passed": runs_passed,
        "pass_rate": round(runs_passed / len(runs), 4),
        "outcome_stable": len(set(outcomes)) == 1,
        "findings_stable": len(set(findings)) == 1,
        "run_records": runs,
    }


def _metrics(
    cases: Sequence[dict[str, Any]], runs: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    total = len(cases)
    passed = sum(1 for item in cases if item["passed"])
    tp = sum(1 for item in runs if item["expected_flagged"] and item["actual_flagged"])
    fp = sum(
        1 for item in runs if not item["expected_flagged"] and item["actual_flagged"]
    )
    fn = sum(
        1 for item in runs if item["expected_flagged"] and not item["actual_flagged"]
    )
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else None,
        "flagged_precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "flagged_recall": round(tp / (tp + fn), 4) if tp + fn else None,
    }


def _stability(cases: Sequence[dict[str, Any]], key: str) -> float | None:
    if not cases:
        return None
    stable = sum(1 for case in cases if case[key])
    return round(stable / len(cases), 4)


def evaluate_golden_set(
    samples_dir: Path | str = DEFAULT_SAMPLES_DIR,
    *,
    cases: Sequence[dict[str, Any]] | None = None,
    today: date = DEFAULT_TODAY,
    runner: Callable[..., AnalysisReport] = run_analysis,
    mode: str = "mock",
    settings: Settings | None = None,
    artifacts_dir: Path | str | None = None,
    repeats: int = 1,
) -> dict[str, Any]:
    """Run all Golden Set cases and return a JSON-serializable summary.

    ``mode="mock"`` runs offline with mock sidecars and temporary artifacts.
    ``mode="real"`` uses ``settings`` (default ``Settings()``) with the real VLM
    and persists artifacts under ``artifacts_dir`` when provided.
    ``repeats > 1`` runs every case multiple times with isolated archives and
    adds per-case decision/finding stability plus run-level pass metrics; a
    case counts as ``passed`` only when all of its runs pass.
    """
    if mode not in {"mock", "real"}:
        raise ValueError("mode must be 'mock' or 'real'")
    if repeats < 1:
        raise ValueError("repeats must be >= 1")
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
            runs = [
                _evaluate_case(
                    case,
                    samples_path,
                    mode=mode,
                    base_settings=base_settings,
                    artifacts_dir=artifacts_root,
                    runner=runner,
                    today=today,
                    workdir=workdir,
                    repeat_index=index,
                    repeats=repeats,
                )
                for index in range(1, repeats + 1)
            ]
            results.append(_aggregate_case(case, runs))
    all_runs = [run for case in results for run in case["run_records"]]
    by_type_cases: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_type_runs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in results:
        doc_type = str(
            item.get("expected_document_type")
            or item.get("document_type")
            or "unknown"
        )
        by_type_cases[doc_type].append(item)
        for run in item["run_records"]:
            by_type_runs[doc_type].append(run)
    overall = _metrics(results, all_runs)
    runs_passed = sum(1 for run in all_runs if run["passed"])
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "today": today.isoformat(),
        "mode": mode,
        "model": "mock-vlm" if mode == "mock" else base_settings.vlm_model,
        "repeats": repeats,
        **overall,
        "runs_total": len(all_runs),
        "runs_passed": runs_passed,
        "run_pass_rate": (
            round(runs_passed / len(all_runs), 4) if all_runs else None
        ),
        "outcome_stability": _stability(results, "outcome_stable"),
        "findings_stability": _stability(results, "findings_stable"),
        "by_document_type": {
            doc_type: _metrics(
                by_type_cases[doc_type], by_type_runs[doc_type]
            )
            for doc_type in sorted(by_type_cases)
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
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Run each case N times and report stability/pass-rate (default: 1)",
    )
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be >= 1")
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
            repeats=args.repeat,
        )
    else:
        summary = evaluate_golden_set(
            args.samples, today=today, repeats=args.repeat
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "mode": summary["mode"],
                "model": summary["model"],
                "repeats": summary["repeats"],
                "total": summary["total"],
                "passed": summary["passed"],
                "pass_rate": summary["pass_rate"],
                "runs_passed": summary["runs_passed"],
                "runs_total": summary["runs_total"],
                "run_pass_rate": summary["run_pass_rate"],
                "outcome_stability": summary["outcome_stability"],
                "findings_stability": summary["findings_stability"],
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
