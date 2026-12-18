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
    VLM_A_LINEAGE_ID,
    AnalysisStatus,
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    EvidencePackage,
    InternalPriority,
    InternalResult,
    InternalVerdict,
    PublicResult,
    PublicStatus,
    ReviewAssessment,
    Severity,
    VerificationStatus,
    VLMReviewResult,
)

POLICY_VERSION = "policy-v2"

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
_STRONG_EVIDENCE_KINDS = frozenset(
    {
        EvidenceKind.CLASSICAL_IMAGE,
        EvidenceKind.FILE_METADATA,
        EvidenceKind.DETERMINISTIC_AUDIT,
        EvidenceKind.ARCHIVE_MATCH,
    }
)
_STRONG_VERIFICATION = frozenset(
    {VerificationStatus.CONFIRMED, VerificationStatus.NOT_REQUIRED}
)


def _valid_evidence_ids(package: EvidencePackage) -> set[str]:
    ids = {item.evidence_id for item in package.classical_evidence}
    ids.update(check.check_name for check in package.audit_checks)
    return ids


def _is_strong_item(item: EvidenceItem) -> bool:
    """Severity alone is never enough; origin, status and verification matter."""
    return (
        item.status is CheckStatus.FOUND
        and item.severity in _STRONG_SEVERITIES
        and item.applicable
        and item.evidence_kind in _STRONG_EVIDENCE_KINDS
        and item.verification_status in _STRONG_VERIFICATION
    )


def _strong_evidence_groups(package: EvidencePackage) -> dict[str, list[str]]:
    """Group strong deterministic evidence into independent signal units.

    Items sharing a ``lineage_id`` (e.g. VLM-A visual observations and the
    layer-4 audits derived from the same extraction) or an
    ``independence_group`` (e.g. multiple representations of one pixel hotspot)
    are merged; they never count as independent evidence groups. Audit checks
    belong to the VLM-A extraction lineage, so derived money/date checks cannot
    be double-counted as independent findings either. VLM evidence kinds and
    unverified/contradicted/error/not-applicable items never enter strong groups.
    """
    nodes: list[tuple[str, str, str, tuple[int, int, int, int] | None, EvidenceKind]] = []
    for item in package.classical_evidence:
        if _is_strong_item(item):
            nodes.append(
                (
                    item.evidence_id,
                    item.lineage_id,
                    item.independence_group,
                    item.bbox,
                    item.evidence_kind,
                )
            )
    for check in package.audit_checks:
        if check.status is CheckStatus.FOUND:
            nodes.append(
                (
                    check.check_name,
                    VLM_A_LINEAGE_ID,
                    VLM_A_LINEAGE_ID,
                    None,
                    EvidenceKind.DETERMINISTIC_AUDIT,
                )
            )
    if not nodes:
        return {}

    parents = list(range(len(nodes)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    seen: dict[tuple[str, str], int] = {}
    for index, (_, lineage_id, independence_group, bbox, kind) in enumerate(nodes):
        keys = [
            ("lineage", lineage_id),
            ("independence", independence_group),
        ]
        if kind is EvidenceKind.CLASSICAL_IMAGE and bbox is not None:
            keys.append(("pixel_bbox", str(bbox)))
        for key in keys:
            existing = seen.get(key)
            if existing is None:
                seen[key] = index
            else:
                union(index, existing)

    grouped: dict[int, list[str]] = {}
    for index, node in enumerate(nodes):
        grouped.setdefault(find(index), []).append(node[0])
    return {f"group:{root}": ids for root, ids in grouped.items()}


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
