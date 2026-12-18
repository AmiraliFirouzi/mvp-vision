"""Tests for team review records and atomic JSON storage (plan §14)."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from fraudguard.reviews import (
    DocumentVerdict,
    FraudVerdict,
    ReviewInput,
    ReviewRecord,
    ReviewStore,
    ReviewStoreError,
    ReviewValidationError,
    build_review_record,
)
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisStatus,
    AuditCheck,
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    EvidencePackage,
    InternalPriority,
    InternalResult,
    InternalVerdict,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    MetadataState,
    PublicResult,
    PublicStatus,
    VerificationStatus,
)


def _report(*, source_document_id: str | None = "sha-source") -> AnalysisReport:
    evidence = EvidenceItem(
        evidence_id="ev-1",
        source="pixel_ela",
        code="L2_DETECTOR_ELA",
        status=CheckStatus.PASSED,
        severity="info",
        summary_fa="نمونه",
        evidence_kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage_id="pixel:ela",
        independence_group="pixel:ela",
        verification_status=VerificationStatus.NOT_REQUIRED,
    )
    audit = AuditCheck(
        check_name="subtotal_payable",
        status=CheckStatus.FOUND,
    )
    package = EvidencePackage(
        analysis_id="analysis-1",
        classical_evidence=[evidence],
        audit_checks=[audit],
        analysis_coverage=1.0,
    )
    return AnalysisReport(
        run_id="analysis-1",
        layer0=Layer0Report(blur_score=100.0, is_blurry=False, phash_hex="0" * 16),
        layer1=Layer1Report(metadata_state=MetadataState.STRIPPED_UNKNOWN),
        layer2=Layer2Report(),
        layer3=Layer3Report(model="m", mock=True),
        layer4=Layer4Report(),
        plain_report_fa="گزارش",
        evidence_package=package,
        public_result=PublicResult(
            status=PublicStatus.UNDER_REVIEW,
            message_fa="پیام امن.",
            analysis_id="analysis-1",
        ),
        internal_result=InternalResult(
            verdict=InternalVerdict.SUSPICIOUS,
            priority=InternalPriority.MEDIUM,
            review_required=True,
            analysis_status=AnalysisStatus.COMPLETE,
            evidence_coverage=1.0,
        ),
        source_document_id=source_document_id,
    )


def test_review_input_requires_explicit_verdicts_and_reviewer() -> None:
    with pytest.raises(ValidationError):
        ReviewInput(reviewer_id="rev-1", document_verdict=DocumentVerdict.AUTHENTIC)
    with pytest.raises(ValidationError):
        ReviewInput(
            reviewer_id="   ",
            document_verdict=DocumentVerdict.AUTHENTIC,
            fraud_verdict=FraudVerdict.UNKNOWN,
        )
    with pytest.raises(ValidationError):
        ReviewInput(
            reviewer_id="rev-1",
            document_verdict=DocumentVerdict.AUTHENTIC,
            fraud_verdict=FraudVerdict.UNKNOWN,
            confirmed_evidence_ids=["ev-1", "ev-1"],
        )
    with pytest.raises(ValidationError):
        ReviewInput(
            reviewer_id="rev-1",
            document_verdict=DocumentVerdict.AUTHENTIC,
            fraud_verdict=FraudVerdict.UNKNOWN,
            confirmed_evidence_ids=[" "],
        )


def test_build_review_record_validates_evidence_and_keeps_source_document_id() -> None:
    payload = ReviewInput(
        reviewer_id=" rev-7 ",
        document_verdict=DocumentVerdict.TAMPERED,
        fraud_verdict=FraudVerdict.UNKNOWN,
        confirmed_evidence_ids=["ev-1", "subtotal_payable"],
        rejected_evidence_ids=[],
        corrected_fields={"payable_total": "120000"},
        review_note="  یادداشت  ",
    )
    now = datetime(2026, 12, 18, 10, 30, tzinfo=UTC)

    record = build_review_record(
        payload, report=_report(), now=now, review_id="review-1"
    )

    assert record.review_id == "review-1"
    assert record.analysis_id == "analysis-1"
    assert record.source_document_id == "sha-source"
    assert record.reviewer_id == "rev-7"
    assert record.reviewed_at == now
    assert record.document_verdict is DocumentVerdict.TAMPERED
    assert record.fraud_verdict is FraudVerdict.UNKNOWN
    assert record.confirmed_evidence_ids == ["ev-1", "subtotal_payable"]
    assert record.rejected_evidence_ids == []
    assert record.corrected_fields == {"payable_total": "120000"}
    assert record.review_note == "یادداشت"

    fallback = build_review_record(
        payload, report=_report(source_document_id=None), now=now
    )
    assert fallback.source_document_id == "analysis-1"


def test_build_review_record_rejects_unknown_or_overlapping_evidence() -> None:
    now = datetime(2026, 12, 18, tzinfo=UTC)
    unknown = ReviewInput(
        reviewer_id="rev-1",
        document_verdict=DocumentVerdict.INCONCLUSIVE,
        fraud_verdict=FraudVerdict.NOT_FRAUD,
        confirmed_evidence_ids=["ev-missing"],
    )
    with pytest.raises(ReviewValidationError, match="ev-missing"):
        build_review_record(unknown, report=_report(), now=now)

    overlapping = ReviewInput(
        reviewer_id="rev-1",
        document_verdict=DocumentVerdict.INCONCLUSIVE,
        fraud_verdict=FraudVerdict.NOT_FRAUD,
        confirmed_evidence_ids=["ev-1"],
        rejected_evidence_ids=["ev-1"],
    )
    with pytest.raises(ReviewValidationError, match="disjoint"):
        build_review_record(overlapping, report=_report(), now=now)

    no_package = _report().model_copy(update={"evidence_package": None})
    single = ReviewInput(
        reviewer_id="rev-1",
        document_verdict=DocumentVerdict.INCONCLUSIVE,
        fraud_verdict=FraudVerdict.NOT_FRAUD,
        confirmed_evidence_ids=["ev-1"],
    )
    with pytest.raises(ReviewValidationError, match="ev-1"):
        build_review_record(single, report=no_package, now=now)


def test_review_record_requires_timezone() -> None:
    with pytest.raises(ValidationError):
        ReviewRecord(
            review_id="r",
            analysis_id="a",
            source_document_id="s",
            reviewer_id="rev",
            reviewed_at=datetime(2026, 12, 18, 10, 0),
            document_verdict=DocumentVerdict.AUTHENTIC,
            fraud_verdict=FraudVerdict.NOT_FRAUD,
        )


def _record(index: int, *, analysis_id: str = "analysis-1") -> ReviewRecord:
    return ReviewRecord(
        review_id=f"review-{index}",
        analysis_id=analysis_id,
        source_document_id="sha",
        reviewer_id="rev-1",
        reviewed_at=datetime(2026, 12, 18, tzinfo=UTC),
        document_verdict=DocumentVerdict.INCONCLUSIVE,
        fraud_verdict=FraudVerdict.UNKNOWN,
    )


def test_review_store_append_filter_and_concurrent_writes(tmp_path: Path) -> None:
    path = tmp_path / "data" / "reviews.json"
    store = ReviewStore(path)

    assert store.entries() == []
    assert store.for_analysis("analysis-1") == []

    store.append(_record(0))
    store.append(_record(1, analysis_id="analysis-2"))
    assert [r.review_id for r in store.for_analysis("analysis-1")] == ["review-0"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: ReviewStore(path).append(_record(100 + i)), range(8)))

    entries = ReviewStore(path).entries()
    assert len(entries) == 10
    assert {r.review_id for r in entries} == {"review-0", "review-1"} | {
        f"review-{100 + i}" for i in range(8)
    }


def test_review_store_reports_corrupt_or_unexpected_file(tmp_path: Path) -> None:
    path = tmp_path / "reviews.json"
    store = ReviewStore(path)
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(ReviewStoreError):
        store.entries()
    path.write_text('{"version": 2, "reviews": []}', encoding="utf-8")
    with pytest.raises(ReviewStoreError):
        store.append(_record(1))
    path.write_text('{"version": 1, "reviews": [{"bad": 1}]}', encoding="utf-8")
    with pytest.raises(ReviewStoreError):
        store.entries()


def test_review_store_migrates_legacy_json_once_and_keeps_file(tmp_path: Path) -> None:
    path = tmp_path / "reviews.json"
    legacy = _record(1)
    legacy_json = json.dumps(
        {"version": 1, "reviews": [legacy.model_dump(mode="json")]},
        ensure_ascii=False,
    )
    path.write_text(legacy_json, encoding="utf-8")
    store = ReviewStore(path)

    assert store.db_path == tmp_path / "reviews.db"
    assert store.entries() == [legacy]
    assert store.for_analysis("analysis-1") == [legacy]
    assert path.read_text(encoding="utf-8") == legacy_json
    assert store.db_path.is_file()

    new = _record(2)
    store.append(new)
    reopened = ReviewStore(path)
    assert [record.review_id for record in reopened.entries()] == [
        "review-1",
        "review-2",
    ]
    assert reopened.for_analysis("analysis-1") == [legacy, new]
    assert reopened.entries() == [legacy, new]
    assert path.read_text(encoding="utf-8") == legacy_json
    with sqlite3.connect(store.db_path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    assert count == 2


def test_review_store_reports_corrupt_sqlite_database(tmp_path: Path) -> None:
    path = tmp_path / "reviews.db"
    path.write_bytes(b"not a sqlite database")
    store = ReviewStore(path)

    with pytest.raises(ReviewStoreError):
        store.entries()
    with pytest.raises(ReviewStoreError):
        store.append(_record(1))
