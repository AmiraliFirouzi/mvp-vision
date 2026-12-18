"""Pure conservative policy for the classical (VLM-free) edition.

No I/O and no VLM/content state. Strong evidence comes only from applicable,
FOUND, HIGH/CRITICAL classical evidence of deterministic kinds with
CONFIRMED/NOT_REQUIRED verification; medium/uncalibrated candidates never
escalate. Evidence sharing lineage, independence group or pixel bbox is merged
so it is never double-counted. Without strong evidence the result never claims
the document is healthy: content/human review is always required because
content is never read in this edition.
"""

from __future__ import annotations

from fraudguard.offline_schemas import (
    OfflineAnalysisStatus,
    OfflineEvidencePackage,
    OfflineInternalResult,
    OfflinePriority,
    OfflinePublicResult,
    OfflinePublicStatus,
    OfflineVerdict,
)
from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Severity,
    VerificationStatus,
)

POLICY_VERSION = "offline-policy-v1"
OFFLINE_SUGGESTED_ACTION_FA = (
    "شواهد کلاسیک فقط غربالگری اولیه‌اند؛ بررسی محتوایی و انسانی سند در این نسخه "
    "انجام نشده و الزامی است."
)

OFFLINE_PUBLIC_MESSAGES_FA: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: (
        "سند دریافت شد و در حال بررسی کارشناس است؛ محتوای سند در این نسخه بررسی "
        "نشده است."
    ),
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: (
        "سند دریافت شد و در حال بررسی است؛ محتوای سند در این نسخه بررسی نشده و "
        "بررسی محتوایی/انسانی الزامی است."
    ),
    OfflinePublicStatus.RESUBMIT_REQUIRED: (
        "تصویر ارسالی برای غربالگری کلاسیک کافی نیست؛ لطفاً تصویر واضح‌تری از سند "
        "ارسال کنید. محتوای سند در این نسخه بررسی نشده است."
    ),
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: (
        "در حال حاضر امکان غربالگری کلاسیک سند وجود ندارد؛ لطفاً کمی بعد دوباره "
        "تلاش کنید. محتوای سند در این نسخه بررسی نشده است."
    ),
}

_ESSENTIAL_CHECKS: tuple[str, ...] = (
    "layer0_quality",
    "layer1_metadata",
    "layer2_pixel",
)
_STRONG_SEVERITIES = (Severity.HIGH, Severity.CRITICAL)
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
_UNAVAILABLE_CHECK_STATUSES = (CheckStatus.ERROR, CheckStatus.SKIPPED)


def is_auxiliary_offline_evidence(item: EvidenceItem) -> bool:
    """Return True for uncalibrated auxiliary detector diagnostics."""
    return bool(item.raw_metrics.get("auxiliary", False))


def is_strong_offline_evidence(item: EvidenceItem) -> bool:
    """Severity alone is never enough; origin, status and verification matter."""
    return (
        item.status is CheckStatus.FOUND
        and item.severity in _STRONG_SEVERITIES
        and item.applicable
        and item.evidence_kind in _STRONG_EVIDENCE_KINDS
        and item.verification_status in _STRONG_VERIFICATION
        and not is_auxiliary_offline_evidence(item)
    )


def strong_evidence_groups(package: OfflineEvidencePackage) -> dict[str, list[str]]:
    """Group strong classical evidence into independent signal units."""
    nodes: list[
        tuple[str, str, str, tuple[int, int, int, int] | None, EvidenceKind]
    ] = [
        (
            item.evidence_id,
            item.lineage_id,
            item.independence_group,
            item.bbox,
            item.evidence_kind,
        )
        for item in package.classical_evidence
        if is_strong_offline_evidence(item)
    ]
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
    for index, (_eid, lineage_id, independence_group, bbox, kind) in enumerate(nodes):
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


def _offline_analysis_status(package: OfflineEvidencePackage) -> OfflineAnalysisStatus:
    statuses = package.check_statuses
    if not statuses:
        return OfflineAnalysisStatus.FAILED
    essential_completed = [
        name
        for name in _ESSENTIAL_CHECKS
        if statuses.get(name) not in (None, *_UNAVAILABLE_CHECK_STATUSES)
    ]
    if not essential_completed:
        return OfflineAnalysisStatus.FAILED
    if len(essential_completed) < len(_ESSENTIAL_CHECKS):
        return OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT
    nonessential_missing = any(
        status in _UNAVAILABLE_CHECK_STATUSES
        for name, status in statuses.items()
        if name not in _ESSENTIAL_CHECKS
    ) or any(
        name not in _ESSENTIAL_CHECKS for name in package.missing_checks
    )
    if nonessential_missing:
        return OfflineAnalysisStatus.CLASSICAL_PARTIAL
    return OfflineAnalysisStatus.CLASSICAL_COMPLETE


def evaluate_offline_policy(
    package: OfflineEvidencePackage,
    *,
    is_blurry: bool,
) -> tuple[OfflinePublicResult, OfflineInternalResult]:
    """Apply conservative classical policy and return public/internal results."""
    groups = strong_evidence_groups(package)
    strong_count = len(groups)
    strong_ids = {eid for ids in groups.values() for eid in ids}
    weak_evidence_ids: list[str] = []
    auxiliary_evidence_ids: list[str] = []
    for item in package.classical_evidence:
        if item.status is not CheckStatus.FOUND or item.evidence_id in strong_ids:
            continue
        if is_auxiliary_offline_evidence(item):
            auxiliary_evidence_ids.append(item.evidence_id)
        else:
            weak_evidence_ids.append(item.evidence_id)
    status = _offline_analysis_status(package)
    coverage = round(float(package.classical_coverage), 4)
    notes: list[str] = ["content_not_checked"]

    if status is OfflineAnalysisStatus.FAILED:
        verdict = OfflineVerdict.ANALYSIS_FAILED
        public_status = OfflinePublicStatus.TEMPORARILY_UNAVAILABLE
        priority = OfflinePriority.LOW
        notes.append("analysis_failed")
    elif is_blurry and not groups:
        verdict = OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT
        public_status = OfflinePublicStatus.RESUBMIT_REQUIRED
        priority = OfflinePriority.LOW
        notes.append("blurry_without_strong_evidence")
    elif groups:
        if strong_count >= 2:
            verdict = OfflineVerdict.CLASSICAL_HIGH_SUSPICION
            priority = OfflinePriority.HIGH
        else:
            verdict = OfflineVerdict.CLASSICAL_SUSPICION
            priority = OfflinePriority.MEDIUM
        public_status = OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED
        if weak_evidence_ids:
            notes.append("weak_candidates_do_not_escalate")
    else:
        verdict = OfflineVerdict.CONTENT_REVIEW_REQUIRED
        public_status = OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
        priority = OfflinePriority.MEDIUM if weak_evidence_ids else OfflinePriority.LOW
        if weak_evidence_ids:
            notes.append("weak_candidates_do_not_escalate")

    if auxiliary_evidence_ids:
        notes.append("auxiliary_candidates_do_not_escalate")
    if status in (
        OfflineAnalysisStatus.CLASSICAL_PARTIAL,
        OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT,
    ):
        notes.append("layer_checks_incomplete")

    public = OfflinePublicResult(
        status=public_status,
        message_fa=OFFLINE_PUBLIC_MESSAGES_FA[public_status],
        analysis_id=package.analysis_id,
    )
    internal = OfflineInternalResult(
        verdict=verdict,
        priority=priority,
        review_required=True,
        analysis_status=status,
        classical_coverage=coverage,
        content_checked=False,
        strong_evidence_groups=[list(ids) for ids in groups.values()],
        weak_evidence_ids=weak_evidence_ids,
        auxiliary_evidence_ids=auxiliary_evidence_ids,
        notes=notes,
        suggested_action_fa=OFFLINE_SUGGESTED_ACTION_FA,
    )
    return public, internal
