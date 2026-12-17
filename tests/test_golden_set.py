"""Offline tests for scripts/evaluate_golden_set.py (no network)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def _load_script() -> ModuleType:
    script_path = ROOT / "scripts" / "evaluate_golden_set.py"
    spec = importlib.util.spec_from_file_location("evaluate_golden_set", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_golden_set_cli_runs_all_cases_offline_and_writes_summary(
    tmp_path: Path,
) -> None:
    script = _load_script()
    output = tmp_path / "golden_set_results.json"

    exit_code = script.main(["--output", str(output)])

    assert exit_code == 0
    summary = json.loads(output.read_text(encoding="utf-8"))
    assert summary["mode"] == "mock"
    assert summary["total"] == 8
    assert summary["passed"] == 8
    assert summary["pass_rate"] == 1.0
    assert summary["flagged_precision"] == 1.0
    assert summary["flagged_recall"] == 1.0
    assert set(summary["by_document_type"]) == {
        "medical_prescription",
        "auto_repair",
        "hospital_bill",
        "police_report",
        "general_invoice",
        "medical_certificate",
    }
    assert all(
        stats["passed"] == stats["total"] and stats["pass_rate"] == 1.0
        for stats in summary["by_document_type"].values()
    )
    general = summary["by_document_type"]["general_invoice"]
    assert general["total"] == 2
    assert general["flagged_precision"] == 1.0
    assert general["flagged_recall"] == 1.0
    prescription = summary["by_document_type"]["medical_prescription"]
    assert prescription["total"] == 2
    assert prescription["flagged_precision"] == 1.0
    assert prescription["flagged_recall"] == 1.0
    certificate = summary["by_document_type"]["medical_certificate"]
    assert certificate["total"] == 1
    assert certificate["flagged_precision"] == 1.0
    assert certificate["flagged_recall"] == 1.0
    cases = {case["id"]: case for case in summary["cases"]}
    assert cases["pharmacy_clean_fa"]["actual_decision"] == "approve"
    assert cases["auto_repair_edited_exif_fa"]["actual_decision"] == "reject"
    assert cases["police_report_fa"]["actual_decision"] == "manual_review"
    role_swap = cases["english_invoice_roles_swapped"]
    assert role_swap["actual_decision"] == "manual_review"
    assert role_swap["math_ok"] is True
    assert "L4_PAYMENT_ROLE_SWAP_SUSPECTED" in role_swap["found_findings"]
    assert "L4_TOTAL_MISMATCH" not in role_swap["found_findings"]
    whatsapp = cases["whatsapp_pharmacy_digit_tamper"]
    assert whatsapp["actual_decision"] == "reject"
    assert {
        "L1_METADATA_STRIPPED_MESSENGER",
        "L3_DIGIT_TAMPERING",
        "L4_TOTAL_MISMATCH",
    } <= set(whatsapp["found_findings"])
    certificate_case = cases["medical_certificate_name_font_mismatch"]
    assert certificate_case["actual_decision"] == "reject"
    assert {
        "L3_NAME_FONT_MISMATCH",
        "L4_NON_FINANCIAL_DOCUMENT",
    } <= set(certificate_case["found_findings"])


def test_golden_set_reports_failures_and_metrics_for_wrong_expectation() -> None:
    script = _load_script()
    broken_case = {
        "id": "wrong_expectation",
        "file": "01_pharmacy_clean.jpg",
        "document_type": "medical_prescription",
        "expected_decision": "reject",
        "required_findings": ["L4_TOTAL_MISMATCH"],
        "forbidden_findings": [],
    }

    summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR, cases=[broken_case]
    )

    assert summary["total"] == 1
    assert summary["passed"] == 0
    assert summary["pass_rate"] == 0.0
    assert summary["flagged_precision"] is None
    assert summary["flagged_recall"] == 0.0
    case = summary["cases"][0]
    assert case["passed"] is False
    assert any(failure.startswith("decision:") for failure in case["failures"])
    assert any(
        failure.startswith("missing_findings:") for failure in case["failures"]
    )
