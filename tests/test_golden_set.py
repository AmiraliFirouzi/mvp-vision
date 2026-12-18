"""Offline tests for scripts/evaluate_golden_set.py (no network)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from fraudguard.config import Settings
from fraudguard.schemas import DocumentType


def _policy_fake_report(
    *,
    public_status: str = "NO_SIGNIFICANT_SIGNAL",
    verdict: str = "NO_SIGNIFICANT_SIGNAL",
    priority: str = "LOW",
    analysis_status: str = "COMPLETE",
    math_ok: bool = True,
    document_type: DocumentType = DocumentType.MEDICAL_PRESCRIPTION,
    findings: list[object] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        public_result=SimpleNamespace(status=SimpleNamespace(value=public_status)),
        internal_result=SimpleNamespace(
            verdict=SimpleNamespace(value=verdict),
            priority=SimpleNamespace(value=priority),
            analysis_status=SimpleNamespace(value=analysis_status),
        ),
        policy_version="policy-v2",
        layer4=SimpleNamespace(math_ok=math_ok),
        layer3=SimpleNamespace(extraction=SimpleNamespace(document_type=document_type)),
        findings=list(findings or []),
    )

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
    cases = {case["id"]: case for case in summary["cases"]}
    assert cases["pharmacy_clean_fa"]["public_status"] == "NO_SIGNIFICANT_SIGNAL"
    assert cases["pharmacy_clean_fa"]["internal_verdict"] == "NO_SIGNIFICANT_SIGNAL"
    assert cases["pharmacy_clean_fa"]["passed"] is True
    assert cases["auto_repair_edited_exif_fa"]["public_status"] == "UNDER_REVIEW"
    assert cases["auto_repair_edited_exif_fa"]["internal_verdict"] == "HIGH_SUSPICION"
    assert cases["auto_repair_edited_exif_fa"]["passed"] is True
    assert cases["hospital_paint_erased_fa"]["passed"] is True
    assert cases["hospital_paint_erased_fa"]["internal_verdict"] == "HIGH_SUSPICION"
    assert cases["police_report_fa"]["internal_verdict"] == "SUSPICIOUS"
    assert cases["police_report_fa"]["public_status"] == "UNDER_REVIEW"
    assert cases["police_report_fa"]["passed"] is True
    role_swap = cases["english_invoice_roles_swapped"]
    assert role_swap["public_status"] == "UNDER_REVIEW"
    assert role_swap["internal_verdict"] == "SUSPICIOUS"
    assert role_swap["math_ok"] is True
    assert "L4_PAYMENT_ROLE_SWAP_SUSPECTED" in role_swap["found_findings"]
    assert "L4_TOTAL_MISMATCH" not in role_swap["found_findings"]
    whatsapp = cases["whatsapp_pharmacy_digit_tamper"]
    assert whatsapp["internal_verdict"] == "SUSPICIOUS"
    assert whatsapp["passed"] is True
    assert {
        "L1_METADATA_STRIPPED_MESSENGER",
        "L4_TOTAL_MISMATCH",
    } <= set(whatsapp["found_findings"])
    assert "L3_DIGIT_TAMPERING" not in whatsapp["found_findings"]
    certificate_case = cases["medical_certificate_name_font_mismatch"]
    assert certificate_case["internal_verdict"] == "SUSPICIOUS"
    assert certificate_case["public_status"] == "UNDER_REVIEW"
    assert certificate_case["passed"] is True
    assert "L4_NON_FINANCIAL_DOCUMENT" in certificate_case["found_findings"]
    assert "L3_NAME_FONT_MISMATCH" not in certificate_case["found_findings"]
    assert all(
        not any(key in case for key in ("decision", "risk_score", "risk_level"))
        for case in summary["cases"]
    )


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
    assert any(failure.startswith("public_status:") for failure in case["failures"])
    assert any(
        failure.startswith("missing_findings:") for failure in case["failures"]
    )


def test_golden_set_mock_mode_uses_shared_client_factory() -> None:
    script = _load_script()
    captured: list[tuple[Settings, object]] = []

    def fake_runner(
        request: object,
        *,
        settings: Settings,
        client: object,
        run_id: str,
        today: object,
    ) -> SimpleNamespace:
        captured.append((settings, client))
        return _policy_fake_report()

    summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR,
        cases=[script.GOLDEN_CASES[0]],
        mode="mock",
        runner=fake_runner,
    )

    assert summary["passed"] == 1
    settings, client = captured[0]
    assert settings.vlm_mock_mode is True
    assert settings.vlm_mock_sidecar_dir == Path(script.DEFAULT_SAMPLES_DIR)
    # No manual client injection: run_analysis builds role A/B mock clients
    # through the shared factory and role-specific sidecars.
    assert client is None


def test_golden_set_real_mode_uses_real_settings_and_persistent_artifacts(
    tmp_path: Path,
) -> None:
    script = _load_script()
    base = Settings(
        _env_file=None,
        vlm_mock_mode=True,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key="test-secret-value-12345",
        vlm_model="gemini-test-model",
    )
    captured: list[tuple[Settings, object, object]] = []

    def fake_runner(
        request: object,
        *,
        settings: Settings,
        client: object,
        run_id: str,
        today: object,
    ) -> SimpleNamespace:
        captured.append((settings, client, request))
        return _policy_fake_report()

    artifacts = tmp_path / "real_artifacts"
    summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR,
        cases=[script.GOLDEN_CASES[0]],
        mode="real",
        settings=base,
        artifacts_dir=artifacts,
        runner=fake_runner,
    )

    assert summary["mode"] == "real"
    assert summary["model"] == "gemini-test-model"
    assert summary["total"] == 1
    assert summary["passed"] == 1
    assert summary["cases"][0]["artifacts_dir"] == (
        artifacts / "pharmacy_clean_fa"
    ).as_posix()
    settings, client, request = captured[0]
    assert settings.vlm_mock_mode is False
    assert settings.vlm_model == "gemini-test-model"
    assert settings.artifacts_dir == artifacts / "pharmacy_clean_fa"
    assert settings.archive_path != base.archive_path
    assert client is None
    assert str(request.file_path).endswith("01_pharmacy_clean.jpg")


def test_golden_set_real_mode_uses_real_required_findings_override(
    tmp_path: Path,
) -> None:
    script = _load_script()
    real_case = next(
        case
        for case in script.GOLDEN_CASES
        if case["id"] == "whatsapp_pharmacy_digit_tamper"
    )

    def fake_runner(
        request: object,
        *,
        settings: Settings,
        client: object,
        run_id: str,
        today: object,
    ) -> SimpleNamespace:
        return _policy_fake_report(
            public_status="UNDER_REVIEW",
            verdict="SUSPICIOUS",
            priority="MEDIUM",
            analysis_status="PARTIAL",
            math_ok=False,
            findings=[
                SimpleNamespace(code="L1_METADATA_STRIPPED_MESSENGER"),
                SimpleNamespace(code="L4_TOTAL_MISMATCH"),
            ],
        )

    base = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key="test-secret-value-12345",
        vlm_model="gemini-test-model",
    )
    real_summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR,
        cases=[real_case],
        mode="real",
        settings=base,
        artifacts_dir=tmp_path / "real",
        runner=fake_runner,
    )
    assert real_summary["passed"] == 1
    assert real_summary["cases"][0]["required_findings"] == [
        "L1_METADATA_STRIPPED_MESSENGER",
        "L4_TOTAL_MISMATCH",
    ]

    mock_summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR, cases=[real_case], mode="mock"
    )
    assert mock_summary["passed"] == 1
    assert mock_summary["cases"][0]["required_findings"] == [
        "L1_METADATA_STRIPPED_MESSENGER",
        "L4_TOTAL_MISMATCH",
    ]


def test_golden_set_real_mode_redacts_runner_errors(tmp_path: Path) -> None:
    script = _load_script()
    secret = "custom-secret-value-987654"
    base = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key=secret,
        vlm_model="gemini-test-model",
    )

    def failing_runner(*args: object, **kwargs: object) -> object:
        raise RuntimeError(f"provider rejected {secret}")

    summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR,
        cases=[script.GOLDEN_CASES[0]],
        mode="real",
        settings=base,
        artifacts_dir=tmp_path / "real",
        runner=failing_runner,
    )

    assert summary["total"] == 1
    assert summary["passed"] == 0
    case = summary["cases"][0]
    assert case["passed"] is False
    assert case["public_status"] is None
    assert case["internal_verdict"] is None
    assert any(failure.startswith("runner_error:") for failure in case["failures"])
    assert secret not in json.dumps(summary, ensure_ascii=False)
    assert "***" in case["failures"][0]


def test_golden_set_mock_repeat_aggregates_stability() -> None:
    script = _load_script()
    passing_case = next(
        case
        for case in script.GOLDEN_CASES
        if case["id"] == "whatsapp_pharmacy_digit_tamper"
    )

    summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR,
        cases=[passing_case],
        mode="mock",
        repeats=2,
    )

    assert summary["repeats"] == 2
    assert summary["total"] == 1
    assert summary["passed"] == 1
    assert summary["runs_total"] == 2
    assert summary["runs_passed"] == 2
    assert summary["run_pass_rate"] == 1.0
    assert summary["outcome_stability"] == 1.0
    assert summary["findings_stability"] == 1.0
    case = summary["cases"][0]
    assert case["runs"] == 2
    assert case["runs_passed"] == 2
    assert case["pass_rate"] == 1.0
    assert case["outcome_stable"] is True
    assert case["findings_stable"] is True
    assert case["outcome_counts"] == {"UNDER_REVIEW|SUSPICIOUS": 2}
    assert len(case["run_records"]) == 2
    assert all(run["passed"] for run in case["run_records"])


def test_golden_set_repeat_detects_unstable_runner(tmp_path: Path) -> None:
    script = _load_script()
    calls = {"n": 0}

    def fake_runner(
        request: object,
        *,
        settings: Settings,
        client: object,
        run_id: str,
        today: object,
    ) -> SimpleNamespace:
        calls["n"] += 1
        if calls["n"] % 2 == 1:
            return _policy_fake_report()
        return _policy_fake_report(
            public_status="UNDER_REVIEW",
            verdict="HIGH_SUSPICION",
            priority="HIGH",
            analysis_status="COMPLETE",
            math_ok=False,
            findings=[SimpleNamespace(code="L4_TOTAL_MISMATCH")],
        )

    base = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key="test-secret-value-12345",
        vlm_model="gemini-test-model",
    )
    summary = script.evaluate_golden_set(
        script.DEFAULT_SAMPLES_DIR,
        cases=[script.GOLDEN_CASES[0]],
        mode="real",
        settings=base,
        artifacts_dir=tmp_path / "real",
        repeats=2,
        runner=fake_runner,
    )

    assert calls["n"] == 2
    assert summary["repeats"] == 2
    assert summary["runs_total"] == 2
    assert summary["runs_passed"] == 1
    assert summary["run_pass_rate"] == 0.5
    assert summary["passed"] == 0
    assert summary["outcome_stability"] == 0.0
    assert summary["findings_stability"] == 0.0
    assert summary["flagged_precision"] == 0.0
    assert summary["flagged_recall"] is None
    case = summary["cases"][0]
    assert case["passed"] is False
    assert case["public_status"] == "mixed"
    assert case["internal_verdict"] == "mixed"
    assert case["outcome_counts"] == {
        "NO_SIGNIFICANT_SIGNAL|NO_SIGNIFICANT_SIGNAL": 1,
        "UNDER_REVIEW|HIGH_SUSPICION": 1,
    }
    assert case["math_ok"] is None
    assert case["found_findings"] == ["L4_TOTAL_MISMATCH"]
    assert case["common_findings"] == []
    assert case["finding_frequency"] == {"L4_TOTAL_MISMATCH": 1}
    assert case["failures"]


def test_golden_set_rejects_non_positive_repeat() -> None:
    script = _load_script()

    with pytest.raises(ValueError):
        script.evaluate_golden_set(
            script.DEFAULT_SAMPLES_DIR,
            cases=[script.GOLDEN_CASES[0]],
            repeats=0,
        )
