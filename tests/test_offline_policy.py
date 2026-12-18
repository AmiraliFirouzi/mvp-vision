"""Tests for the standalone offline settings/contract/policy (ADR-095)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_policy import (
    OFFLINE_PUBLIC_MESSAGES_FA,
    POLICY_VERSION,
    evaluate_offline_policy,
    is_strong_offline_evidence,
    strong_evidence_groups,
)
from fraudguard.offline_schemas import (
    OfflineAnalysisStatus,
    OfflineEvidencePackage,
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

_FORBIDDEN_HEALTHY_CLAIMS = ("سالم است", "بدون نشانه تقلب", "تأیید سالم", "NO_SIGNIFICANT_SIGNAL")
_PASSED_STATUSES = {
    "layer0_quality": CheckStatus.PASSED,
    "layer1_metadata": CheckStatus.PASSED,
    "layer2_pixel": CheckStatus.PASSED,
    "line_consistency": CheckStatus.PASSED,
}


def _evidence(
    evidence_id: str = "ev-1",
    *,
    code: str = "L1_EDITOR_MARKERS",
    severity: Severity = Severity.HIGH,
    status: CheckStatus = CheckStatus.FOUND,
    kind: EvidenceKind = EvidenceKind.FILE_METADATA,
    verification: VerificationStatus = VerificationStatus.NOT_REQUIRED,
    lineage: str = "metadata:file",
    group: str = "metadata:file",
    bbox: tuple[int, int, int, int] | None = None,
    applicable: bool = True,
    raw_metrics: dict[str, object] | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=evidence_id,
        source="metadata" if kind is EvidenceKind.FILE_METADATA else "pixel",
        code=code,
        status=status,
        severity=severity,
        summary_fa="شاهد آزمایشی",
        raw_metrics=dict(raw_metrics or {}),
        bbox=bbox,
        applicable=applicable,
        applicability_reason_fa=None if applicable else "دلیل آزمایشی",
        evidence_kind=kind,
        lineage_id=lineage,
        independence_group=group,
        verification_status=verification,
    )


def _package(
    evidence: list[EvidenceItem],
    *,
    statuses: dict[str, CheckStatus] | None = None,
    missing: list[str] | None = None,
    coverage: float = 1.0,
) -> OfflineEvidencePackage:
    return OfflineEvidencePackage(
        analysis_id="off-1",
        classical_evidence=evidence,
        check_statuses=statuses if statuses is not None else dict(_PASSED_STATUSES),
        missing_checks=list(missing or []),
        classical_coverage=coverage,
    )


def test_offline_settings_has_no_vlm_fields_and_ignores_dotenv_and_env(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text(
        "FRAUDGUARD_VLM_MOCK_MODE=false\n"
        "FRAUDGUARD_VLM_API_KEY=sk-never-used\n"
        "FRAUDGUARD_VLM_MODEL=never-loaded\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FRAUDGUARD_VLM_API_KEY", "sk-env-never-used")
    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_MODE", "false")

    settings = OfflineSettings()
    payload = settings.model_dump()
    assert settings.doctamper_enabled is False
    assert settings.api_docs_enabled is False
    assert settings.internal_api_token is None
    assert not any("vlm" in key.lower() for key in payload)
    assert not any("api_key" in key.lower() for key in payload)
    assert settings.archive_path == settings.archive_path.__class__("data/archive.json")

    with pytest.raises(ValidationError):
        OfflineSettings(doctamper_enabled=True)
    with pytest.raises(ValidationError):
        OfflineSettings(ela_qualities=())
    with pytest.raises(ValidationError):
        OfflineSettings(ela_qualities=(0, 80))


def test_single_strong_classical_evidence_suggests_review_not_healthy() -> None:
    package = _package([_evidence()])
    public, internal = evaluate_offline_policy(package, is_blurry=False)

    assert POLICY_VERSION == "offline-policy-v1"
    assert public.status is OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED
    assert public.message_fa == OFFLINE_PUBLIC_MESSAGES_FA[public.status]
    assert "محتوای سند" in public.message_fa and "بررسی نشده" in public.message_fa
    assert internal.verdict is OfflineVerdict.CLASSICAL_SUSPICION
    assert internal.priority is OfflinePriority.MEDIUM
    assert internal.review_required is True
    assert internal.content_checked is False
    assert internal.strong_evidence_groups == [["ev-1"]]
    assert internal.analysis_status is OfflineAnalysisStatus.CLASSICAL_COMPLETE
    assert "content_not_checked" in internal.notes
    assert "بررسی محتوایی" in internal.suggested_action_fa


def test_two_independent_strong_groups_raise_high_suspicion() -> None:
    package = _package(
        [
            _evidence(),
            _evidence(
                "ev-dup",
                code="L0_DUPLICATE_CANDIDATE",
                kind=EvidenceKind.ARCHIVE_MATCH,
                lineage="archive:phash",
                group="archive:duplicate:doc-old",
            ),
        ]
    )
    public, internal = evaluate_offline_policy(package, is_blurry=False)

    assert public.status is OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED
    assert internal.verdict is OfflineVerdict.CLASSICAL_HIGH_SUSPICION
    assert internal.priority is OfflinePriority.HIGH
    assert len(internal.strong_evidence_groups) == 2
    assert internal.strong_evidence_groups == [["ev-1"], ["ev-dup"]]


def test_grouping_prevents_double_counting_shared_lineage_group_or_bbox() -> None:
    shared_lineage = _package(
        [
            _evidence("ev-a", lineage="metadata:file", group="g-a"),
            _evidence("ev-b", code="L1_THUMBNAIL_MISMATCH", lineage="metadata:file", group="g-b"),
        ]
    )
    groups = strong_evidence_groups(shared_lineage)
    assert list(groups.values()) == [["ev-a", "ev-b"]]

    shared_group = _package(
        [
            _evidence("ev-a", lineage="l-a", group="same-group"),
            _evidence("ev-b", lineage="l-b", group="same-group"),
        ]
    )
    assert list(strong_evidence_groups(shared_group).values()) == [["ev-a", "ev-b"]]

    shared_bbox = _package(
        [
            _evidence(
                "ev-a",
                kind=EvidenceKind.CLASSICAL_IMAGE,
                lineage="pixel:ela",
                group="pixel:ela",
                bbox=(1, 2, 30, 40),
            ),
            _evidence(
                "ev-b",
                code="L2_SUSPICIOUS_REGION",
                kind=EvidenceKind.CLASSICAL_IMAGE,
                lineage="pixel:fusion",
                group="pixel:fusion",
                bbox=(1, 2, 30, 40),
            ),
        ]
    )
    assert list(strong_evidence_groups(shared_bbox).values()) == [["ev-a", "ev-b"]]
    _, internal = evaluate_offline_policy(shared_bbox, is_blurry=False)
    assert internal.verdict is OfflineVerdict.CLASSICAL_SUSPICION
    assert internal.priority is OfflinePriority.MEDIUM


def test_medium_candidates_never_escalate_or_count_as_strong() -> None:
    line = _evidence(
        "ev-line",
        code="L2_LINE_CONSISTENCY",
        severity=Severity.MEDIUM,
        kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage="pixel:line_consistency",
        group="pixel:bbox:(1, 2, 3, 4)",
        bbox=(1, 2, 3, 4),
    )
    history = _evidence(
        "ev-history",
        code="L1_EDIT_HISTORY",
        severity=Severity.MEDIUM,
    )
    assert is_strong_offline_evidence(line) is False
    assert is_strong_offline_evidence(history) is False

    package = _package([line, history])
    public, internal = evaluate_offline_policy(package, is_blurry=False)

    assert public.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert internal.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert internal.priority is OfflinePriority.MEDIUM
    assert internal.strong_evidence_groups == []
    assert set(internal.weak_evidence_ids) == {"ev-line", "ev-history"}
    assert internal.auxiliary_evidence_ids == []
    assert "weak_candidates_do_not_escalate" in internal.notes


def test_auxiliary_candidates_never_become_strong_or_raise_priority() -> None:
    auxiliary = _evidence(
        "ev-aux",
        code="L2_DETECTOR_RESAMPLING",
        severity=Severity.HIGH,
        kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage="pixel:resampling",
        group="pixel:resampling",
        raw_metrics={"auxiliary": True},
    )
    assert is_strong_offline_evidence(auxiliary) is False

    public, internal = evaluate_offline_policy(
        _package([auxiliary]), is_blurry=False
    )
    assert public.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert internal.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert internal.priority is OfflinePriority.LOW
    assert internal.strong_evidence_groups == []
    assert internal.weak_evidence_ids == []
    assert internal.auxiliary_evidence_ids == ["ev-aux"]
    assert "auxiliary_candidates_do_not_escalate" in internal.notes

    line = _evidence(
        "ev-line",
        code="L2_LINE_CONSISTENCY",
        severity=Severity.MEDIUM,
        kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage="pixel:line_consistency",
        group="pixel:bbox:(1, 2, 3, 4)",
        bbox=(1, 2, 3, 4),
    )
    _, internal_with_weak = evaluate_offline_policy(
        _package([line, auxiliary]), is_blurry=False
    )
    assert internal_with_weak.priority is OfflinePriority.MEDIUM
    assert internal_with_weak.weak_evidence_ids == ["ev-line"]
    assert internal_with_weak.auxiliary_evidence_ids == ["ev-aux"]
    assert "weak_candidates_do_not_escalate" in internal_with_weak.notes
    assert "auxiliary_candidates_do_not_escalate" in internal_with_weak.notes


@pytest.mark.parametrize(
    "item",
    [
        _evidence(status=CheckStatus.ERROR),
        _evidence(status=CheckStatus.NOT_APPLICABLE, applicable=False),
        _evidence(applicable=False),
        _evidence(verification=VerificationStatus.UNVERIFIED),
        _evidence(verification=VerificationStatus.CONTRADICTED),
        _evidence(severity=Severity.MEDIUM),
        _evidence(kind=EvidenceKind.VLM_VISUAL, lineage="vlm", group="vlm"),
        _evidence(kind=EvidenceKind.VLM_EXTRACTION, lineage="vlm", group="vlm"),
        _evidence(kind=EvidenceKind.VLM_REVIEW, lineage="vlm", group="vlm"),
    ],
)
def test_invalid_or_vlm_evidence_is_never_strong(item: EvidenceItem) -> None:
    assert is_strong_offline_evidence(item) is False
    public, internal = evaluate_offline_policy(_package([item]), is_blurry=False)
    assert public.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert internal.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert internal.strong_evidence_groups == []


def test_clean_package_still_requires_content_review_without_healthy_claim() -> None:
    package = _package([], coverage=1.0)
    public, internal = evaluate_offline_policy(package, is_blurry=False)

    assert public.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert internal.verdict is OfflineVerdict.CONTENT_REVIEW_REQUIRED
    assert internal.priority is OfflinePriority.LOW
    assert internal.analysis_status is OfflineAnalysisStatus.CLASSICAL_COMPLETE
    assert internal.strong_evidence_groups == []
    assert "بررسی محتوایی" in public.message_fa
    for text in (public.message_fa, internal.suggested_action_fa):
        for claim in _FORBIDDEN_HEALTHY_CLAIMS:
            assert claim not in text
    assert "NO_SIGNIFICANT" not in " ".join(status.value for status in OfflinePublicStatus)


def test_blurry_without_strong_requires_resubmit_and_blurry_with_strong_still_reviews() -> None:
    blurry_public, blurry_internal = evaluate_offline_policy(_package([]), is_blurry=True)
    assert blurry_public.status is OfflinePublicStatus.RESUBMIT_REQUIRED
    assert blurry_internal.verdict is OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT
    assert blurry_internal.priority is OfflinePriority.LOW
    assert "blurry_without_strong_evidence" in blurry_internal.notes
    for claim in _FORBIDDEN_HEALTHY_CLAIMS:
        assert claim not in blurry_public.message_fa

    strong_public, strong_internal = evaluate_offline_policy(
        _package([_evidence()]), is_blurry=True
    )
    assert strong_public.status is OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED
    assert strong_internal.verdict is OfflineVerdict.CLASSICAL_SUSPICION


def test_analysis_status_missing_checks_and_failure_are_conservative() -> None:
    partial_statuses = {**_PASSED_STATUSES, "line_consistency": CheckStatus.ERROR}
    public, internal = evaluate_offline_policy(
        _package([], statuses=partial_statuses, missing=["line_consistency"], coverage=0.75),
        is_blurry=False,
    )
    assert internal.analysis_status is OfflineAnalysisStatus.CLASSICAL_PARTIAL
    assert internal.classical_coverage == 0.75
    assert public.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED
    assert "layer_checks_incomplete" in internal.notes

    insufficient_statuses = {
        "layer0_quality": CheckStatus.PASSED,
        "layer1_metadata": CheckStatus.ERROR,
        "layer2_pixel": CheckStatus.PASSED,
        "line_consistency": CheckStatus.PASSED,
    }
    public, internal = evaluate_offline_policy(
        _package([], statuses=insufficient_statuses, missing=["layer1_metadata"], coverage=0.75),
        is_blurry=False,
    )
    assert internal.analysis_status is OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT
    assert public.status is OfflinePublicStatus.CONTENT_REVIEW_REQUIRED

    failed_statuses = {
        "layer0_quality": CheckStatus.ERROR,
        "layer1_metadata": CheckStatus.ERROR,
        "layer2_pixel": CheckStatus.ERROR,
        "line_consistency": CheckStatus.PASSED,
    }
    public, internal = evaluate_offline_policy(
        _package(
            [_evidence()],
            statuses=failed_statuses,
            missing=["layer0", "layer1"],
            coverage=0.25,
        ),
        is_blurry=False,
    )
    assert internal.analysis_status is OfflineAnalysisStatus.FAILED
    assert internal.verdict is OfflineVerdict.ANALYSIS_FAILED
    assert public.status is OfflinePublicStatus.TEMPORARILY_UNAVAILABLE
    assert "analysis_failed" in internal.notes


def test_public_messages_are_fixed_safe_and_content_checked_cannot_be_true() -> None:
    assert set(OFFLINE_PUBLIC_MESSAGES_FA) == set(OfflinePublicStatus)
    for message in OFFLINE_PUBLIC_MESSAGES_FA.values():
        assert "محتوای سند" in message and "بررسی نشده" in message
        for claim in _FORBIDDEN_HEALTHY_CLAIMS:
            assert claim not in message

    with pytest.raises(ValidationError):
        OfflineEvidencePackage(analysis_id="x", content_checked=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        OfflinePublicResult(
            status=OfflinePublicStatus.CONTENT_REVIEW_REQUIRED,
            message_fa=" ",
            analysis_id="x",
        )


def status_mentions_content(message: str) -> bool:
    return any(phrase in message for phrase in ("بررسی نشده", "بررسی محتوایی", "بررسی کارشناس"))
