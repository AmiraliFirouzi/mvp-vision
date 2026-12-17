"""Tests for adaptive scoring: weights, renormalization, penalties, levels, decisions."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from fraudguard import scoring
from fraudguard.config import Settings
from fraudguard.schemas import (
    Decision,
    DuplicateCandidate,
    Finding,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    LayerStatus,
    MetadataState,
    RiskLevel,
    Severity,
)

PHASH = "0123456789abcdef"


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def _finding(severity: Severity, layer: int = 1, code: str = "TEST") -> Finding:
    return Finding(
        code=code,
        severity=severity,
        title_fa="یافته آزمایشی",
        detail_fa="جزئیات آزمایشی",
        layer=layer,
    )


def _layer0(
    *,
    is_blurry: bool = False,
    duplicate_candidates: list[DuplicateCandidate] | None = None,
) -> Layer0Report:
    return Layer0Report(
        blur_score=200.0 if not is_blurry else 0.0,
        is_blurry=is_blurry,
        phash_hex=PHASH,
        duplicate_candidates=duplicate_candidates or [],
    )


def _duplicate() -> DuplicateCandidate:
    return DuplicateCandidate(
        doc_id="doc-0",
        filename="old.jpg",
        hamming_distance=2,
        created_at=datetime(2026, 12, 17, tzinfo=UTC),
    )


def _layer1(
    *,
    metadata_state: MetadataState = MetadataState.INTACT,
    status: LayerStatus = LayerStatus.OK,
    findings: list[Finding] | None = None,
) -> Layer1Report:
    return Layer1Report(
        status=status,
        metadata_state=metadata_state,
        findings=findings or [],
    )


def _layer2(
    *, pixel_risk: float = 0.0, status: LayerStatus = LayerStatus.OK
) -> Layer2Report:
    return Layer2Report(status=status, pixel_risk=pixel_risk)


def _layer3(
    *,
    status: LayerStatus = LayerStatus.OK,
    findings: list[Finding] | None = None,
) -> Layer3Report:
    return Layer3Report(
        status=status,
        model="mock-vlm",
        mock=True,
        findings=findings or [],
    )


def _layer4(
    *,
    status: LayerStatus = LayerStatus.OK,
    findings: list[Finding] | None = None,
    math_ok: bool | None = True,
    items_subtotal_diff: Decimal | None = None,
    subtotal_payable_diff: Decimal | None = None,
    claim_document_diff: Decimal | None = None,
    date_valid: bool | None = True,
) -> Layer4Report:
    return Layer4Report(
        status=status,
        math_ok=math_ok,
        items_subtotal_diff=items_subtotal_diff,
        subtotal_payable_diff=subtotal_payable_diff,
        claim_document_diff=claim_document_diff,
        date_valid=date_valid,
        findings=findings or [],
    )


def test_clean_document_is_low_and_approved() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.APPROVE
    assert result.weights_used == {"l1": 0.2, "l2": 0.25, "l3": 0.2, "l4": 0.35}
    assert sum(result.weights_used.values()) == pytest.approx(1.0)


def test_base_weights_weighted_sum_reaches_critical() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(findings=[_finding(Severity.HIGH, layer=1)]),
        _layer2(pixel_risk=100.0),
        _layer3(findings=[_finding(Severity.MEDIUM, layer=3)]),
        _layer4(findings=[_finding(Severity.CRITICAL, layer=4)]),
        _settings(),
    )
    # 0.20*75 + 0.25*100 + 0.20*45 + 0.35*100 = 84.0
    assert result.risk_score == 84.0
    assert result.risk_level is RiskLevel.CRITICAL
    assert result.decision is Decision.REFER_INSPECTION


@pytest.mark.parametrize(
    ("severity", "expected_score"),
    [
        (Severity.INFO, 0.0),
        (Severity.LOW, 5.25),
        (Severity.MEDIUM, 15.75),
        (Severity.HIGH, 26.25),
        (Severity.CRITICAL, 35.0),
    ],
)
def test_single_finding_severity_maps_to_layer_score(
    severity: Severity, expected_score: float
) -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(findings=[_finding(severity, layer=4)]),
        _settings(),
    )
    assert result.risk_score == expected_score


def test_layer_score_uses_worst_finding_severity() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(
            findings=[
                _finding(Severity.LOW, layer=4),
                _finding(Severity.CRITICAL, layer=4),
                _finding(Severity.MEDIUM, layer=4),
            ]
        ),
        _settings(),
    )
    # max(15, 100, 45) * 0.35 = 35.0, not the sum
    assert result.risk_score == 35.0


def test_high_risk_maps_to_reject() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(pixel_risk=100.0),
        _layer3(),
        _layer4(findings=[_finding(Severity.HIGH, layer=4)]),
        _settings(),
    )
    # 0.25*100 + 0.35*75 = 51.25
    assert result.risk_score == 51.25
    assert result.risk_level is RiskLevel.HIGH
    assert result.decision is Decision.REJECT


def test_edited_metadata_uses_edited_weights() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(metadata_state=MetadataState.EDITED, findings=[_finding(Severity.HIGH)]),
        _layer2(),
        _layer3(),
        _layer4(),
        _settings(),
    )
    assert result.weights_used == {"l1": 0.22, "l2": 0.22, "l3": 0.2, "l4": 0.36}
    assert result.risk_score == 16.5
    assert result.decision is Decision.APPROVE


@pytest.mark.parametrize(
    "state", [MetadataState.STRIPPED_MESSENGER, MetadataState.STRIPPED_UNKNOWN]
)
def test_stripped_metadata_uses_stripped_weights(state: MetadataState) -> None:
    result = scoring.score(
        _layer0(),
        _layer1(metadata_state=state),
        _layer2(pixel_risk=100.0),
        _layer3(),
        _layer4(),
        _settings(),
    )
    assert result.weights_used == {"l1": 0.06, "l2": 0.32, "l3": 0.26, "l4": 0.36}
    assert result.risk_score == 32.0
    assert result.risk_level is RiskLevel.MEDIUM
    assert result.decision is Decision.MANUAL_REVIEW


def test_error_layer_is_dropped_and_remaining_weights_renormalized() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(status=LayerStatus.ERROR),
        _layer4(findings=[_finding(Severity.HIGH, layer=4)]),
        _settings(),
    )
    assert "l3" not in result.weights_used
    assert result.weights_used == pytest.approx(
        {"l1": 0.25, "l2": 0.3125, "l4": 0.4375}
    )
    assert sum(result.weights_used.values()) == pytest.approx(1.0)
    assert result.risk_score == 32.81


def test_skipped_layer_is_excluded_from_weights() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(status=LayerStatus.SKIPPED),
        _settings(),
    )
    assert result.weights_used == pytest.approx(
        {"l1": 0.307692, "l2": 0.384615, "l3": 0.307692}
    )
    assert result.risk_score == 0.0
    assert result.decision is Decision.MANUAL_REVIEW


def test_layer3_error_floors_decision_to_manual_review() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(status=LayerStatus.ERROR),
        _layer4(),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW
    assert "l3" not in result.weights_used


def test_math_not_ok_below_threshold_floors_to_manual_review() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(math_ok=False, findings=[]),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.decision is Decision.MANUAL_REVIEW


def test_date_not_valid_floors_to_manual_review() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(date_valid=False, findings=[]),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.decision is Decision.MANUAL_REVIEW


def test_layer4_error_floors_to_manual_review() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(status=LayerStatus.ERROR, math_ok=None, date_valid=None),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.decision is Decision.MANUAL_REVIEW
    assert "l4" not in result.weights_used


@pytest.mark.parametrize(
    "code", ["L4_EXTRACTION_INCOMPLETE", "L4_UNVERIFIABLE_DOCUMENT"]
)
def test_review_floor_codes_force_manual_review(code: str) -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(
            math_ok=True,
            findings=[_finding(Severity.MEDIUM, layer=4, code=code)],
        ),
        _settings(),
    )
    assert result.risk_score < 25.0
    assert result.decision is Decision.MANUAL_REVIEW


def test_review_floor_does_not_downgrade_reject_or_critical() -> None:
    rejected = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(status=LayerStatus.ERROR),
        _layer4(findings=[_finding(Severity.HIGH, layer=4, code="L4_TOTAL_MISMATCH")]),
        _settings(),
    )
    assert rejected.decision is Decision.REJECT

    critical = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(pixel_risk=100.0),
        _layer3(status=LayerStatus.ERROR),
        _layer4(
            findings=[
                _finding(Severity.HIGH, layer=4, code="L4_TOTAL_MISMATCH"),
                _finding(Severity.CRITICAL, layer=4, code="OTHER"),
            ]
        ),
        _settings(),
    )
    assert critical.risk_level is RiskLevel.CRITICAL
    assert critical.decision is Decision.REFER_INSPECTION


def test_non_financial_document_floors_to_manual_review() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(
            findings=[_finding(Severity.INFO, layer=4, code="L4_NON_FINANCIAL_DOCUMENT")]
        ),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


@pytest.mark.parametrize(
    "finding",
    [
        _finding(Severity.HIGH, layer=1, code="L1_EDITOR_MARKERS"),
        _finding(Severity.HIGH, layer=3, code="L3_NAME_FONT_MISMATCH"),
        _finding(Severity.HIGH, layer=3, code="L3_NUMERAL_SCRIPT_INCONSISTENCY"),
    ],
)
def test_non_financial_document_with_high_forgery_is_rejected(
    finding: Finding,
) -> None:
    result = scoring.score(
        _layer0(),
        _layer1(findings=[finding] if finding.layer == 1 else []),
        _layer2(),
        _layer3(findings=[finding] if finding.layer == 3 else []),
        _layer4(
            findings=[_finding(Severity.INFO, layer=4, code="L4_NON_FINANCIAL_DOCUMENT")]
        ),
        _settings(),
    )
    assert result.decision is Decision.REJECT


def test_non_financial_stamp_only_is_manual_review_not_reject() -> None:
    stamp = _finding(
        Severity.HIGH, layer=3, code="L3_STAMP_SIGNATURE_SUSPICIOUS"
    )
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(findings=[stamp]),
        _layer4(
            findings=[_finding(Severity.INFO, layer=4, code="L4_NON_FINANCIAL_DOCUMENT")]
        ),
        _settings(),
    )
    assert result.risk_score == 15.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


def test_non_financial_stamp_plus_other_high_forgery_is_rejected() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(
            findings=[
                _finding(Severity.HIGH, layer=3, code="L3_STAMP_SIGNATURE_SUSPICIOUS"),
                _finding(Severity.HIGH, layer=3, code="L3_NAME_FONT_MISMATCH"),
            ]
        ),
        _layer4(
            findings=[_finding(Severity.INFO, layer=4, code="L4_NON_FINANCIAL_DOCUMENT")]
        ),
        _settings(),
    )
    assert result.decision is Decision.REJECT


def test_layer3_visual_finding_directly_affects_weighted_score() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(
            findings=[
                _finding(Severity.HIGH, layer=3, code="L3_WHITE_OUT_ERASE"),
            ]
        ),
        _layer4(),
        _settings(),
    )
    # 0.20 * 75 = 15.0, floored to MANUAL_REVIEW by the L3 tampering rule.
    assert result.risk_score == 15.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


@pytest.mark.parametrize(
    "code",
    [
        "L3_DIGIT_TAMPERING",
        "L3_WHITE_OUT_ERASE",
        "L3_FONT_MISMATCH",
        "L3_NAME_FONT_MISMATCH",
        "L3_NUMERAL_SCRIPT_INCONSISTENCY",
    ],
)
def test_high_l3_tampering_floors_decision_to_manual_review(code: str) -> None:
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(findings=[_finding(Severity.HIGH, layer=3, code=code)]),
        _layer4(),
        _settings(),
    )
    assert result.decision is Decision.MANUAL_REVIEW


def test_medium_l3_tampering_does_not_floor_decision() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(metadata_state=MetadataState.STRIPPED_UNKNOWN),
        _layer2(),
        _layer3(findings=[_finding(Severity.MEDIUM, layer=3, code="L3_FONT_MISMATCH")]),
        _layer4(),
        _settings(),
    )
    # 0.26 * 45 = 11.7 < 25 and no hard floor for MEDIUM L3 anomaly.
    assert result.risk_score == 11.7
    assert result.decision is Decision.APPROVE


@pytest.mark.parametrize(
    ("code", "severity"),
    [
        ("L4_NUMERAL_SCRIPT_MISMATCH", Severity.HIGH),
        ("L4_NATIONAL_ID_INVALID", Severity.MEDIUM),
    ],
)
def test_identity_audit_findings_floor_decision_to_manual_review(
    code: str, severity: Severity
) -> None:
    settings = _settings(
        risk_threshold_medium=80.0,
        risk_threshold_high=90.0,
        risk_threshold_critical=95.0,
    )
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(findings=[_finding(severity, layer=4, code=code)]),
        settings,
    )
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


def test_l3_amount_disagreement_floors_decision_to_manual_review() -> None:
    settings = _settings(
        risk_threshold_medium=80.0,
        risk_threshold_high=90.0,
        risk_threshold_critical=95.0,
    )
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(findings=[_finding(Severity.MEDIUM, layer=3, code="L3_AMOUNT_DISAGREEMENT")]),
        _layer4(),
        settings,
    )
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


def test_payment_role_swap_finding_floors_decision_to_manual_review() -> None:
    settings = _settings(
        risk_threshold_medium=80.0,
        risk_threshold_high=90.0,
        risk_threshold_critical=95.0,
    )
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(
            findings=[
                _finding(
                    Severity.MEDIUM, layer=4, code="L4_PAYMENT_ROLE_SWAP_SUSPECTED"
                )
            ]
        ),
        settings,
    )
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


def test_unavailable_layer1_falls_back_to_base_weights() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(metadata_state=MetadataState.EDITED, status=LayerStatus.ERROR),
        _layer2(),
        _layer3(),
        _layer4(findings=[_finding(Severity.HIGH, layer=4)]),
        _settings(),
    )
    assert "l1" not in result.weights_used
    assert result.weights_used == pytest.approx(
        {"l2": 0.3125, "l3": 0.25, "l4": 0.4375}
    )
    assert result.risk_score == 32.81


def test_duplicate_adds_penalty_and_floor_decision_to_manual_review() -> None:
    result = scoring.score(
        _layer0(duplicate_candidates=[_duplicate()]),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(),
        _settings(),
    )
    assert result.risk_score == 12.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


def test_duplicate_penalty_does_not_downgrade_higher_decision() -> None:
    result = scoring.score(
        _layer0(duplicate_candidates=[_duplicate()]),
        _layer1(),
        _layer2(pixel_risk=100.0),
        _layer3(),
        _layer4(findings=[_finding(Severity.HIGH, layer=4)]),
        _settings(),
    )
    assert result.risk_score == 63.25
    assert result.decision is Decision.REJECT


def test_blur_forces_manual_review_without_raising_score() -> None:
    result = scoring.score(
        _layer0(is_blurry=True),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(),
        _settings(),
    )
    assert result.risk_score == 0.0
    assert result.risk_level is RiskLevel.LOW
    assert result.decision is Decision.MANUAL_REVIEW


def test_all_layers_unavailable_still_requires_manual_review() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(status=LayerStatus.ERROR),
        _layer2(status=LayerStatus.ERROR),
        _layer3(status=LayerStatus.ERROR),
        _layer4(status=LayerStatus.SKIPPED),
        _settings(),
    )
    assert result.weights_used == {}
    assert result.risk_score == 0.0
    assert result.decision is Decision.MANUAL_REVIEW


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.0, RiskLevel.LOW),
        (24.99, RiskLevel.LOW),
        (25.0, RiskLevel.MEDIUM),
        (49.99, RiskLevel.MEDIUM),
        (50.0, RiskLevel.HIGH),
        (74.99, RiskLevel.HIGH),
        (75.0, RiskLevel.CRITICAL),
        (100.0, RiskLevel.CRITICAL),
    ],
)
def test_risk_level_threshold_boundaries(value: float, expected: RiskLevel) -> None:
    assert scoring.risk_level_for_score(value, _settings()) is expected


def test_custom_thresholds_penalty_and_weights_are_applied() -> None:
    settings = _settings(
        risk_threshold_medium=30.0,
        risk_threshold_high=55.0,
        risk_threshold_critical=80.0,
        duplicate_penalty=15.5,
        weights_base={"l1": 0.1, "l2": 0.2, "l3": 0.3, "l4": 0.4},
    )
    result = scoring.score(
        _layer0(duplicate_candidates=[_duplicate()]),
        _layer1(),
        _layer2(),
        _layer3(),
        _layer4(findings=[_finding(Severity.MEDIUM, layer=4)]),
        settings,
    )
    # 0.40*45 + 15.5 = 33.5
    assert result.weights_used == {"l1": 0.1, "l2": 0.2, "l3": 0.3, "l4": 0.4}
    assert result.risk_score == 33.5
    assert result.risk_level is RiskLevel.MEDIUM
    assert result.decision is Decision.MANUAL_REVIEW


def test_risk_score_is_clamped_to_100() -> None:
    result = scoring.score(
        _layer0(duplicate_candidates=[_duplicate()]),
        _layer1(findings=[_finding(Severity.CRITICAL)]),
        _layer2(pixel_risk=100.0),
        _layer3(findings=[_finding(Severity.CRITICAL, layer=3)]),
        _layer4(findings=[_finding(Severity.CRITICAL, layer=4)]),
        _settings(),
    )
    assert result.risk_score == 100.0
    assert result.risk_level is RiskLevel.CRITICAL
    assert result.decision is Decision.REFER_INSPECTION


def test_score_preserves_audit_checks() -> None:
    from fraudguard.schemas import AuditCheck, CheckStatus

    check = AuditCheck(
        check_name="subtotal_payable",
        actual_value=Decimal("0"),
        expected_value=Decimal("850000"),
        difference=Decimal("-850000"),
        tolerance=Decimal("4250"),
        source_fields=["extraction.payable_total"],
        status=CheckStatus.FOUND,
    )
    layer4 = _layer4(
        math_ok=False,
        subtotal_payable_diff=Decimal("-850000"),
        findings=[_finding(Severity.HIGH, layer=4, code="L4_TOTAL_MISMATCH")],
    ).model_copy(update={"audit_checks": [check]})

    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        layer4,
        _settings(),
    )

    assert result.audit_checks == [check]
    assert layer4.audit_checks == [check]


def test_score_preserves_audit_fields_without_mutating_input() -> None:
    layer4 = _layer4(
        status=LayerStatus.WARNING,
        math_ok=False,
        subtotal_payable_diff=Decimal("-50000"),
        date_valid=True,
        findings=[_finding(Severity.HIGH, layer=4, code="L4_TOTAL_MISMATCH")],
    )
    result = scoring.score(
        _layer0(),
        _layer1(),
        _layer2(),
        _layer3(),
        layer4,
        _settings(),
    )
    assert result is not layer4
    assert layer4.weights_used == {}
    assert layer4.risk_score == 0.0
    assert result.status is LayerStatus.WARNING
    assert result.math_ok is False
    assert result.subtotal_payable_diff == Decimal("-50000")
    assert result.items_subtotal_diff is None
    assert result.claim_document_diff is None
    assert result.date_valid is True
    assert [f.code for f in result.findings] == ["L4_TOTAL_MISMATCH"]
    assert result.risk_score == 26.25
    assert result.risk_level is RiskLevel.MEDIUM
    assert result.decision is Decision.REJECT


@pytest.mark.parametrize(
    "code",
    ["L4_LINE_TOTAL_MISMATCH", "L4_TOTAL_MISMATCH", "L4_CLAIM_TOTAL_MISMATCH"],
)
def test_high_amount_tampering_floor_rejects_regardless_of_low_score(code: str) -> None:
    result = scoring.score(
        _layer0(),
        _layer1(metadata_state=MetadataState.STRIPPED_UNKNOWN),
        _layer2(),
        _layer3(),
        _layer4(findings=[_finding(Severity.HIGH, layer=4, code=code)]),
        _settings(),
    )
    # Stripped weights: 0.36 * 75 = 27.0 -> still MEDIUM by threshold, but floored to REJECT.
    assert result.risk_score == 27.0
    assert result.risk_level is RiskLevel.MEDIUM
    assert result.decision is Decision.REJECT


def test_medium_amount_code_does_not_trigger_reject_floor() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(metadata_state=MetadataState.STRIPPED_UNKNOWN),
        _layer2(),
        _layer3(),
        _layer4(findings=[_finding(Severity.MEDIUM, layer=4, code="L4_TOTAL_MISMATCH")]),
        _settings(),
    )
    assert result.risk_score == 16.2
    assert result.decision is Decision.APPROVE


def test_amount_tampering_floor_does_not_downgrade_critical_decision() -> None:
    result = scoring.score(
        _layer0(),
        _layer1(findings=[_finding(Severity.HIGH, layer=1)]),
        _layer2(pixel_risk=100.0),
        _layer3(findings=[_finding(Severity.CRITICAL, layer=3)]),
        _layer4(findings=[_finding(Severity.HIGH, layer=4, code="L4_TOTAL_MISMATCH")]),
        _settings(),
    )
    assert result.risk_level is RiskLevel.CRITICAL
    assert result.decision is Decision.REFER_INSPECTION
