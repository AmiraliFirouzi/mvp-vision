"""Tests for the pure policy engine and VLM-B output validation."""

from __future__ import annotations

from decimal import Decimal

import pytest

from fraudguard.policy import (
    PUBLIC_MESSAGES_FA,
    evaluate_policy,
    validate_vlm_review,
)
from fraudguard.schemas import (
    AnalysisStatus,
    AuditCheck,
    CheckStatus,
    EvidenceItem,
    EvidencePackage,
    InternalPriority,
    InternalVerdict,
    PublicStatus,
    Severity,
    VLMReviewResult,
)


def _item(
    evidence_id: str = "ev-strong",
    *,
    source: str = "metadata",
    code: str = "L1_EDITOR_MARKERS",
    status: CheckStatus = CheckStatus.FOUND,
    severity: Severity = Severity.HIGH,
    bbox: tuple[int, int, int, int] | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=evidence_id,
        source=source,
        code=code,
        status=status,
        severity=severity,
        summary_fa="شاهد آزمایشی",
        bbox=bbox,
    )


def _check(
    check_name: str = "subtotal_payable",
    *,
    status: CheckStatus = CheckStatus.FOUND,
) -> AuditCheck:
    return AuditCheck(
        check_name=check_name,
        actual_value=Decimal("0") if status is CheckStatus.FOUND else Decimal("850000"),
        expected_value=Decimal("850000"),
        difference=(
            Decimal("-850000") if status is CheckStatus.FOUND else Decimal("0")
        ),
        tolerance=Decimal("4250"),
        source_fields=["extraction.payable_total"],
        status=status,
    )


def _package(
    *,
    items: list[EvidenceItem] | None = None,
    checks: list[AuditCheck] | None = None,
    missing: list[str] | None = None,
    coverage: float = 1.0,
    blurry: bool = False,
    analysis_id: str = "run-policy",
) -> EvidencePackage:
    return EvidencePackage(
        analysis_id=analysis_id,
        image_quality={"is_blurry": blurry},
        classical_evidence=list(items or []),
        audit_checks=list(checks or []),
        missing_checks=list(missing or []),
        analysis_coverage=coverage,
    )


def _review(**overrides: object) -> VLMReviewResult:
    payload: dict[str, object] = {
        "assessment": "NO_SIGNIFICANT_SIGNAL",
        "summary_fa": "شواهد بررسی شد و یافتهٔ قابل توجهی وجود ندارد.",
        "key_evidence_ids": [],
        "conflicts": [],
        "missing_evidence": [],
        "recommended_public_action": "NO_SIGNIFICANT_SIGNAL",
        "recommended_internal_priority": "LOW",
    }
    payload.update(overrides)
    return VLMReviewResult.model_validate(payload)


def _suspicious_review(
    *,
    evidence_ids: list[str] | None = None,
    assessment: str = "SUSPICIOUS",
    public_action: str = "UNDER_REVIEW",
    priority: str = "HIGH",
    conflicts: list[dict[str, object]] | None = None,
    missing_evidence: list[str] | None = None,
) -> VLMReviewResult:
    return _review(
        assessment=assessment,
        summary_fa="شواهد ناسازگاری را نشان می‌دهند.",
        key_evidence_ids=(
            ["subtotal_payable"] if evidence_ids is None else evidence_ids
        ),
        conflicts=conflicts or [],
        missing_evidence=missing_evidence or [],
        recommended_public_action=public_action,
        recommended_internal_priority=priority,
    )


def test_validate_vlm_review_accepts_consistent_clean_review() -> None:
    assert validate_vlm_review(_review(), _package()) == []


def test_validate_vlm_review_accepts_suspicious_review_citing_strong_evidence() -> None:
    package = _package(checks=[_check()])
    review = _suspicious_review(evidence_ids=["subtotal_payable"])
    assert validate_vlm_review(review, package) == []


def test_validate_vlm_review_rejects_unknown_key_and_conflict_ids() -> None:
    package = _package(checks=[_check()])
    review = _review(
        assessment="SUSPICIOUS",
        summary_fa="شواهد",
        key_evidence_ids=["ev-unknown", "subtotal_payable"],
        conflicts=[{"evidence_ids": ["ghost-id"], "description_fa": "تضاد"}],
        recommended_public_action="UNDER_REVIEW",
        recommended_internal_priority="HIGH",
    )

    errors = validate_vlm_review(review, package)

    joined = " | ".join(errors)
    assert "ev-unknown" in joined
    assert "ghost-id" in joined
    assert "ناموجود" in joined


def test_validate_vlm_review_rejects_dropped_strong_evidence_without_conflict() -> None:
    package = _package(items=[_item("ev-strong")], checks=[_check()])
    dropped = _suspicious_review(evidence_ids=["subtotal_payable"])
    errors = validate_vlm_review(dropped, package)
    assert any("یافتهٔ قوی بدون ثبت تضاد" in error for error in errors)
    assert any("ev-strong" in error for error in errors)

    with_conflict = _suspicious_review(
        evidence_ids=["subtotal_payable"],
        conflicts=[
            {"evidence_ids": ["ev-strong"], "description_fa": "تضاد ثبت‌شده"}
        ],
    )
    assert validate_vlm_review(with_conflict, package) == []


def test_validate_vlm_review_rejects_healthy_claim_with_strong_or_incomplete_data() -> None:
    strong_package = _package(checks=[_check()])
    healthy_with_evidence = _review(key_evidence_ids=["subtotal_payable"])
    errors = validate_vlm_review(healthy_with_evidence, strong_package)
    assert any("وجود شواهد قوی" in error for error in errors)

    incomplete_package = _package(missing=["typography"], coverage=0.875)
    errors = validate_vlm_review(_review(), incomplete_package)
    assert any("کفایت ناقص" in error for error in errors)


def test_validate_vlm_review_consistency_checks() -> None:
    package = _package()
    bad_priority = _review(recommended_internal_priority="HIGH")
    assert any("اولویت LOW" in error for error in validate_vlm_review(bad_priority, package))

    bad_action = _review(recommended_public_action="UNDER_REVIEW")
    assert any(
        "recommended_public_action" in error
        for error in validate_vlm_review(bad_action, package)
    )

    suspicious_healthy_action = _suspicious_review(public_action="NO_SIGNIFICANT_SIGNAL")
    assert any(
        "assessment غیر" in error
        for error in validate_vlm_review(suspicious_healthy_action, package)
    )

    suspicious_without_ids = _suspicious_review(evidence_ids=[])
    assert any(
        "حداقل یک شاهد" in error
        for error in validate_vlm_review(suspicious_without_ids, package)
    )

    blank_summary = _review(summary_fa="   ")
    assert any(
        "خلاصهٔ فارسی" in error for error in validate_vlm_review(blank_summary, package)
    )


def test_validate_vlm_review_groups_duplicate_pixel_hotspot_representations() -> None:
    package = _package(
        items=[
            _item(
                "ev-pixel-ela",
                source="pixel_ela",
                code="L2_DETECTOR_ELA",
                bbox=(10, 20, 30, 40),
            ),
            _item(
                "ev-pixel-srm",
                source="pixel_srm",
                code="L2_DETECTOR_SRM",
                bbox=(10, 20, 30, 40),
            ),
            _item(
                "ev-l2-1",
                source="pixel_ela",
                code="L2_SUSPICIOUS_REGION",
                bbox=(10, 20, 30, 40),
            ),
        ]
    )
    review = _suspicious_review(evidence_ids=["ev-pixel-ela"])
    assert validate_vlm_review(review, package) == []


def test_policy_clean_complete_with_healthy_review() -> None:
    package = _package(analysis_id="run-clean")
    review = _review()

    public, internal = evaluate_policy(package, vlm_review=review)

    assert public.status is PublicStatus.NO_SIGNIFICANT_SIGNAL
    assert public.message_fa == PUBLIC_MESSAGES_FA[PublicStatus.NO_SIGNIFICANT_SIGNAL]
    assert public.analysis_id == "run-clean"
    assert internal.verdict is InternalVerdict.NO_SIGNIFICANT_SIGNAL
    assert internal.priority is InternalPriority.LOW
    assert internal.review_required is False
    assert internal.analysis_status is AnalysisStatus.COMPLETE
    assert internal.evidence_coverage == 1.0
    assert internal.vlm_review == review
    assert internal.conflicts == []


def test_policy_blurry_without_other_evidence_requests_resubmit() -> None:
    package = _package(blurry=True)

    public, internal = evaluate_policy(package, vlm_review=_review())

    assert public.status is PublicStatus.RESUBMIT_REQUIRED
    assert internal.verdict is InternalVerdict.INCONCLUSIVE
    assert internal.review_required is True
    assert internal.priority is InternalPriority.LOW

    public_no_vlm, internal_no_vlm = evaluate_policy(package)
    assert public_no_vlm.status is PublicStatus.RESUBMIT_REQUIRED
    assert internal_no_vlm.verdict is InternalVerdict.INCONCLUSIVE
    assert internal_no_vlm.analysis_status is AnalysisStatus.PARTIAL
    assert any(c["type"] == "vlm_review_missing" for c in internal_no_vlm.conflicts)


def test_policy_blurry_with_amount_anomaly_preserves_suspicion() -> None:
    package = _package(blurry=True, checks=[_check()])
    review = _suspicious_review(evidence_ids=["subtotal_payable"])

    public, internal = evaluate_policy(package, vlm_review=review)

    assert public.status is PublicStatus.UNDER_REVIEW
    assert internal.verdict is InternalVerdict.SUSPICIOUS
    assert internal.priority is InternalPriority.MEDIUM
    assert internal.review_required is True
    assert internal.analysis_status is AnalysisStatus.COMPLETE

    public_fallback, internal_fallback = evaluate_policy(package)
    assert public_fallback.status is PublicStatus.UNDER_REVIEW
    assert internal_fallback.verdict is InternalVerdict.SUSPICIOUS
    assert internal_fallback.analysis_status is AnalysisStatus.PARTIAL


def test_policy_groups_duplicate_script_findings_and_audit_backed_l4_items() -> None:
    script_l3 = _item(
        "ev-l3-script",
        source="digit_scripts",
        code="L3_NUMERAL_SCRIPT_INCONSISTENCY",
    )
    script_l4 = _item(
        "ev-l4-script",
        source="audit",
        code="L4_NUMERAL_SCRIPT_MISMATCH",
    )
    l4_total = EvidenceItem(
        evidence_id="ev-l4-total",
        source="audit",
        code="L4_TOTAL_MISMATCH",
        status=CheckStatus.FOUND,
        severity=Severity.HIGH,
        summary_fa="ناسازگاری جمع",
        raw_metrics={"source": "extraction.subtotal_split"},
    )
    script_package = _package(items=[script_l3, script_l4])
    review_scripts_only = _suspicious_review(evidence_ids=["ev-l3-script"])
    assert validate_vlm_review(review_scripts_only, script_package) == []
    _, single_script = evaluate_policy(script_package, vlm_review=review_scripts_only)
    assert single_script.verdict is InternalVerdict.SUSPICIOUS

    audit_package = _package(
        items=[l4_total],
        checks=[_check("subtotal_split")],
    )
    review_audit_only = _suspicious_review(evidence_ids=["subtotal_split"])
    assert validate_vlm_review(review_audit_only, audit_package) == []
    _, single_audit = evaluate_policy(audit_package, vlm_review=review_audit_only)
    assert single_audit.verdict is InternalVerdict.SUSPICIOUS

    combined_package = _package(
        items=[script_l3, script_l4, l4_total],
        checks=[_check("subtotal_split")],
    )
    _, two_groups = evaluate_policy(combined_package, vlm_review=_suspicious_review(
        evidence_ids=["ev-l3-script", "subtotal_split"]
    ))
    assert two_groups.verdict is InternalVerdict.HIGH_SUSPICION

    missing_script = validate_vlm_review(
        _suspicious_review(evidence_ids=["subtotal_split"]),
        _package(items=[script_l3], checks=[_check("subtotal_split")]),
    )
    assert any("ev-l3-script" in error for error in missing_script)


def test_policy_multiple_independent_strong_evidence_yields_high_suspicion() -> None:
    package = _package(items=[_item("ev-strong")], checks=[_check()])
    review = _suspicious_review(
        evidence_ids=["subtotal_payable", "ev-strong"],
        assessment="HIGH_SUSPICION",
        priority="HIGH",
    )

    public, internal = evaluate_policy(package, vlm_review=review)

    assert public.status is PublicStatus.UNDER_REVIEW
    assert internal.verdict is InternalVerdict.HIGH_SUSPICION
    assert internal.priority is InternalPriority.HIGH
    assert internal.review_required is True
    assert internal.analysis_status is AnalysisStatus.COMPLETE

    critical_review = _suspicious_review(
        evidence_ids=["subtotal_payable", "ev-strong"],
        assessment="HIGH_SUSPICION",
        priority="CRITICAL",
    )
    _, internal_critical = evaluate_policy(package, vlm_review=critical_review)
    assert internal_critical.verdict is InternalVerdict.HIGH_SUSPICION
    assert internal_critical.priority is InternalPriority.CRITICAL


def test_policy_single_strong_evidence_caps_priority_and_records_conflict() -> None:
    package = _package(checks=[_check()])
    review = _suspicious_review(
        evidence_ids=["subtotal_payable"],
        assessment="HIGH_SUSPICION",
        priority="CRITICAL",
    )

    public, internal = evaluate_policy(package, vlm_review=review)

    assert public.status is PublicStatus.UNDER_REVIEW
    assert internal.verdict is InternalVerdict.SUSPICIOUS
    assert internal.priority is InternalPriority.MEDIUM
    assert internal.priority is not InternalPriority.CRITICAL
    assert any(c["type"] == "vlm_assessment_capped" for c in internal.conflicts)


def test_policy_weak_evidence_alone_never_critical() -> None:
    weak_item = _item(
        "ev-weak",
        source="metadata",
        code="L1_METADATA_MISSING",
        severity=Severity.MEDIUM,
    )
    package = _package(items=[weak_item])
    review = _suspicious_review(
        evidence_ids=["ev-weak"], priority="CRITICAL", public_action="UNDER_REVIEW"
    )

    public, internal = evaluate_policy(package, vlm_review=review)

    assert public.status is PublicStatus.UNDER_REVIEW
    assert internal.verdict is InternalVerdict.SUSPICIOUS
    assert internal.priority is InternalPriority.MEDIUM
    assert internal.priority is not InternalPriority.CRITICAL
    assert internal.review_required is True
    assert any(
        c["type"] == "vlm_suspicion_without_strong_evidence"
        for c in internal.conflicts
    )


def test_policy_vlm_failure_with_classical_suspicion_is_partial_suspicious() -> None:
    package = _package(checks=[_check()])

    public, internal = evaluate_policy(package, vlm_review_errors=("timeout",))

    assert public.status is PublicStatus.UNDER_REVIEW
    assert internal.verdict is InternalVerdict.SUSPICIOUS
    assert internal.priority is InternalPriority.MEDIUM
    assert internal.analysis_status is AnalysisStatus.PARTIAL
    assert internal.review_required is True
    assert internal.vlm_review is None
    missing_conflict = next(
        c for c in internal.conflicts if c["type"] == "vlm_review_missing"
    )
    assert "timeout" in missing_conflict["detail"]


def test_policy_vlm_failure_without_suspicion_never_declares_healthy() -> None:
    package = _package()

    public, internal = evaluate_policy(package)

    assert public.status is PublicStatus.TEMPORARILY_UNAVAILABLE
    assert public.status is not PublicStatus.NO_SIGNIFICANT_SIGNAL
    assert internal.verdict is InternalVerdict.INCONCLUSIVE
    assert internal.priority is InternalPriority.LOW
    assert internal.analysis_status is AnalysisStatus.PARTIAL
    assert internal.review_required is True
    assert any(c["type"] == "vlm_review_missing" for c in internal.conflicts)


def test_policy_complete_failure_yields_temporarily_unavailable_and_analysis_failed() -> None:
    package = _package(
        missing=[
            "layer0_quality",
            "layer1_metadata",
            "layer2_pixel",
            "extraction",
            "math_audit",
            "date_audit",
        ],
        coverage=0.0,
        analysis_id="run-fail",
    )

    public, internal = evaluate_policy(package)

    assert public.status is PublicStatus.TEMPORARILY_UNAVAILABLE
    assert public.analysis_id == "run-fail"
    assert internal.verdict is InternalVerdict.ANALYSIS_FAILED
    assert internal.analysis_status is AnalysisStatus.FAILED
    assert internal.priority is InternalPriority.LOW
    assert internal.review_required is True
    failure = next(c for c in internal.conflicts if c["type"] == "analysis_failure")
    assert failure["missing_checks"] == package.missing_checks


def test_policy_insufficient_essential_missing_marks_insufficient() -> None:
    package = _package(
        missing=["extraction", "math_audit"],
        coverage=0.6667,
    )

    public, internal = evaluate_policy(
        package,
        vlm_review=_review(
            assessment="INCONCLUSIVE",
            summary_fa="داده کافی نیست.",
            recommended_public_action="RESUBMIT_REQUIRED",
            recommended_internal_priority="LOW",
        ),
    )

    assert internal.analysis_status is AnalysisStatus.INSUFFICIENT
    assert internal.verdict is InternalVerdict.INCONCLUSIVE
    assert public.status is PublicStatus.RESUBMIT_REQUIRED


def test_policy_incomplete_analysis_cannot_claim_healthy_even_with_healthy_vlm() -> None:
    package = _package(missing=["typography"], coverage=0.875)

    public, internal = evaluate_policy(package, vlm_review=_review())

    assert public.status is PublicStatus.TEMPORARILY_UNAVAILABLE
    assert internal.verdict is InternalVerdict.INCONCLUSIVE
    assert internal.analysis_status is AnalysisStatus.PARTIAL
    assert any(
        c["type"] == "vlm_health_claim_with_incomplete_analysis"
        for c in internal.conflicts
    )


def test_policy_vlm_contradiction_with_strong_evidence_preserves_suspicion() -> None:
    package = _package(checks=[_check()])
    review = _review(key_evidence_ids=["subtotal_payable"])

    public, internal = evaluate_policy(package, vlm_review=review)

    assert public.status is PublicStatus.UNDER_REVIEW
    assert internal.verdict is InternalVerdict.SUSPICIOUS
    assert internal.vlm_review == review
    mismatch = next(
        c for c in internal.conflicts if c["type"] == "assessment_evidence_mismatch"
    )
    assert mismatch["evidence_ids"] == ["subtotal_payable"]


def test_policy_preserves_vlm_conflicts_and_evidence_metadata() -> None:
    package = _package(
        missing=["typography"],
        coverage=0.875,
        checks=[_check()],
    )
    review = _suspicious_review(
        evidence_ids=["subtotal_payable"],
        conflicts=[
            {"evidence_ids": ["subtotal_payable"], "description_fa": "تضاد مهم"}
        ],
        missing_evidence=["typography"],
        priority="HIGH",
    )

    _, internal = evaluate_policy(package, vlm_review=review)

    assert any(c.get("description_fa") == "تضاد مهم" for c in internal.conflicts)
    assert internal.vlm_review is not None
    assert internal.vlm_review.missing_evidence == ["typography"]
    assert internal.evidence_coverage == 0.875
    assert internal.analysis_status is AnalysisStatus.PARTIAL
    assert internal.verdict is InternalVerdict.SUSPICIOUS


@pytest.mark.parametrize("status", list(PublicStatus))
def test_policy_public_messages_are_fixed_safe_templates(
    status: PublicStatus,
) -> None:
    message = PUBLIC_MESSAGES_FA[status]
    assert message
    for forbidden in ("آستانه", "Prompt", "prompt", "امتیاز", "pixel", "۸۵۰"):
        assert forbidden not in message
    assert not any(char.isdigit() for char in message)
