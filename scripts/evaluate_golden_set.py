"""Evaluate the reproducible multi-type Golden Set offline with mock sidecars (ADR-044).

Run from the repository root:
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_golden_set.py

The evaluator runs every case with an isolated archive/artifacts directory and
the deterministic ``MockVLMClient(sidecar_dir=samples)`` (no network). It checks
the expected decision, document type, required findings and forbidden findings,
and writes a JSON summary with overall/per-document-type precision and recall
for the "flagged" (anything except approve) decision. Exit code is 0 only when
all cases pass.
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

from fraudguard.config import Settings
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
    runner: Callable[..., AnalysisReport],
    today: date,
    workdir: Path,
) -> dict[str, Any]:
    case_id = str(case["id"])
    image_path = samples_dir / str(case["file"])
    settings = Settings(
        _env_file=None,
        vlm_mock_mode=True,
        artifacts_dir=workdir / "artifacts" / case_id,
        archive_path=workdir / "archives" / f"{case_id}.json",
    )
    report = runner(
        AnalysisRequest(file_path=image_path, claim_id=f"GOLD-{case_id}"),
        settings=settings,
        client=MockVLMClient(sidecar_dir=samples_dir),
        run_id=f"golden-{case_id}",
        today=today,
    )
    extraction = report.layer3.extraction
    actual_document_type = (
        extraction.document_type.value if extraction is not None else None
    )
    actual_decision = report.decision.value
    found = sorted({finding.code for finding in report.findings})
    required = set(case.get("required_findings", []))
    forbidden = set(case.get("forbidden_findings", []))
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
        "expected_flagged": case["expected_decision"] != "approve",
        "actual_flagged": actual_decision != "approve",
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
) -> dict[str, Any]:
    """Run all Golden Set cases offline and return a JSON-serializable summary."""
    samples_path = Path(samples_dir)
    selected = tuple(cases) if cases is not None else GOLDEN_CASES
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        for case in selected:
            results.append(
                _evaluate_case(
                    case,
                    samples_path,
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
        "mode": "mock",
        **overall,
        "by_document_type": {
            doc_type: _metrics(items) for doc_type, items in sorted(by_type.items())
        },
        "cases": results,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate the offline Golden Set (mock sidecars, no network)."
    )
    parser.add_argument("--samples", default=str(DEFAULT_SAMPLES_DIR))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_PATH))
    parser.add_argument("--today", default=None, help="Optional ISO date (YYYY-MM-DD)")
    args = parser.parse_args(argv)
    today = date.fromisoformat(args.today) if args.today else DEFAULT_TODAY
    summary = evaluate_golden_set(args.samples, today=today)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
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
