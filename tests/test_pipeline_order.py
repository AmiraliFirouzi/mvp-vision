"""Traceable-mock execution-order tests for the two-stage VLM pipeline (plan §15.1)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from fraudguard import pipeline
from fraudguard.config import Settings
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import (
    VLM_A_LINEAGE_ID,
    AnalysisRequest,
    EvidenceKind,
    LayerStatus,
    PublicStatus,
    VerificationStatus,
)
from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.reviewer import VLM_B_SYSTEM_PROMPT

TODAY = None


def _invoice_image() -> bytes:
    img = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(6):
        y = 50 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
        draw.rectangle([30, y - 14, 120, y - 4], fill="black")
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def _payload(
    *,
    unit_price: str = "125000.50",
    line_total: str = "250001.00",
    declared_total: str = "250001.00",
) -> str:
    return json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "A-123",
                "issue_date_raw": "1405/09/26",
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "2",
                        "unit_price": unit_price,
                        "line_total": line_total,
                    }
                ],
                "declared_total": declared_total,
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
            "narrative_fa": "مهر فروشنده در پایین سند دیده می‌شود.",
        },
        ensure_ascii=False,
    )


def _review_json(**overrides: object) -> str:
    payload: dict[str, object] = {
        "assessment": "NO_SIGNIFICANT_SIGNAL",
        "summary_fa": "شواهد کلاسیک و ممیزی تناقضی نشان نمی‌دهند.",
        "key_evidence_ids": ["items_total"],
        "conflicts": [],
        "missing_evidence": [],
        "recommended_public_action": "NO_SIGNIFICANT_SIGNAL",
        "recommended_internal_priority": "LOW",
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_script_check=False,
        vlm_typography_check=False,
        vlm_review_enabled=True,
    )


def _request() -> AnalysisRequest:
    return AnalysisRequest(
        file_bytes=_invoice_image(),
        claim_id="CLM-ORDER",
    )


class _CaptureClient(VLMClient):
    is_mock = False
    model = "trace-vlm"

    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.calls.append(
            {
                "image_bytes": image_bytes,
                "mime_type": mime_type,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            }
        )
        item = self._responses[min(len(self.calls) - 1, len(self._responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return str(item)


def _install_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], dict[str, object]]:
    events: list[str] = []
    captured: dict[str, object] = {}

    def wrap_layer(module: object, attr: str, label: str) -> None:
        original = getattr(module, attr)

        def wrapper(*args: object, **kwargs: object) -> object:
            events.append(label)
            return original(*args, **kwargs)

        monkeypatch.setattr(module, attr, wrapper)

    wrap_layer(pipeline.layer0_quality, "analyze", "classic:quality")
    wrap_layer(pipeline.layer1_metadata, "analyze", "classic:metadata")
    wrap_layer(pipeline.layer2_pixel, "analyze", "classic:pixel")
    wrap_layer(pipeline.layer3_vlm, "analyze", "vlm_a")
    wrap_layer(pipeline.layer4_audit, "audit", "audit")

    original_prepare = pipeline.prepare_vlm_review_input

    def prepare_wrapper(**kwargs: object) -> object:
        events.append("review_input")
        result = original_prepare(**kwargs)
        captured["review_input"] = result
        return result

    monkeypatch.setattr(pipeline, "prepare_vlm_review_input", prepare_wrapper)

    original_review = pipeline.review_evidence

    def review_wrapper(**kwargs: object) -> object:
        events.append("vlm_b")
        captured["review_kwargs"] = kwargs
        result = original_review(**kwargs)
        captured["review_outcome"] = result
        return result

    monkeypatch.setattr(pipeline, "review_evidence", review_wrapper)

    original_validate = pipeline.validate_vlm_review

    def validate_wrapper(*args: object, **kwargs: object) -> object:
        events.append("policy:validate")
        return original_validate(*args, **kwargs)

    monkeypatch.setattr(pipeline, "validate_vlm_review", validate_wrapper)

    original_policy = pipeline.evaluate_policy

    def policy_wrapper(*args: object, **kwargs: object) -> object:
        events.append("policy")
        result = original_policy(*args, **kwargs)
        captured["policy_args"] = args
        captured["policy_kwargs"] = kwargs
        captured["policy_result"] = result
        return result

    monkeypatch.setattr(pipeline, "evaluate_policy", policy_wrapper)
    return events, captured


def test_execution_order_classic_vlm_a_audit_vlm_b_policy_with_full_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events, captured = _install_trace(monkeypatch)
    client = _CaptureClient([_payload(), _review_json()])

    report = run_analysis(
        _request(),
        settings=_settings(tmp_path),
        client=client,
        run_id="run-order-clean",
        today=TODAY,
    )

    assert events == [
        "classic:quality",
        "classic:metadata",
        "classic:pixel",
        "vlm_a",
        "audit",
        "review_input",
        "vlm_b",
        "policy:validate",
        "policy",
    ]
    review_kwargs = captured["review_kwargs"]
    review_input = review_kwargs["review_input"]
    package = review_input.package
    assert package is report.evidence_package
    assert package.audit_checks
    assert any(check.check_name == "items_total" for check in package.audit_checks)
    assert package.missing_checks == []
    assert package.analysis_coverage == 1.0
    assert any(item.limitations_fa for item in package.classical_evidence)
    assert review_kwargs["validator"] is not None
    assert review_input.panels == ["original", "overlay", "heatmap"]
    assert review_input.review_text in client.calls[1]["user_prompt"]
    assert "audit_checks" in client.calls[1]["user_prompt"]

    vlm_a_call, vlm_b_call = client.calls
    assert vlm_a_call["mime_type"] == "image/jpeg"
    assert vlm_a_call["image_bytes"] == _invoice_image()
    assert vlm_a_call["system_prompt"] != VLM_B_SYSTEM_PROMPT
    assert vlm_b_call["mime_type"] == "image/png"
    assert vlm_b_call["image_bytes"].startswith(b"\x89PNG\r\n\x1a\n")
    assert vlm_b_call["system_prompt"] == VLM_B_SYSTEM_PROMPT

    policy_args = captured["policy_args"]
    policy_kwargs = captured["policy_kwargs"]
    assert policy_args[0] is report.evidence_package
    assert policy_kwargs["vlm_review"] == report.vlm_review
    assert captured["policy_result"] == (report.public_result, report.internal_result)
    assert report.public_result is not None
    assert report.public_result.status is PublicStatus.NO_SIGNIFICANT_SIGNAL
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.analysis_status.value == "COMPLETE"
    assert not hasattr(report, "decision")
    assert not hasattr(report, "risk_score")
    assert not hasattr(report.layer4, "weights_used")
    assert "- وضعیت کاربر: بدون نشانهٔ قابل توجه" in report.plain_report_fa
    kinds = {item.evidence_kind for item in package.classical_evidence}
    assert EvidenceKind.FILE_METADATA in kinds
    assert EvidenceKind.CLASSICAL_IMAGE in kinds
    assert package.audit_checks
    assert all(item.lineage_id and item.independence_group for item in package.classical_evidence)


def test_vlm_b_policy_failure_runs_fallback_after_policy_validation_and_keeps_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events, captured = _install_trace(monkeypatch)
    mismatch_payload = _payload(
        unit_price="100.00", line_total="300.00", declared_total="250.00"
    )
    healthy_claim = _review_json(
        assessment="NO_SIGNIFICANT_SIGNAL",
        recommended_public_action="NO_SIGNIFICANT_SIGNAL",
        recommended_internal_priority="LOW",
        key_evidence_ids=[],
        summary_fa="سند سالم است.",
    )
    client = _CaptureClient([mismatch_payload, healthy_claim, healthy_claim])

    report = run_analysis(
        _request(),
        settings=_settings(tmp_path),
        client=client,
        run_id="run-order-fallback",
        today=TODAY,
    )

    assert events[:5] == [
        "classic:quality",
        "classic:metadata",
        "classic:pixel",
        "vlm_a",
        "audit",
    ]
    assert "review_input" in events
    assert events.count("vlm_b") == 1
    assert events.count("policy:validate") == 2
    assert events[-1] == "policy"
    assert events.index("audit") < events.index("vlm_b") < events.index("policy")
    assert events.index("vlm_b") < events.index("policy:validate") < events.index("policy")

    assert len(client.calls) == 3
    review_kwargs = captured["review_kwargs"]
    package = review_kwargs["review_input"].package
    found_checks = {
        check.check_name
        for check in package.audit_checks
        if check.status.value == "found"
    }
    assert {"item_line_total[0]", "items_total"} <= found_checks

    policy_kwargs = captured["policy_kwargs"]
    assert policy_kwargs["vlm_review"] is None
    errors = policy_kwargs["vlm_review_errors"]
    assert errors
    assert any("نقض قواعد سیاست" in error for error in errors)

    assert report.vlm_review is None
    l4_items = [item for item in package.classical_evidence if item.code.startswith("L4_")]
    assert l4_items
    for item in l4_items:
        assert item.evidence_kind is EvidenceKind.DETERMINISTIC_AUDIT
        assert item.lineage_id == VLM_A_LINEAGE_ID
        assert item.independence_group == VLM_A_LINEAGE_ID
        assert item.verification_status is VerificationStatus.NOT_REQUIRED
        assert item.derived_from == ["extraction"]

    assert report.public_result is not None
    assert report.public_result.status is PublicStatus.UNDER_REVIEW
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert report.internal_result.analysis_status.value == "PARTIAL"
    assert report.internal_result.review_required is True
    assert report.internal_result.vlm_review is None
    missing_conflict = next(
        conflict
        for conflict in report.internal_result.conflicts
        if conflict["type"] == "vlm_review_missing"
    )
    assert "نقض قواعد سیاست" in missing_conflict["detail"]
    assert report.evidence_package is not None
    assert report.evidence_package.audit_checks == package.audit_checks
    assert {
        check.check_name
        for check in report.evidence_package.audit_checks
        if check.status.value == "found"
    } == found_checks


def test_vlm_b_vlm_error_runs_fallback_and_preserves_classical_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events, captured = _install_trace(monkeypatch)
    client = _CaptureClient([_payload(), VLMError("provider timeout")])

    report = run_analysis(
        _request(),
        settings=_settings(tmp_path),
        client=client,
        run_id="run-order-vlm-error",
        today=TODAY,
    )

    assert events == [
        "classic:quality",
        "classic:metadata",
        "classic:pixel",
        "vlm_a",
        "audit",
        "review_input",
        "vlm_b",
        "policy",
    ]
    assert len(client.calls) == 2
    policy_kwargs = captured["policy_kwargs"]
    assert policy_kwargs["vlm_review"] is None
    assert any("provider timeout" in error for error in policy_kwargs["vlm_review_errors"])

    assert report.vlm_review is None
    assert report.evidence_package is not None
    assert report.evidence_package.audit_checks
    assert report.evidence_package.classical_evidence
    assert report.public_result is not None
    assert report.public_result.status is PublicStatus.TEMPORARILY_UNAVAILABLE
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.internal_result.analysis_status.value == "PARTIAL"
    missing_conflict = next(
        conflict
        for conflict in report.internal_result.conflicts
        if conflict["type"] == "vlm_review_missing"
    )
    assert "provider timeout" in missing_conflict["detail"]


def test_layer2_failure_is_reported_in_missing_checks_to_vlm_b_and_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events, captured = _install_trace(monkeypatch)

    def failing_pixel(*args: object, **kwargs: object) -> object:
        events.append("classic:pixel:error")
        raise RuntimeError("pixel crashed")

    monkeypatch.setattr(pipeline.layer2_pixel, "analyze", failing_pixel)
    review = _review_json(
        assessment="INCONCLUSIVE",
        summary_fa="بررسی پیکسلی کامل نشد؛ نتیجه‌گیری ممکن نیست.",
        key_evidence_ids=["items_total"],
        recommended_public_action="TEMPORARILY_UNAVAILABLE",
        recommended_internal_priority="LOW",
    )
    client = _CaptureClient([_payload(), review])

    report = run_analysis(
        _request(),
        settings=_settings(tmp_path),
        client=client,
        run_id="run-order-layer2-error",
        today=TODAY,
    )

    assert events.index("classic:pixel:error") < events.index("vlm_a")
    assert events.index("audit") < events.index("vlm_b") < events.index("policy")
    package = captured["review_kwargs"]["review_input"].package
    assert "layer2_pixel" in package.missing_checks
    assert package.image_quality["layer0_status"] == "ok"
    assert report.layer2.status is LayerStatus.ERROR
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.public_result is not None
    assert report.public_result.status is PublicStatus.TEMPORARILY_UNAVAILABLE
    assert report.layer2.status is LayerStatus.ERROR
