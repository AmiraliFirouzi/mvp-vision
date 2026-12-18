"""Pure policy engine and VLM-B output validation (zero-training plan §8.4/§11).

The policy engine converts the ``EvidencePackage`` (classical evidence, audit
checks, coverage, missing checks) and the validated VLM-B review into two
independent results: a user-facing :class:`PublicResult` with a fixed, safe
message and an :class:`InternalResult` for the review team. It performs no I/O
and never trusts VLM-B with deterministic values or public message text.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fraudguard.schemas import (
    AnalysisStatus,
    CheckStatus,
    EvidencePackage,
    InternalPriority,
    InternalResult,
    InternalVerdict,
    PublicResult,
    PublicStatus,
    ReviewAssessment,
    Severity,
    VLMReviewResult,
)

POLICY_VERSION = "policy-v1"

PUBLIC_MESSAGES_FA: dict[PublicStatus, str] = {
    PublicStatus.RESUBMIT_REQUIRED: (
        "تصویر ارسالی برای تحلیل قابل اعتماد کافی نیست؛ لطفاً تصویر واضح‌تری از سند ارسال کنید."
    ),
    PublicStatus.UNDER_REVIEW: (
        "سند شما دریافت شد و برای بررسی بیشتر ثبت گردید."
    ),
    PublicStatus.NO_SIGNIFICANT_SIGNAL: (
        "در بررسی فعلی نشانهٔ قابل توجهی مشاهده نشد."
    ),
    PublicStatus.TEMPORARILY_UNAVAILABLE: (
        "در حال حاضر امکان تحلیل کامل سند وجود ندارد؛ لطفاً کمی بعد دوباره تلاش کنید "
        "یا سند را مجدداً ارسال کنید."
    ),
}

_STRONG_SEVERITIES = (Severity.HIGH, Severity.CRITICAL)
_ESSENTIAL_CHECKS = frozenset({"extraction", "math_audit"})
_SHARED_EVIDENCE_GROUPS = {
    "L3_NUMERAL_SCRIPT_INCONSISTENCY": "numeral_script",
    "L4_NUMERAL_SCRIPT_MISMATCH": "numeral_script",
}



def _valid_evidence_ids(package: EvidencePackage) -> set[str]:
    ids = {item.evidence_id for item in package.classical_evidence}
    ids.update(check.check_name for check in package.audit_checks)
    return ids


def _audit_group_key(
    item: Any, found_audit_checks: set[str]
) -> str | None:
    """Map a layer-4 finding item to its backing audit check group when possible."""
    if item.code == "L4_CLAIM_TOTAL_MISMATCH":
        if "claim_document" in found_audit_checks:
            return "audit:claim_document"
        return None
    if item.code == "L4_TOTAL_MISMATCH":
        source = item.raw_metrics.get("source")
        if source == "extraction.subtotal_split":
            candidates = ("subtotal_split",)
        elif source == "extraction.payable_total":
            candidates = ("subtotal_payable", "split_payable", "items_total")
        elif source == "extraction.subtotal":
            candidates = ("items_subtotal", "items_total")
        else:
            candidates = (
                "claim_document",
                "subtotal_split",
                "subtotal_payable",
                "split_payable",
                "items_subtotal",
                "items_total",
            )
        for candidate in candidates:
            if candidate in found_audit_checks:
                return f"audit:{candidate}"
        return None
    if item.code == "L4_LINE_TOTAL_MISMATCH":
        for prefix in ("item_line_total", "item_shares_total"):
            matches = sorted(
                name for name in found_audit_checks if name.startswith(prefix)
            )
            if matches:
                return f"audit:{matches[0]}"
        return None
    return None


def _strong_evidence_groups(package: EvidencePackage) -> dict[str, list[str]]:
    """Group strong deterministic evidence into independent signal units.

    Multiple representations of the same pixel hotspot (detector scores, layer-2
    finding) share one ``bbox`` group so repeating one signal is not counted as
    multiple independent pieces of evidence. Layer-4 findings that mirror an
    audit check, and the two numeral-script findings from layers 3/4, share the
    same group instead of double-counting one issue. Each independent found audit
    check remains its own group.
    """
    groups: dict[str, list[str]] = {}
    found_audit_checks = {
        check.check_name
        for check in package.audit_checks
        if check.status is CheckStatus.FOUND
    }
    for item in package.classical_evidence:
        if (
            item.status is CheckStatus.FOUND
            and item.severity in _STRONG_SEVERITIES
        ):
            shared = _SHARED_EVIDENCE_GROUPS.get(item.code)
            audit_key = _audit_group_key(item, found_audit_checks)
            if shared is not None:
                key = f"shared:{shared}"
            elif audit_key is not None:
                key = audit_key
            elif item.source.startswith("pixel"):
                key = f"pixel:{item.bbox}" if item.bbox is not None else f"pixel:{item.evidence_id}"
            else:
                key = f"classical:{item.evidence_id}"
            groups.setdefault(key, []).append(item.evidence_id)
    for check in package.audit_checks:
        if check.status is CheckStatus.FOUND:
            groups.setdefault(f"audit:{check.check_name}", []).append(check.check_name)
    return groups


def validate_vlm_review(review: VLMReviewResult, package: EvidencePackage) -> list[str]:
    """Return policy violations of a VLM-B review (empty list when valid)."""
    errors: list[str] = []
    valid_ids = _valid_evidence_ids(package)
    strong_groups = _strong_evidence_groups(package)

    if not review.summary_fa.strip():
        errors.append("خلاصهٔ فارسی VLM-B خالی است")

    unknown_key = sorted(
        {eid for eid in review.key_evidence_ids if eid not in valid_ids}
    )
    if unknown_key:
        errors.append(
            "شناسهٔ شاهد ناموجود در بسته در key_evidence_ids: " + ", ".join(unknown_key)
        )

    conflict_ids: list[str] = []
    for conflict in review.conflicts:
        raw_ids = conflict.get("evidence_ids")
        if isinstance(raw_ids, list):
            conflict_ids.extend(eid for eid in raw_ids if isinstance(eid, str))
    unknown_conflict = sorted({eid for eid in conflict_ids if eid not in valid_ids})
    if unknown_conflict:
        errors.append(
            "شناسهٔ شاهد ناموجود در بسته در conflicts: " + ", ".join(unknown_conflict)
        )

    accounted = set(review.key_evidence_ids) | set(conflict_ids)
    dropped = [
        ids[0]
        for key, ids in strong_groups.items()
        if not any(eid in accounted for eid in ids)
    ]
    if dropped:
        errors.append(
            "یافتهٔ قوی بدون ثبت تضاد حذف شده است: " + ", ".join(sorted(dropped))
        )

    if strong_groups and review.assessment is ReviewAssessment.NO_SIGNIFICANT_SIGNAL:
        errors.append(
            "assessment=NO_SIGNIFICANT_SIGNAL با وجود شواهد قوی ناسازگار است"
        )
    if review.assessment is ReviewAssessment.NO_SIGNIFICANT_SIGNAL:
        if package.missing_checks or package.analysis_coverage < 1.0:
            errors.append(
                "assessment=NO_SIGNIFICANT_SIGNAL با کفایت ناقص داده ناسازگار است"
            )
        if review.recommended_internal_priority is not InternalPriority.LOW:
            errors.append(
                "assessment=NO_SIGNIFICANT_SIGNAL باید اولویت LOW داشته باشد"
            )
        if review.recommended_public_action is not PublicStatus.NO_SIGNIFICANT_SIGNAL:
            errors.append(
                "assessment=NO_SIGNIFICANT_SIGNAL باید "
                "recommended_public_action=NO_SIGNIFICANT_SIGNAL داشته باشد"
            )
    elif review.recommended_public_action is PublicStatus.NO_SIGNIFICANT_SIGNAL:
        errors.append(
            "recommended_public_action=NO_SIGNIFICANT_SIGNAL با assessment غیر "
            "NO_SIGNIFICANT_SIGNAL ناسازگار است"
        )
    if (
        review.assessment
        in (ReviewAssessment.SUSPICIOUS, ReviewAssessment.HIGH_SUSPICION)
        and not review.key_evidence_ids
    ):
        errors.append(
            "assessment مشکوک باید حداقل یک شاهد در key_evidence_ids ذکر کند"
        )
    return errors


def evaluate_policy(
    package: EvidencePackage,
    *,
    vlm_review: VLMReviewResult | None = None,
    vlm_review_errors: Sequence[str] = (),
) -> tuple[PublicResult, InternalResult]:
    """Apply fallback/policy rules and produce ``(PublicResult, InternalResult)``."""
    conflicts: list[dict[str, Any]] = []
    if vlm_review is not None:
        conflicts.extend(dict(item) for item in vlm_review.conflicts)

    strong_groups = _strong_evidence_groups(package)
    strong_count = len(strong_groups)
    strong_ids = [ids[0] for ids in strong_groups.values()]
    missing = list(package.missing_checks)
    coverage = float(package.analysis_coverage)
    is_blurry = bool(package.image_quality.get("is_blurry", False))
    classical_complete = not missing and coverage >= 1.0

    essential_missing = bool(_ESSENTIAL_CHECKS.intersection(missing))
    if coverage <= 0.0:
        analysis_status = AnalysisStatus.FAILED
    elif essential_missing:
        analysis_status = AnalysisStatus.INSUFFICIENT
    elif classical_complete and vlm_review is not None:
        analysis_status = AnalysisStatus.COMPLETE
    else:
        analysis_status = AnalysisStatus.PARTIAL

    if vlm_review is None:
        detail = "; ".join(vlm_review_errors) if vlm_review_errors else "vlm_review_unavailable"
        conflicts.append({"type": "vlm_review_missing", "detail": detail})
    else:
        if (
            strong_groups
            and vlm_review.assessment is ReviewAssessment.NO_SIGNIFICANT_SIGNAL
        ):
            conflicts.append(
                {
                    "type": "assessment_evidence_mismatch",
                    "detail": (
                        "VLM-B recommended NO_SIGNIFICANT_SIGNAL despite strong "
                        "deterministic evidence"
                    ),
                    "evidence_ids": list(strong_ids),
                }
            )
        if vlm_review.assessment is ReviewAssessment.NO_SIGNIFICANT_SIGNAL and (
            missing or coverage < 1.0
        ):
            conflicts.append(
                {
                    "type": "vlm_health_claim_with_incomplete_analysis",
                    "detail": (
                        "VLM-B claimed NO_SIGNIFICANT_SIGNAL while analysis coverage "
                        "is incomplete"
                    ),
                    "analysis_status": analysis_status.value,
                    "missing_checks": missing,
                }
            )
        if not strong_groups and vlm_review.assessment in (
            ReviewAssessment.SUSPICIOUS,
            ReviewAssessment.HIGH_SUSPICION,
        ):
            conflicts.append(
                {
                    "type": "vlm_suspicion_without_strong_evidence",
                    "detail": (
                        "VLM-B assessment is suspicious while the package has no "
                        "strong deterministic evidence"
                    ),
                    "evidence_ids": list(vlm_review.key_evidence_ids),
                }
            )
        cited = set(vlm_review.key_evidence_ids) | {
            eid
            for conflict in vlm_review.conflicts
            for eid in conflict.get("evidence_ids", [])
            if isinstance(eid, str)
        }
        unaddressed = [
            ids[0]
            for ids in strong_groups.values()
            if not any(eid in cited for eid in ids)
        ]
        if unaddressed:
            conflicts.append(
                {
                    "type": "strong_evidence_unaddressed",
                    "detail": "VLM-B review did not cite or record a conflict for strong evidence",
                    "evidence_ids": sorted(unaddressed),
                }
            )

    if analysis_status is AnalysisStatus.FAILED:
        verdict = InternalVerdict.ANALYSIS_FAILED
        public_status = PublicStatus.TEMPORARILY_UNAVAILABLE
        priority = InternalPriority.LOW
        conflicts.append({"type": "analysis_failure", "missing_checks": missing})
    elif is_blurry and not strong_groups:
        verdict = InternalVerdict.INCONCLUSIVE
        public_status = PublicStatus.RESUBMIT_REQUIRED
        priority = InternalPriority.LOW
    elif strong_groups:
        verdict = (
            InternalVerdict.HIGH_SUSPICION
            if strong_count >= 2
            else InternalVerdict.SUSPICIOUS
        )
        public_status = PublicStatus.UNDER_REVIEW
        if verdict is InternalVerdict.HIGH_SUSPICION:
            priority = InternalPriority.HIGH
            if (
                vlm_review is not None
                and vlm_review.recommended_internal_priority is InternalPriority.CRITICAL
                and strong_count >= 2
            ):
                priority = InternalPriority.CRITICAL
        else:
            priority = InternalPriority.MEDIUM
            if (
                vlm_review is not None
                and vlm_review.assessment is ReviewAssessment.HIGH_SUSPICION
            ):
                conflicts.append(
                    {
                        "type": "vlm_assessment_capped",
                        "detail": "Policy kept SUSPICIOUS for a single strong evidence group",
                        "vlm_assessment": vlm_review.assessment.value,
                        "policy_verdict": verdict.value,
                    }
                )
    elif vlm_review is not None and vlm_review.assessment in (
        ReviewAssessment.SUSPICIOUS,
        ReviewAssessment.HIGH_SUSPICION,
    ):
        verdict = InternalVerdict.SUSPICIOUS
        public_status = PublicStatus.UNDER_REVIEW
        priority = InternalPriority.MEDIUM
    elif (
        vlm_review is not None
        and vlm_review.assessment is ReviewAssessment.NO_SIGNIFICANT_SIGNAL
        and analysis_status is AnalysisStatus.COMPLETE
        and not is_blurry
    ):
        verdict = InternalVerdict.NO_SIGNIFICANT_SIGNAL
        public_status = PublicStatus.NO_SIGNIFICANT_SIGNAL
        priority = InternalPriority.LOW
    elif (
        vlm_review is not None
        and vlm_review.assessment is ReviewAssessment.INCONCLUSIVE
    ):
        verdict = InternalVerdict.INCONCLUSIVE
        priority = InternalPriority.LOW
        public_status = vlm_review.recommended_public_action
        if public_status is PublicStatus.NO_SIGNIFICANT_SIGNAL:
            public_status = PublicStatus.UNDER_REVIEW
        if is_blurry:
            public_status = PublicStatus.RESUBMIT_REQUIRED
    else:
        verdict = InternalVerdict.INCONCLUSIVE
        priority = InternalPriority.LOW
        public_status = (
            PublicStatus.RESUBMIT_REQUIRED
            if is_blurry
            else PublicStatus.TEMPORARILY_UNAVAILABLE
        )

    if (
        verdict is InternalVerdict.NO_SIGNIFICANT_SIGNAL
        and analysis_status is not AnalysisStatus.COMPLETE
    ):
        verdict = InternalVerdict.INCONCLUSIVE
        public_status = PublicStatus.TEMPORARILY_UNAVAILABLE
        priority = InternalPriority.LOW
        conflicts.append(
            {
                "type": "incomplete_analysis_prevents_health_claim",
                "analysis_status": analysis_status.value,
            }
        )

    public = PublicResult(
        status=public_status,
        message_fa=PUBLIC_MESSAGES_FA[public_status],
        analysis_id=package.analysis_id,
    )
    internal = InternalResult(
        verdict=verdict,
        priority=priority,
        review_required=verdict is not InternalVerdict.NO_SIGNIFICANT_SIGNAL,
        analysis_status=analysis_status,
        evidence_coverage=round(coverage, 4),
        conflicts=conflicts,
        vlm_review=vlm_review,
    )
    return public, internal
