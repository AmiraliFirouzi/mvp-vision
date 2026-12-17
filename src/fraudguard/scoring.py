"""Adaptive risk scoring: weighted layer scores, penalties, decision thresholds."""

from __future__ import annotations

from fraudguard.config import Settings
from fraudguard.schemas import (
    Decision,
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

_SEVERITY_SCORES: dict[Severity, float] = {
    Severity.INFO: 0.0,
    Severity.LOW: 15.0,
    Severity.MEDIUM: 45.0,
    Severity.HIGH: 75.0,
    Severity.CRITICAL: 100.0,
}
_LEVEL_DECISIONS: dict[RiskLevel, Decision] = {
    RiskLevel.LOW: Decision.APPROVE,
    RiskLevel.MEDIUM: Decision.MANUAL_REVIEW,
    RiskLevel.HIGH: Decision.REJECT,
    RiskLevel.CRITICAL: Decision.REFER_INSPECTION,
}
_DECISION_ORDER: dict[Decision, int] = {
    Decision.APPROVE: 0,
    Decision.MANUAL_REVIEW: 1,
    Decision.REJECT: 2,
    Decision.REFER_INSPECTION: 3,
}
_UNAVAILABLE = (LayerStatus.ERROR, LayerStatus.SKIPPED)
# A numeric contradiction in a HIGH finding is treated as a hard fraud signal:
# the weighted score stays as computed, but the suggested decision is floored
# to REJECT so a low weight (e.g. stripped metadata) can never soften it (ADR-028).
_AMOUNT_TAMPERING_CODES = frozenset(
    {"L4_LINE_TOTAL_MISMATCH", "L4_TOTAL_MISMATCH", "L4_CLAIM_TOTAL_MISMATCH"}
)
# Incomplete/unverifiable/non-financial documents and identity-script issues can
# never be approved automatically (ADR-029/030/035).
_REVIEW_FLOOR_CODES = frozenset(
    {
        "L4_EXTRACTION_INCOMPLETE",
        "L4_UNVERIFIABLE_DOCUMENT",
        "L4_NON_FINANCIAL_DOCUMENT",
        "L4_NUMERAL_SCRIPT_MISMATCH",
        "L4_NATIONAL_ID_INVALID",
        "L4_PAYMENT_ROLE_SWAP_SUSPECTED",
    }
)
_L3_TAMPERING_CODES = frozenset(
    {
        "L3_DIGIT_TAMPERING",
        "L3_WHITE_OUT_ERASE",
        "L3_FONT_MISMATCH",
        "L3_NAME_FONT_MISMATCH",
        "L3_NUMERAL_SCRIPT_INCONSISTENCY",
    }
)
# A lone stamp/signature suspicion on an otherwise non-financial document is a
# subjective visual signal and floors to MANUAL_REVIEW (ADR-048); reject still
# applies when it is combined with another high forgery signal or amount/date
# tampering.
_NON_FINANCIAL_FORGERY_CODES = frozenset(
    {
        "L1_EDITOR_MARKERS",
        "L1_THUMBNAIL_MISMATCH",
        "L3_DIGIT_TAMPERING",
        "L3_WHITE_OUT_ERASE",
        "L3_FONT_MISMATCH",
        "L3_NAME_FONT_MISMATCH",
        "L3_NUMERAL_SCRIPT_INCONSISTENCY",
        "L3_ALIGNMENT_ANOMALY",
        "L3_HANDWRITTEN_ALTERATION",
    }
)


def _findings_score(findings: list[Finding]) -> float:
    return max((_SEVERITY_SCORES[finding.severity] for finding in findings), default=0.0)


def _select_weights(layer1: Layer1Report, settings: Settings) -> dict[str, float]:
    if layer1.status in _UNAVAILABLE:
        return settings.weights_base
    if layer1.metadata_state is MetadataState.EDITED:
        return settings.weights_edited
    if layer1.metadata_state in (
        MetadataState.STRIPPED_MESSENGER,
        MetadataState.STRIPPED_UNKNOWN,
    ):
        return settings.weights_stripped
    return settings.weights_base


def risk_level_for_score(score: float, settings: Settings) -> RiskLevel:
    """Map a 0-100 risk score to a risk level using configured thresholds."""
    if score >= settings.risk_threshold_critical:
        return RiskLevel.CRITICAL
    if score >= settings.risk_threshold_high:
        return RiskLevel.HIGH
    if score >= settings.risk_threshold_medium:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def score(
    layer0: Layer0Report,
    layer1: Layer1Report,
    layer2: Layer2Report,
    layer3: Layer3Report,
    layer4: Layer4Report,
    settings: Settings,
) -> Layer4Report:
    """Fill scoring fields of ``Layer4Report`` from all layer reports and settings."""
    scores: dict[str, float] = {
        "l1": _findings_score(layer1.findings),
        "l2": layer2.pixel_risk,
        "l3": _findings_score(layer3.findings),
        "l4": _findings_score(layer4.findings),
    }
    available = {
        "l1": layer1.status not in _UNAVAILABLE,
        "l2": layer2.status not in _UNAVAILABLE,
        "l3": layer3.status not in _UNAVAILABLE,
        "l4": layer4.status not in _UNAVAILABLE,
    }
    selected = _select_weights(layer1, settings)
    available_weights: dict[str, float] = {}
    for key in scores:
        weight = float(selected.get(key, 0.0))
        if available[key] and weight > 0:
            available_weights[key] = weight
    total_weight = sum(available_weights.values())

    weights_used: dict[str, float] = {}
    weighted_sum = 0.0
    if total_weight > 0:
        for key, weight in available_weights.items():
            normalized = weight / total_weight
            weights_used[key] = round(normalized, 6)
            weighted_sum += normalized * scores[key]

    penalty = settings.duplicate_penalty if layer0.duplicate_candidates else 0.0
    risk_score = round(min(100.0, max(0.0, weighted_sum + penalty)), 2)
    risk_level = risk_level_for_score(risk_score, settings)
    decision = _LEVEL_DECISIONS[risk_level]

    needs_review = (
        layer0.is_blurry
        or bool(layer0.duplicate_candidates)
        or layer3.status is LayerStatus.ERROR
        or layer4.status in (LayerStatus.ERROR, LayerStatus.SKIPPED)
        or layer4.math_ok is False
        or layer4.date_valid is False
        or any(finding.code in _REVIEW_FLOOR_CODES for finding in layer4.findings)
        or any(
            finding.code in _L3_TAMPERING_CODES and finding.severity is Severity.HIGH
            for finding in layer3.findings
        )
        or any(finding.code == "L3_AMOUNT_DISAGREEMENT" for finding in layer3.findings)
    )
    if total_weight <= 0 or needs_review:
        if _DECISION_ORDER[decision] < _DECISION_ORDER[Decision.MANUAL_REVIEW]:
            decision = Decision.MANUAL_REVIEW

    amount_tampering = any(
        finding.code in _AMOUNT_TAMPERING_CODES and finding.severity is Severity.HIGH
        for finding in layer4.findings
    )
    non_financial = any(
        finding.code == "L4_NON_FINANCIAL_DOCUMENT" for finding in layer4.findings
    )
    non_financial_forgery = non_financial and any(
        finding.code in _NON_FINANCIAL_FORGERY_CODES
        and finding.severity in (Severity.HIGH, Severity.CRITICAL)
        for report in (layer1, layer3, layer4)
        for finding in report.findings
    )
    if (
        amount_tampering or non_financial_forgery
    ) and _DECISION_ORDER[decision] < _DECISION_ORDER[Decision.REJECT]:
        decision = Decision.REJECT

    return Layer4Report(
        status=layer4.status,
        math_ok=layer4.math_ok,
        items_subtotal_diff=layer4.items_subtotal_diff,
        subtotal_payable_diff=layer4.subtotal_payable_diff,
        claim_document_diff=layer4.claim_document_diff,
        date_valid=layer4.date_valid,
        weights_used=weights_used,
        risk_score=risk_score,
        risk_level=risk_level,
        decision=decision,
        findings=list(layer4.findings),
        audit_checks=list(layer4.audit_checks),
    )
