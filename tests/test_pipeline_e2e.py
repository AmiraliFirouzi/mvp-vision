"""End-to-end pipeline tests with mock/scripted VLM clients (no network)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from fraudguard import pipeline
from fraudguard.archive import PhashArchive
from fraudguard.config import Settings
from fraudguard.imaging import UnreadableImageError
from fraudguard.pipeline import build_evidence_package, run_analysis
from fraudguard.privacy import sanitize_artifact_payload
from fraudguard.schemas import (
    VLM_A_LINEAGE_ID,
    AnalysisReport,
    AnalysisRequest,
    AuditCheck,
    CheckStatus,
    EvidenceKind,
    Finding,
    Hotspot,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    LayerStatus,
    MetadataState,
    Severity,
    TimestampAnomaly,
    VerificationStatus,
)
from fraudguard.vlm import factory as vlm_factory
from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.openai_compatible import OpenAICompatibleVLMClient

CLEAN_TOTAL = Decimal("250001.00")
CLEAN_DATE = "1405/09/26"
TODAY = date(2026, 12, 17)
_SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "vlm_script_check": False,
        "vlm_typography_check": False,
        "vlm_review_enabled": False,
        "artifacts_dir": tmp_path / "artifacts",
        "archive_path": tmp_path / "archive.json",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _invoice_image(fmt: str = "JPEG", *, lines: bool = True) -> bytes:
    img = Image.new("RGB", (360, 260), "white")
    if lines:
        draw = ImageDraw.Draw(img)
        draw.rectangle([10, 10, 349, 249], outline="black", width=3)
        for index in range(6):
            y = 50 + index * 30
            draw.line([(30, y), (330, y)], fill="black", width=2)
            draw.rectangle([30, y - 14, 120, y - 4], fill="black")
    buffer = io.BytesIO()
    if fmt == "JPEG":
        img.save(buffer, format="JPEG", quality=95)
    else:
        img.save(buffer, format=fmt)
    return buffer.getvalue()


def _payload(
    *,
    issue_date: str = CLEAN_DATE,
    quantity: str = "2",
    unit_price: str = "125000.50",
    line_total: str = "250001.00",
    declared_total: str = "250001.00",
) -> str:
    return json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "A-123",
                "issue_date_raw": issue_date,
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": quantity,
                        "unit_price": unit_price,
                        "line_total": line_total,
                    }
                ],
                "declared_total": declared_total,
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
            "field_metadata": {
                "payable_total": {
                    "value_raw": declared_total,
                    "value_normalized": declared_total,
                    "bbox_normalized": [0.2, 0.8, 0.5, 0.08],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            },
        },
        ensure_ascii=False,
    )


def _request(**overrides: object) -> AnalysisRequest:
    values: dict[str, object] = {
        "file_bytes": _invoice_image(),
        "declared_total": CLEAN_TOTAL,
        "declared_date": CLEAN_DATE,
        "claim_id": "CLM-100",
    }
    values.update(overrides)
    return AnalysisRequest(**values)


class _ScriptedClient(VLMClient):
    is_mock = False

    def __init__(self, response: str | Exception, *, model: str = "scripted-vlm") -> None:
        self.model = model
        self._response = response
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
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def _boom(*args: object, **kwargs: object) -> None:
    raise RuntimeError("boom")


def test_full_pipeline_with_scripted_vlm_approves_clean_invoice(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = _ScriptedClient(_payload())
    report = run_analysis(
        _request(), settings=settings, client=client, run_id="run-clean-1", today=TODAY
    )

    assert report.run_id == "run-clean-1"
    assert report.claim_id == "CLM-100"
    assert report.created_at.tzinfo is not None
    assert report.layer0.status is LayerStatus.OK
    assert report.layer0.is_blurry is False
    assert report.layer0.duplicate_candidates == []
    assert report.layer1.metadata_state is MetadataState.STRIPPED_UNKNOWN
    assert report.layer2.overlay_path == "artifacts/run-clean-1/overlay.png"
    assert report.layer2.heatmap_path == "artifacts/run-clean-1/heatmap.png"
    assert (settings.artifacts_dir / "run-clean-1" / "overlay.png").exists()
    assert (settings.artifacts_dir / "run-clean-1" / "heatmap.png").exists()
    report_file = settings.artifacts_dir / "run-clean-1" / "report.json"
    assert report_file.is_file()
    stored_report = json.loads(report_file.read_text(encoding="utf-8"))
    assert stored_report == sanitize_artifact_payload(report.model_dump(mode="json"))
    assert stored_report["layer3"]["extraction"]["vendor_name"] == "***"
    assert report.layer3.extraction is not None
    assert report.layer3.extraction.vendor_name == "داروخانه نمونه"
    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.model == "scripted-vlm"
    assert report.layer3.mock is False
    assert report.layer3.extraction is not None
    assert len(report.layer3.extraction.items) == 1
    assert report.layer2.hotspots == []
    assert report.layer2.pixel_risk == 0.0
    assert report.layer4.status is LayerStatus.OK
    assert report.layer4.math_ok is True
    assert report.layer4.items_subtotal_diff is None
    assert report.layer4.subtotal_payable_diff is None
    assert report.layer4.claim_document_diff is None
    assert report.layer4.date_valid is True
    assert report.layer4.findings == []
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.internal_result.analysis_status.value == "PARTIAL"
    assert not any(
        key in stored_report for key in ("decision", "risk_score", "risk_level")
    )
    assert "weights_used" not in stored_report["layer4"]
    assert stored_report["policy_version"] == "policy-v2"

    assert report.findings
    ranks = [_SEVERITY_RANK[finding.severity.value] for finding in report.findings]
    assert ranks == sorted(ranks, reverse=True)
    codes = {finding.code for finding in report.findings}
    assert "L1_METADATA_MISSING" in codes
    assert "L2_SUSPICIOUS_REGION" not in codes

    assert set(report.durations_ms) == {f"layer{index}" for index in range(5)}
    assert all(isinstance(value, int) and value >= 0 for value in report.durations_ms.values())
    assert report.plain_report_fa.splitlines()[0] == "گزارش ساده تحلیل فاکتور بیمه"
    assert "شناسه ادعا: CLM-100" in report.plain_report_fa
    assert "- وضعیت کاربر: موقتاً در دسترس نیست" in report.plain_report_fa
    assert "- نتیجه داخلی: نتیجه‌گیری نامشخص" in report.plain_report_fa
    assert "تصمیم پیشنهادی" not in report.plain_report_fa
    assert "مشاهدات بصری اولیهٔ VLM-A" not in report.plain_report_fa
    assert report.layer3.extraction is not None
    assert report.layer3.extraction.field_metadata["payable_total"].read_status.value == "READABLE"

    entries = PhashArchive(settings.archive_path).entries()
    assert [entry.doc_id for entry in entries] == ["run-clean-1"]
    assert entries[0].filename == "upload"
    assert entries[0].source == "ui"

    assert AnalysisReport.model_validate_json(report.model_dump_json()) == report


def test_clean_analysis_builds_evidence_package_and_persists_masked_copy(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    report = run_analysis(
        AnalysisRequest(
            file_bytes=_invoice_image(),
            declared_total=CLEAN_TOTAL,
            declared_date=CLEAN_DATE,
            claim_id="CLM-PKG",
        ),
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-package",
        today=TODAY,
    )

    package = report.evidence_package
    assert package is not None
    assert package.analysis_id == "run-package"
    assert package.extraction == report.layer3.extraction
    assert package.audit_checks == report.layer4.audit_checks
    assert package.audit_checks
    assert package.image_quality["blur_score"] == report.layer0.blur_score
    assert package.image_quality["is_blurry"] is False
    assert package.image_quality["pixel_risk"] == report.layer2.pixel_risk
    assert package.image_quality["detector_scores"] == report.layer2.detector_scores
    assert set(report.layer2.detector_scores) == {
        "ela",
        "srm",
        "erasure",
        "residual_stats",
        "color_channels",
        "copy_move",
        "resampling",
    }
    assert report.layer2.detector_scores["residual_stats"] == 0.0
    assert report.layer2.detector_scores["color_channels"] == 0.0
    assert report.layer2.detector_scores["copy_move"] == 0.0
    assert report.layer2.detector_scores["resampling"] == 0.0
    assert package.image_quality["heatmap_path"] == report.layer2.heatmap_path
    assert package.image_quality["overlay_path"] == report.layer2.overlay_path
    assert package.image_quality["width"] == 360
    assert package.image_quality["height"] == 260
    assert package.image_quality["image_format"] == "JPEG"
    assert package.missing_checks == []
    assert package.analysis_coverage == 1.0
    assert package.archive_matches == []
    pixel_items = [
        item
        for item in package.classical_evidence
        if item.evidence_id.startswith("ev-pixel-")
    ]
    assert {item.source for item in pixel_items} == {
        "pixel_ela",
        "pixel_srm",
        "pixel_erasure",
        "pixel_residual_stats",
        "pixel_color_channels",
        "pixel_copy_move",
        "pixel_resampling",
    }
    for item in pixel_items:
        assert item.limitations_fa
        short = item.source.removeprefix("pixel_")
        assert item.raw_metrics["score"] == report.layer2.detector_scores[short]
    metadata_item = next(
        item
        for item in package.classical_evidence
        if item.code == "L1_METADATA_MISSING"
    )
    assert metadata_item.source == "metadata"
    assert metadata_item.status is CheckStatus.FOUND
    assert metadata_item.evidence_id.startswith("ev-l1-")
    assert metadata_item.severity is Severity.MEDIUM

    stored = json.loads(
        (settings.artifacts_dir / "run-package" / "report.json").read_text(
            encoding="utf-8"
        )
    )
    assert stored["evidence_package"]["analysis_id"] == "run-package"
    assert stored["evidence_package"]["extraction"]["vendor_name"] == "***"
    assert len(stored["evidence_package"]["audit_checks"]) == len(
        report.layer4.audit_checks
    )
    assert stored["evidence_package"]["analysis_coverage"] == 1.0


def test_evidence_package_lists_missing_checks_on_vlm_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    report = run_analysis(
        _request(),
        settings=settings,
        client=_ScriptedClient(VLMError("offline")),
        run_id="run-package-error",
        today=TODAY,
    )

    package = report.evidence_package
    assert package is not None
    assert package.extraction is None
    assert package.audit_checks == []
    assert set(package.missing_checks) == {"extraction", "math_audit"}
    assert package.analysis_coverage == pytest.approx(4 / 6, abs=1e-4)


def test_evidence_package_counts_failed_subchecks_and_missing_typography(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    report = run_analysis(
        _request(),
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-subcheck-package",
        today=TODAY,
    )
    layer3 = report.layer3.model_copy(
        update={
            "subcheck_status": {
                "typography": CheckStatus.ERROR,
                "digit_scripts": CheckStatus.PASSED,
            }
        }
    )

    package = build_evidence_package(
        analysis_id="run-subcheck-package",
        layer0=report.layer0,
        layer1=report.layer1,
        layer2=report.layer2,
        layer3=layer3,
        layer4=report.layer4,
        image_size=(360, 260),
        claim_id=report.claim_id,
    )

    assert package.missing_checks == ["typography"]
    assert package.analysis_coverage == 0.875
    assert package.audit_checks == report.layer4.audit_checks


def test_evidence_package_archive_matches_include_claim_context(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    run_analysis(
        AnalysisRequest(file_bytes=_invoice_image(), claim_id="CLM-A"),
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-first",
        today=TODAY,
    )
    second = run_analysis(
        AnalysisRequest(file_bytes=_invoice_image(), claim_id="CLM-B"),
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-second",
        today=TODAY,
    )

    package = second.evidence_package
    assert package is not None
    assert len(package.archive_matches) == 1
    match = package.archive_matches[0]
    assert match["doc_id"] == "run-first"
    assert match["matched_claim_id"] == "CLM-A"
    assert match["same_claim"] is False
    assert match["hamming_distance"] <= 8
    assert "created_at" in match
    duplicate_items = [
        item
        for item in package.classical_evidence
        if item.code == "L0_DUPLICATE_CANDIDATE"
    ]
    assert duplicate_items
    assert duplicate_items[0].status is CheckStatus.FOUND


def test_evidence_package_includes_layer3_and_layer4_findings_for_vlm_b() -> None:
    from fraudguard.vlm.review_input import build_review_text

    stamp = Finding(
        code="L3_STAMP_SIGNATURE_SUSPICIOUS",
        severity=Severity.HIGH,
        title_fa="مهر مشکوک",
        detail_fa="مهر حاشیه مستطیلی دارد.",
        evidence={
            "anomaly_code": "STAMP_SIGNATURE_SUSPICIOUS",
            "location_hint": "روی ردیف 5 و 6",
        },
        layer=3,
    )
    typography = Finding(
        code="L3_NAME_FONT_MISMATCH",
        severity=Severity.HIGH,
        title_fa="ناهمگونی فونت نام",
        detail_fa="فونت نام متفاوت است.",
        evidence={
            "source": "typography_pass",
            "anomaly_code": "NAME_FONT_MISMATCH",
            "location_hint": "خط 7 در برابر خط 8",
        },
        layer=3,
    )
    digit_scripts = Finding(
        code="L3_NUMERAL_SCRIPT_INCONSISTENCY",
        severity=Severity.HIGH,
        title_fa="ناهمگونی خط ارقام",
        detail_fa="کد ملی فارسی و شماره فاکتور لاتین است.",
        evidence={"source": "digit_script_pass", "scripts": ["latin", "persian"]},
        layer=3,
    )
    amount = Finding(
        code="L3_AMOUNT_DISAGREEMENT",
        severity=Severity.MEDIUM,
        title_fa="ابهام استخراج مبالغ",
        detail_fa="نقش‌های پرداخت نیازمند بازبینی است.",
        evidence={"issues": [{"code": "PAYMENT_ROLE_SWAP_SUSPECTED"}]},
        layer=3,
    )
    total = Finding(
        code="L4_TOTAL_MISMATCH",
        severity=Severity.HIGH,
        title_fa="ناسازگاری جمع",
        detail_fa="جمع اقلام با اجزا نمی‌خواند.",
        evidence={
            "computed": "100",
            "declared": "90",
            "diff": "10",
            "source": "extraction.subtotal_split",
        },
        layer=4,
    )
    national_id = Finding(
        code="L4_NATIONAL_ID_INVALID",
        severity=Severity.MEDIUM,
        title_fa="کد ملی نامعتبر",
        detail_fa="کد ملی نامعتبر است.",
        evidence={"field": "national_id_raw", "raw": "123", "normalized": "123"},
        layer=4,
    )
    audit_check = AuditCheck(
        check_name="subtotal_split",
        actual_value=Decimal("100"),
        expected_value=Decimal("90"),
        difference=Decimal("10"),
        tolerance=Decimal("1"),
        source_fields=["extraction.subtotal", "extraction.insurance_share"],
        status=CheckStatus.FOUND,
    )

    package = build_evidence_package(
        analysis_id="run-findings",
        layer0=Layer0Report(blur_score=200.0, is_blurry=False, phash_hex="0" * 16),
        layer1=Layer1Report(metadata_state=MetadataState.INTACT),
        layer2=Layer2Report(),
        layer3=Layer3Report(
            model="m",
            mock=True,
            findings=[stamp, typography, digit_scripts, amount],
        ),
        layer4=Layer4Report(findings=[total, national_id], audit_checks=[audit_check]),
        image_size=(100, 100),
    )

    items = {item.code: item for item in package.classical_evidence}
    assert items["L3_STAMP_SIGNATURE_SUSPICIOUS"].source == "vlm_visual"
    assert items["L3_NAME_FONT_MISMATCH"].source == "typography"
    assert items["L3_NUMERAL_SCRIPT_INCONSISTENCY"].source == "digit_scripts"
    assert items["L3_AMOUNT_DISAGREEMENT"].source == "vlm_extraction"
    assert items["L4_TOTAL_MISMATCH"].source == "audit"
    assert items["L4_NATIONAL_ID_INVALID"].source == "audit"
    assert items["L3_STAMP_SIGNATURE_SUSPICIOUS"].evidence_kind is EvidenceKind.VLM_VISUAL
    assert items["L3_NAME_FONT_MISMATCH"].evidence_kind is EvidenceKind.VLM_VISUAL
    assert items["L3_NUMERAL_SCRIPT_INCONSISTENCY"].evidence_kind is EvidenceKind.VLM_VISUAL
    assert items["L3_AMOUNT_DISAGREEMENT"].evidence_kind is EvidenceKind.VLM_EXTRACTION
    assert items["L4_TOTAL_MISMATCH"].evidence_kind is EvidenceKind.DETERMINISTIC_AUDIT
    assert items["L4_NATIONAL_ID_INVALID"].evidence_kind is EvidenceKind.DETERMINISTIC_AUDIT
    for item in items.values():
        if item.code.startswith(("L3_", "L4_")):
            assert item.lineage_id == VLM_A_LINEAGE_ID
            assert item.independence_group == VLM_A_LINEAGE_ID
        if item.code.startswith("L3_"):
            assert item.verification_status is VerificationStatus.UNVERIFIED
        else:
            assert item.verification_status is VerificationStatus.NOT_REQUIRED
            assert item.derived_from == ["extraction"]
    assert items["L3_NAME_FONT_MISMATCH"].derived_from == ["extraction"]
    assert items["L3_NUMERAL_SCRIPT_INCONSISTENCY"].derived_from == ["extraction"]
    assert (
        items["L3_STAMP_SIGNATURE_SUSPICIOUS"].raw_metrics["location_hint"]
        == "روی ردیف 5 و 6"
    )
    assert items["L4_TOTAL_MISMATCH"].raw_metrics["source"] == "extraction.subtotal_split"
    ids = [item.evidence_id for item in package.classical_evidence]
    assert len(ids) == len(set(ids))
    l3_ids = [
        item.evidence_id
        for item in package.classical_evidence
        if item.code.startswith("L3_")
    ]
    l4_ids = [
        item.evidence_id
        for item in package.classical_evidence
        if item.code.startswith("L4_")
    ]
    assert l3_ids == ["ev-l3-1", "ev-l3-2", "ev-l3-3", "ev-l3-4"]
    assert l4_ids == ["ev-l4-1", "ev-l4-2"]
    review_text = build_review_text(package)
    for code in (
        "L3_STAMP_SIGNATURE_SUSPICIOUS",
        "L3_NAME_FONT_MISMATCH",
        "L3_NUMERAL_SCRIPT_INCONSISTENCY",
        "L3_AMOUNT_DISAGREEMENT",
        "L4_TOTAL_MISMATCH",
        "L4_NATIONAL_ID_INVALID",
    ):
        assert code in review_text
    assert "روی ردیف 5 و 6" in review_text
    assert "خط 7 در برابر خط 8" in review_text


def test_evidence_package_converts_pixel_hotspot_with_bbox_and_artifact() -> None:
    finding = Finding(
        code="L2_SUSPICIOUS_REGION",
        severity=Severity.HIGH,
        title_fa="ناحیه مشکوک",
        detail_fa="ناهنجاری پیکسلی",
        evidence={"bbox": [1, 2, 30, 40], "score": 70.0, "method": "fusion"},
        layer=2,
    )
    layer0 = Layer0Report(blur_score=200.0, is_blurry=False, phash_hex="0" * 16)
    layer1 = Layer1Report(metadata_state=MetadataState.INTACT)
    layer2 = Layer2Report(
        overlay_path="artifacts/x/overlay.png",
        hotspots=[Hotspot(bbox=(1, 2, 30, 40), score=70.0, method="fusion")],
        pixel_risk=70.0,
        findings=[finding],
    )

    package = build_evidence_package(
        analysis_id="run-hotspot",
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        layer3=Layer3Report(model="m", mock=True),
        layer4=Layer4Report(),
        image_size=(100, 100),
    )

    assert len(package.classical_evidence) == 1
    item = package.classical_evidence[0]
    assert item.source == "pixel_fusion"
    assert item.bbox == (1, 2, 30, 40)
    assert item.image_artifact_path == "artifacts/x/overlay.png"
    assert item.raw_metrics["score"] == 70.0
    assert item.status is CheckStatus.FOUND
    assert item.evidence_kind is EvidenceKind.CLASSICAL_IMAGE
    assert item.lineage_id == "pixel:fusion"
    assert item.independence_group == "pixel:bbox:(1, 2, 30, 40)"
    assert item.verification_status is VerificationStatus.NOT_REQUIRED
    assert package.missing_checks == ["extraction", "math_audit", "date_audit"]
    assert package.analysis_coverage == 0.5


def test_pipeline_prepares_vlm_review_input_from_package_and_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    original = pipeline.prepare_vlm_review_input
    captured: dict[str, object] = {}

    def spy(**kwargs: object):
        result = original(**kwargs)
        captured["kwargs"] = kwargs
        captured["result"] = result
        return result

    monkeypatch.setattr(pipeline, "prepare_vlm_review_input", spy)

    report = run_analysis(
        _request(),
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-review-pipeline",
        today=TODAY,
    )

    kwargs = captured["kwargs"]
    result = captured["result"]
    assert kwargs["package"] is report.evidence_package
    assert Path(kwargs["heatmap_file"]).is_file()
    assert Path(kwargs["overlay_file"]).is_file()
    assert result.package is report.evidence_package
    assert result.panels[:3] == ["original", "overlay", "heatmap"]
    assert "field:payable_total" in result.panels
    assert "crop:ev-pixel-resampling" in result.panels
    assert [crop.field_name for crop in result.crops if crop.field_name] == [
        "payable_total"
    ]
    assert result.review_text == json.dumps(
        report.evidence_package.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
    )
    assert result.sheet_png.startswith(b"\x89PNG")


class _ReviewScriptedClient(VLMClient):
    is_mock = False
    model = "review-scripted-vlm"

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


def test_pipeline_runs_vlm_b_after_audit_and_attaches_vlm_review(
    tmp_path: Path,
) -> None:
    from fraudguard.vlm.reviewer import VLM_B_SYSTEM_PROMPT

    settings = _settings(tmp_path, vlm_review_enabled=True, store_raw_vlm=True)
    client = _ReviewScriptedClient([_payload(), _review_json()])

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-vlm-b",
        today=TODAY,
    )

    assert report.vlm_review is not None
    assert report.vlm_review.assessment.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.vlm_review.key_evidence_ids == ["items_total"]
    assert report.vlm_review.recommended_internal_priority.value == "LOW"
    assert not hasattr(report, "decision")
    assert report.public_result is not None
    assert report.public_result.status.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.public_result.analysis_id == "run-vlm-b"
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.analysis_status.value == "COMPLETE"
    assert report.internal_result.priority.value == "LOW"
    assert report.internal_result.review_required is False
    assert report.internal_result.vlm_review == report.vlm_review
    assert len(client.calls) == 2
    vlm_a_call, vlm_b_call = client.calls
    assert vlm_a_call["image_bytes"] == _invoice_image()
    assert vlm_a_call["mime_type"] == "image/jpeg"
    assert vlm_a_call["system_prompt"] != VLM_B_SYSTEM_PROMPT
    assert vlm_b_call["image_bytes"] != vlm_a_call["image_bytes"]
    assert vlm_b_call["image_bytes"].startswith(b"\x89PNG\r\n\x1a\n")
    assert vlm_b_call["mime_type"] == "image/png"
    assert vlm_b_call["system_prompt"] == VLM_B_SYSTEM_PROMPT
    review_prompt = vlm_b_call["user_prompt"]
    assert isinstance(review_prompt, str)
    assert "audit_checks" in review_prompt
    assert "missing_checks" in review_prompt
    assert "image_quality" in review_prompt
    assert "items_total" in review_prompt
    assert report.evidence_package is not None
    raw_artifact = json.loads(
        (settings.artifacts_dir / "run-vlm-b" / "vlm_raw.json").read_text(
            encoding="utf-8"
        )
    )
    assert [call["stage"] for call in raw_artifact["calls"]] == ["main", "review"]


def test_pipeline_vlm_b_failure_is_soft_and_preserves_decision(tmp_path: Path) -> None:
    settings = _settings(tmp_path, vlm_review_enabled=True)
    client = _ReviewScriptedClient([_payload(), "not json", "still not json"])

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-vlm-b-fail",
        today=TODAY,
    )

    assert report.vlm_review is None
    assert len(client.calls) == 3
    assert report.layer3.status is LayerStatus.OK
    assert report.public_result is not None
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.public_result.status.value != "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.internal_result.analysis_status.value == "PARTIAL"
    assert report.internal_result.review_required is True
    assert report.internal_result.vlm_review is None
    assert any(
        conflict["type"] == "vlm_review_missing"
        for conflict in report.internal_result.conflicts
    )


def test_pipeline_vlm_b_can_be_disabled(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = _ScriptedClient(_payload())

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-vlm-b-off",
        today=TODAY,
    )

    assert report.vlm_review is None
    assert len(client.calls) == 1
    assert report.public_result is not None
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    missing_conflict = next(
        conflict
        for conflict in report.internal_result.conflicts
        if conflict["type"] == "vlm_review_missing"
    )
    assert "vlm_review_disabled" in missing_conflict["detail"]


def test_pipeline_vlm_b_policy_violation_triggers_one_repair(tmp_path: Path) -> None:
    settings = _settings(tmp_path, vlm_review_enabled=True)
    bad_review = _review_json(key_evidence_ids=["ev-unknown"])
    client = _ReviewScriptedClient([_payload(), bad_review, _review_json()])

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-vlm-b-policy-repair",
        today=TODAY,
    )

    assert len(client.calls) == 3
    repair_prompt = client.calls[2]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "نقض قواعد سیاست" in repair_prompt
    assert "ev-unknown" in repair_prompt
    assert report.vlm_review is not None
    assert report.vlm_review.assessment.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.public_result is not None
    assert report.public_result.status.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result is not None
    assert report.internal_result.verdict.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.analysis_status.value == "COMPLETE"


def test_pipeline_policy_fallback_keeps_suspicion_when_vlm_claims_healthy(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, vlm_review_enabled=True)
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
    client = _ReviewScriptedClient(
        [mismatch_payload, healthy_claim, healthy_claim]
    )

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-vlm-b-fallback",
        today=TODAY,
    )

    assert len(client.calls) == 3
    assert report.vlm_review is None
    assert report.public_result is not None
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result is not None
    assert report.internal_result.verdict.value in {"SUSPICIOUS", "HIGH_SUSPICION"}
    assert report.internal_result.verdict.value != "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.analysis_status.value == "PARTIAL"
    assert report.internal_result.review_required is True
    assert report.internal_result.vlm_review is None
    assert any(
        conflict["type"] == "vlm_review_missing"
        for conflict in report.internal_result.conflicts
    )


def test_file_path_input_autogenerates_run_id_and_records_filename(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    image_path = tmp_path / "factor.jpg"
    image_path.write_bytes(_invoice_image())

    report = run_analysis(
        AnalysisRequest(file_path=image_path),
        settings=settings,
        client=_ScriptedClient(_payload()),
        today=TODAY,
    )

    assert re.fullmatch(r"[A-Za-z0-9_-]+", report.run_id)
    entries = PhashArchive(settings.archive_path).entries()
    assert [entry.doc_id for entry in entries] == [report.run_id]
    assert entries[0].filename == "factor.jpg"
    assert (settings.artifacts_dir / report.run_id / "heatmap.png").exists()
    assert (settings.artifacts_dir / report.run_id / "overlay.png").exists()
    assert (settings.artifacts_dir / report.run_id / "report.json").exists()
    assert report.layer4.date_valid is True
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"


def test_mismatched_invoice_is_rejected_by_strict_floor(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = _payload(unit_price="100.00", line_total="300.00", declared_total="250.00")
    request = AnalysisRequest(
        file_bytes=_invoice_image(),
        declared_total=Decimal("250.00"),
        declared_date=CLEAN_DATE,
    )

    report = run_analysis(
        request,
        settings=settings,
        client=_ScriptedClient(payload),
        run_id="run-mismatch",
        today=TODAY,
    )

    assert report.layer4.status is LayerStatus.WARNING
    assert report.layer4.math_ok is False
    assert report.layer4.items_subtotal_diff == Decimal("50.00")
    assert report.layer4.subtotal_payable_diff is None
    assert report.layer4.claim_document_diff is None
    codes = {finding.code for finding in report.layer4.findings}
    assert {"L4_LINE_TOTAL_MISMATCH", "L4_TOTAL_MISMATCH"} <= codes
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert report.internal_result.analysis_status.value == "PARTIAL"
    assert "- وضعیت کاربر: در حال بررسی" in report.plain_report_fa
    assert "- نتیجه داخلی: مشکوک" in report.plain_report_fa
    assert "- جمع‌های فاکتور: جمع‌های فاکتور ناسازگار است." in report.plain_report_fa
    assert "- اختلاف جمع اقلام: ۵۰" in report.plain_report_fa
    for finding in report.layer4.findings:
        if finding.code in {"L4_LINE_TOTAL_MISMATCH", "L4_TOTAL_MISMATCH"}:
            assert "نشانه احتمال دست‌کاری مبلغ در سند" in finding.detail_fa
    assert not hasattr(report.layer4, "weights_used")


def test_tdata_style_comma_amounts_and_deleted_zero_end_in_reject_without_repair(
    tmp_path: Path,
) -> None:
    """Regression for real receipt runs: Groq returned comma-grouped amounts and
    a visually deleted zero turned 34,000,000 into the printed 34,000,00."""
    settings = _settings(tmp_path, vlm_api_key="sk-test-never-leaked-123456")
    payload = json.dumps(
        {
            "extraction": {
                "vendor_name": "رستوران نمونه",
                "invoice_number": "21",
                "issue_date_raw": "1403/07/12",
                "items": [
                    {
                        "description": "سالاد سزار فیله سوخاری",
                        "quantity": "1",
                        "unit_price": "5,250,000",
                        "line_total": "5,250,000",
                    },
                    {
                        "description": "پیتزا سزار",
                        "quantity": "2",
                        "unit_price": "17,000,000",
                        "line_total": "34,000,00",
                    },
                    {
                        "description": "نوشابه اسپرایت",
                        "quantity": "1",
                        "unit_price": "210,000",
                        "line_total": "210,000",
                    },
                ],
                "declared_total": "9,460,000",
                "stamps": [],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )
    client = _ScriptedClient(payload)
    request = AnalysisRequest(
        file_bytes=_invoice_image(),
        declared_date="1403/07/12",
    )

    report = run_analysis(
        request,
        settings=settings,
        client=client,
        run_id="run-tdata-style",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert len(client.calls) == 1
    extraction = report.layer3.extraction
    assert extraction is not None
    assert extraction.items[1].line_total == Decimal("3400000")
    assert extraction.items[1].unit_price == Decimal("17000000")
    assert extraction.declared_total == Decimal("9460000")
    assert report.layer4.math_ok is False
    codes = {finding.code for finding in report.layer4.findings}
    assert {"L4_LINE_TOTAL_MISMATCH", "L4_TOTAL_MISMATCH"} <= codes
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert "- نتیجه داخلی: مشکوک" in report.plain_report_fa
    finding = next(
        item for item in report.layer4.findings if item.code == "L4_LINE_TOTAL_MISMATCH"
    )
    assert "نشانه احتمال دست‌کاری مبلغ در سند" in finding.detail_fa
    report_text = (settings.artifacts_dir / "run-tdata-style" / "report.json").read_text(
        encoding="utf-8"
    )
    assert "sk-test-never-leaked-123456" not in report_text
    stored = json.loads(report_text)
    assert "decision" not in stored
    assert stored["internal_result"]["verdict"] == "SUSPICIOUS"


def test_tampered_pharmacy_prescription_is_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = json.dumps(
        {
            "extraction": {
                "document_type": "medical_prescription",
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "RX-77",
                "issue_date_raw": CLEAN_DATE,
                "items": [
                    {
                        "description": "قرص A",
                        "quantity": "2",
                        "unit_price": "100,000",
                        "line_total": "200,000",
                        "insurance_share": "140,000",
                        "patient_share": "60,000",
                    },
                    {
                        "description": "شربت B",
                        "quantity": "1",
                        "unit_price": "150,000",
                        "line_total": "150,000",
                        "insurance_share": "105,000",
                        "patient_share": "45,000",
                    },
                ],
                "subtotal": "350,000",
                "tax_and_fees": "10,000",
                "insurance_share": "245,000",
                "payable_total": "165,000",
                "declared_total": None,
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )
    request = AnalysisRequest(
        file_bytes=_invoice_image(), declared_total=Decimal("115000")
    )

    report = run_analysis(
        request,
        settings=settings,
        client=_ScriptedClient(payload),
        run_id="run-pharmacy-tampered",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.layer4.math_ok is False
    codes = {finding.code for finding in report.layer4.findings}
    assert "L4_TOTAL_MISMATCH" in codes
    finding = next(f for f in report.layer4.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.severity.value == "high"
    assert "نشانه احتمال دست‌کاری مبلغ در سند" in finding.detail_fa
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert "- نتیجه داخلی: مشکوک" in report.plain_report_fa
    assert "- جمع‌های فاکتور: جمع‌های فاکتور ناسازگار است." in report.plain_report_fa


def test_healthy_pharmacy_prescription_is_not_flagged_without_review(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = json.dumps(
        {
            "extraction": {
                "document_type": "medical_prescription",
                "vendor_name": "داروخانه نمونه",
                "issue_date_raw": CLEAN_DATE,
                "items": [
                    {
                        "description": "قرص A",
                        "quantity": "2",
                        "unit_price": "100000",
                        "line_total": "200000",
                        "insurance_share": "140000",
                        "patient_share": "60000",
                    },
                    {
                        "description": "شربت B",
                        "quantity": "1",
                        "unit_price": "150000",
                        "line_total": "150000",
                        "insurance_share": "105000",
                        "patient_share": "45000",
                    },
                ],
                "subtotal": "350000",
                "tax_and_fees": "10000",
                "insurance_share": "245000",
                "payable_total": "115000",
                "declared_total": None,
                "stamps": [],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )
    request = AnalysisRequest(
        file_bytes=_invoice_image(),
        declared_total=Decimal("115000"),
        declared_date=CLEAN_DATE,
    )

    report = run_analysis(
        request,
        settings=settings,
        client=_ScriptedClient(payload),
        run_id="run-pharmacy-clean",
        today=TODAY,
    )

    assert report.layer4.math_ok is True
    assert report.layer4.findings == []
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert "L4_TOTAL_MISMATCH" not in {finding.code for finding in report.findings}


def test_police_report_is_manual_review_not_approve(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = json.dumps(
        {
            "extraction": {
                "document_type": "police_report",
                "vendor_name": "راهور انتظامی",
                "issue_date_raw": CLEAN_DATE,
                "items": [],
                "declared_total": None,
                "stamps": ["مهر پلیس"],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )

    report = run_analysis(
        AnalysisRequest(file_bytes=_invoice_image()),
        settings=settings,
        client=_ScriptedClient(payload),
        run_id="run-police",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.layer4.status is LayerStatus.WARNING
    assert report.layer4.math_ok is True
    finding = next(
        f for f in report.layer4.findings if f.code == "L4_NON_FINANCIAL_DOCUMENT"
    )
    assert finding.severity.value == "info"
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.public_result.status.value != "NO_SIGNIFICANT_SIGNAL"
    assert "- نتیجه داخلی: نتیجه‌گیری نامشخص" in report.plain_report_fa


def test_mixed_numeral_script_in_extraction_requires_review(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = json.loads(_payload())
    payload["extraction"]["holder_name"] = "سارا محمدی"
    payload["extraction"]["national_id_raw"] = "۰۴۹۹۳۷۰۸۹۹"
    client = _ScriptedClient(json.dumps(payload, ensure_ascii=False))

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-script-mismatch",
        today=TODAY,
    )

    assert report.layer3.extraction is not None
    assert report.layer3.extraction.national_id_raw == "۰۴۹۹۳۷۰۸۹۹"
    finding = next(
        f for f in report.findings if f.code == "L4_NUMERAL_SCRIPT_MISMATCH"
    )
    assert finding.severity.value == "high"
    assert finding.layer == 4
    assert "L4_NATIONAL_ID_INVALID" not in {f.code for f in report.findings}
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert "ناهمگونی خط ارقام در فیلدهای سند" in report.plain_report_fa


def test_mixed_numeral_script_plus_vlm_b_visual_review_never_approves(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, vlm_review_enabled=True)
    payload = json.loads(_payload())
    payload["extraction"]["holder_name"] = "سارا محمدی"
    payload["extraction"]["national_id_raw"] = "۰۴۹۹۳۷۰۸۹۹"
    review = _review_json(
        assessment="SUSPICIOUS",
        summary_fa=(
            "کد ملی با خط متفاوت است و در بررسی بصری، فونت نام بیمه‌شده "
            "ناهمگون به نظر می‌رسد."
        ),
        key_evidence_ids=["ev-l4-1"],
        recommended_public_action="UNDER_REVIEW",
        recommended_internal_priority="MEDIUM",
    )
    client = _ReviewScriptedClient(
        [json.dumps(payload, ensure_ascii=False), review]
    )

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-name-script-fraud",
        today=TODAY,
    )

    assert report.layer4.math_ok is True
    codes = {finding.code for finding in report.findings}
    assert "L4_NUMERAL_SCRIPT_MISMATCH" in codes
    assert "L3_NAME_FONT_MISMATCH" not in codes
    assert "L3_NUMERAL_SCRIPT_INCONSISTENCY" not in codes
    assert report.vlm_review is not None
    assert "فونت نام" in report.vlm_review.summary_fa
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert "- نتیجه داخلی: مشکوک" in report.plain_report_fa


def test_second_identical_upload_is_flagged_and_requires_review(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    first_request = _request(claim_id="CLM-100")
    second_request = _request(claim_id="CLM-101")
    client = _ScriptedClient(_payload())

    first = run_analysis(
        first_request, settings=settings, client=client, run_id="run-1", today=TODAY
    )
    second = run_analysis(
        second_request, settings=settings, client=client, run_id="run-2", today=TODAY
    )

    assert first.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert second.layer0.duplicate_candidates
    candidate = second.layer0.duplicate_candidates[0]
    assert candidate.doc_id == "run-1"
    assert candidate.hamming_distance == 0
    assert "L0_DUPLICATE_CANDIDATE" in {f.code for f in second.layer0.findings}
    assert second.public_result.status.value == "UNDER_REVIEW"
    assert second.internal_result.verdict.value == "SUSPICIOUS"
    assert "- نتیجه داخلی: مشکوک" in second.plain_report_fa
    assert "فاکتور مشابه در آرشیو پیدا شد" in second.plain_report_fa
    duplicate_item = next(
        item
        for item in second.evidence_package.classical_evidence
        if item.code == "L0_DUPLICATE_CANDIDATE"
    )
    assert duplicate_item.evidence_kind is EvidenceKind.ARCHIVE_MATCH
    entries = PhashArchive(settings.archive_path).entries()
    assert [entry.doc_id for entry in entries] == ["run-1", "run-2"]
    assert [entry.claim_id for entry in entries] == ["CLM-100", "CLM-101"]


def test_same_claim_reupload_is_not_duplicate_and_archives_once(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request = _request(claim_id="CLM-100")
    client = _ScriptedClient(_payload())

    first = run_analysis(
        request, settings=settings, client=client, run_id="run-1", today=TODAY
    )
    second = run_analysis(
        request, settings=settings, client=client, run_id="run-2", today=TODAY
    )

    assert first.layer0.duplicate_candidates == []
    assert second.layer0.duplicate_candidates == []
    assert second.public_result.status.value == first.public_result.status.value
    assert second.internal_result.verdict.value == "INCONCLUSIVE"
    assert "L0_DUPLICATE_CANDIDATE" not in {f.code for f in second.findings}
    entries = PhashArchive(settings.archive_path).entries()
    assert [entry.doc_id for entry in entries] == ["run-1"]
    assert entries[0].claim_id == "CLM-100"


def test_reupload_without_claim_id_flags_duplicate_but_does_not_accumulate(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    request = AnalysisRequest(
        file_bytes=_invoice_image(),
        declared_total=CLEAN_TOTAL,
        declared_date=CLEAN_DATE,
    )
    client = _ScriptedClient(_payload())

    first = run_analysis(
        request, settings=settings, client=client, run_id="run-1", today=TODAY
    )
    second = run_analysis(
        request, settings=settings, client=client, run_id="run-2", today=TODAY
    )

    assert first.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert [(c.doc_id, c.hamming_distance) for c in second.layer0.duplicate_candidates] == [
        ("run-1", 0)
    ]
    assert second.public_result.status.value == "UNDER_REVIEW"
    assert second.internal_result.verdict.value == "SUSPICIOUS"
    entries = PhashArchive(settings.archive_path).entries()
    assert [entry.doc_id for entry in entries] == ["run-1"]
    assert entries[0].claim_id is None


class _QueueClient(VLMClient):
    is_mock = False
    model = "queue-vlm"

    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        item = self._responses[min(self.calls, len(self._responses) - 1)]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return item


def test_vlm_a_trace_contains_only_extraction_call(tmp_path: Path) -> None:
    settings = _settings(tmp_path, store_raw_vlm=True)
    main_payload = json.loads(_payload())
    main_payload["extraction"]["holder_name"] = "سارا محمدی"
    main_payload["extraction"]["national_id_raw"] = "۰۴۹۹۳۷۰۸۹۹"
    client = _QueueClient([json.dumps(main_payload, ensure_ascii=False)])

    report = run_analysis(
        _request(claim_id="CLM-SCRIPT"),
        settings=settings,
        client=client,
        run_id="run-script",
        today=TODAY,
    )

    assert client.calls == 1
    assert report.layer3.subcheck_status == {}
    assert "L3_NUMERAL_SCRIPT_INCONSISTENCY" not in {
        finding.code for finding in report.findings
    }
    raw_path = settings.artifacts_dir / "run-script" / "vlm_raw.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    assert [call["stage"] for call in raw["calls"]] == ["main"]


def test_vlm_raw_artifact_is_written_and_sanitized(tmp_path: Path) -> None:
    secret = "custom-secret-value-987654"
    google_shape = "AIza" + "B" * 35
    settings = _settings(tmp_path, vlm_api_key=secret, store_raw_vlm=True)
    payload_data = json.loads(_payload())
    payload_data["extraction"]["stamps"] = [
        f"echo {secret} api_key=plain123 {google_shape}"
    ]
    payload = json.dumps(payload_data, ensure_ascii=False)

    report = run_analysis(
        _request(),
        settings=settings,
        client=_ScriptedClient(payload),
        run_id="run-raw-artifact",
        today=TODAY,
    )

    raw_path = settings.artifacts_dir / "run-raw-artifact" / "vlm_raw.json"
    assert raw_path.is_file()
    raw_text = raw_path.read_text(encoding="utf-8")
    assert secret not in raw_text
    assert google_shape not in raw_text
    assert "plain123" not in raw_text
    data = json.loads(raw_text)
    assert data["run_id"] == "run-raw-artifact"
    assert data["model"] == "scripted-vlm"
    assert data["mock"] is False
    assert data["latency_ms"] == report.layer3.latency_ms
    assert [call["stage"] for call in data["calls"]] == ["main"]
    assert "***" in data["calls"][0]["response_text"]


def test_vlm_raw_artifact_records_sanitized_error_on_vlm_failure(
    tmp_path: Path,
) -> None:
    secret = "custom-secret-value-987654"
    settings = _settings(tmp_path, vlm_api_key=secret, store_raw_vlm=True)
    client = _ScriptedClient(VLMError(f"provider rejected {secret}"))

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-raw-error",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.ERROR
    raw_path = settings.artifacts_dir / "run-raw-error" / "vlm_raw.json"
    assert raw_path.is_file()
    raw_text = raw_path.read_text(encoding="utf-8")
    assert secret not in raw_text
    data = json.loads(raw_text)
    assert data["calls"][0]["stage"] == "main"
    assert "***" in data["calls"][0]["error"]


def test_raw_vlm_off_by_default_masks_pii_when_enabled_and_prunes_old_artifacts(
    tmp_path: Path,
) -> None:
    artifacts = tmp_path / "artifacts"
    old_dir = artifacts / "old-run"
    old_dir.mkdir(parents=True)
    (old_dir / "report.json").write_text("{}", encoding="utf-8")
    old_ts = 1_700_000_000.0
    os.utime(old_dir / "report.json", (old_ts, old_ts))
    os.utime(old_dir, (old_ts, old_ts))
    pii_payload = json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "holder_name": "سارا محمدی",
                "national_id_raw": "۰۴۹۹۳۷۰۸۹۹",
                "invoice_number": "A-123",
                "issue_date_raw": CLEAN_DATE,
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "2",
                        "unit_price": "125000.50",
                        "line_total": "250001.00",
                    }
                ],
                "declared_total": "250001.00",
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )

    default_settings = _settings(
        tmp_path,
        artifacts_dir=artifacts,
        archive_path=tmp_path / "default-archive.json",
        vlm_typography_check=False,
    )
    default_report = run_analysis(
        _request(),
        settings=default_settings,
        client=_ScriptedClient(pii_payload),
        run_id="run-default-privacy",
        today=TODAY,
    )

    assert not (artifacts / "run-default-privacy" / "vlm_raw.json").exists()
    assert not old_dir.exists()
    assert default_report.layer3.extraction is not None
    assert default_report.layer3.extraction.holder_name == "سارا محمدی"
    for stored_path in (
        artifacts / "run-default-privacy" / "report.json",
    ):
        stored_text = stored_path.read_text(encoding="utf-8")
        for sensitive in (
            "سارا محمدی",
            "۰۴۹۹۳۷۰۸۹۹",
            "قرص استامینوفن",
            "بیمار سارا محمدی",
            "مهر داروخانه",
            "داروخانه نمونه",
        ):
            assert sensitive not in stored_text
        stored_json = json.loads(stored_text)
        assert stored_json["layer3"]["extraction"]["holder_name"] == "***"
        assert stored_json["layer3"]["extraction"]["national_id_raw"] == "۰۴۹*****۹۹"
        assert (
            stored_json["layer3"]["extraction"]["items"][0]["description"] == "***"
        )
        assert "narrative_fa" not in stored_json["layer3"]
        assert "سارا محمدی" not in stored_json["plain_report_fa"]

    opt_in_settings = _settings(
        tmp_path,
        artifacts_dir=artifacts,
        archive_path=tmp_path / "optin-archive.json",
        store_raw_vlm=True,
        vlm_typography_check=False,
    )
    run_analysis(
        _request(),
        settings=opt_in_settings,
        client=_ScriptedClient(pii_payload),
        run_id="run-optin-privacy",
        today=TODAY,
    )

    raw_text = (
        artifacts / "run-optin-privacy" / "vlm_raw.json"
    ).read_text(encoding="utf-8")
    for sensitive in (
        "سارا محمدی",
        "۰۴۹۹۳۷۰۸۹۹",
        "قرص استامینوفن",
        "بیمار سارا محمدی",
        "مهر داروخانه",
    ):
        assert sensitive not in raw_text
    raw_data = json.loads(raw_text)
    response = json.loads(raw_data["calls"][0]["response_text"])
    assert response["extraction"]["holder_name"] == "***"
    assert response["extraction"]["vendor_name"] == "***"
    assert response["extraction"]["national_id_raw"] == "۰۴۹*****۹۹"
    assert response["extraction"]["items"][0]["description"] == "***"
    assert response["extraction"]["items"][0]["line_total"] == "250001.00"
    assert response["extraction"]["stamps"] == ["***"]
    assert "narrative_fa" not in response


def test_failed_vlm_analysis_is_not_archived(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = _ScriptedClient(VLMError("429 rate limit"))

    report = run_analysis(
        _request(claim_id="CLM-FAIL"),
        settings=settings,
        client=client,
        run_id="run-failed",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.ERROR
    assert report.layer3.extraction is None
    assert not settings.archive_path.exists()


def test_blurry_image_requires_resubmit(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request = AnalysisRequest(
        file_bytes=_invoice_image(lines=False),
        declared_total=CLEAN_TOTAL,
        declared_date=CLEAN_DATE,
    )

    report = run_analysis(
        request,
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-blur",
        today=TODAY,
    )

    assert report.layer0.is_blurry is True
    assert report.layer0.status is LayerStatus.WARNING
    assert "L0_BLURRY" in {finding.code for finding in report.layer0.findings}
    assert report.layer4.status is LayerStatus.OK
    assert report.public_result.status.value == "RESUBMIT_REQUIRED"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert "کیفیت تصویر پایین است" in report.plain_report_fa
    assert "- وضعیت کاربر: نیاز به ارسال تصویر واضح‌تر" in report.plain_report_fa


def test_vlm_failure_degrades_to_error_and_marks_analysis_insufficient(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    client = _ScriptedClient(VLMError("offline"))
    request = AnalysisRequest(
        file_bytes=_invoice_image(),
        declared_total=Decimal("100000"),
        declared_date=CLEAN_DATE,
    )

    report = run_analysis(
        request,
        settings=settings,
        client=client,
        run_id="run-vlm-error",
        today=TODAY,
    )

    assert len(client.calls) == 1
    assert report.layer3.status is LayerStatus.ERROR
    assert report.layer3.extraction is None
    assert report.layer3.findings == []
    assert report.layer4.status is LayerStatus.OK
    assert report.layer4.math_ok is None
    assert report.layer4.items_subtotal_diff is None
    assert report.layer4.subtotal_payable_diff is None
    assert report.layer4.claim_document_diff is None
    assert report.layer4.date_valid is True
    assert not hasattr(report.layer4, "weights_used")
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.internal_result.analysis_status.value == "INSUFFICIENT"
    assert not report.public_result.status.value == "NO_SIGNIFICANT_SIGNAL"
    assert "روایت مشاهدات سند" not in report.plain_report_fa
    error_line = next(
        line for line in report.plain_report_fa.splitlines() if line.startswith("توجه:")
    )
    assert error_line == "توجه: این بررسی‌ها با خطا مواجه شدند: استخراج VLM"


def test_vlm_429_error_without_claims_never_approves(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = _ScriptedClient(VLMError("Error code: 429 - rate limit exceeded"))
    request = AnalysisRequest(file_bytes=_invoice_image())

    report = run_analysis(
        request,
        settings=settings,
        client=client,
        run_id="run-429",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.ERROR
    assert report.layer4.status is LayerStatus.SKIPPED
    assert report.layer4.math_ok is None
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert "- وضعیت کاربر: موقتاً در دسترس نیست" in report.plain_report_fa


@pytest.mark.parametrize(
    ("layer_index", "module_name", "error_label"),
    [
        (0, "layer0_quality", "کیفیت تصویر"),
        (1, "layer1_metadata", "متادیتا"),
        (2, "layer2_pixel", "تحلیل پیکسلی"),
        (3, "layer3_vlm", "استخراج VLM"),
        (4, "layer4_audit", "ممیزی ریاضی/تاریخ"),
    ],
)
def test_layer_failure_is_isolated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    layer_index: int,
    module_name: str,
    error_label: str,
) -> None:
    settings = _settings(tmp_path)
    module = getattr(pipeline, module_name)
    function_name = "audit" if layer_index == 4 else "analyze"
    monkeypatch.setattr(module, function_name, _boom)
    client = _ScriptedClient(_payload())

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id=f"run-err-{layer_index}",
        today=TODAY,
    )

    layers = (report.layer0, report.layer1, report.layer2, report.layer3, report.layer4)
    assert layers[layer_index].status is LayerStatus.ERROR
    for index, layer in enumerate(layers):
        if index != layer_index:
            assert layer.status is not LayerStatus.ERROR
    assert set(report.durations_ms) == {f"layer{index}" for index in range(5)}
    error_line = next(
        line for line in report.plain_report_fa.splitlines() if line.startswith("توجه:")
    )
    assert error_line == f"توجه: این بررسی‌ها با خطا مواجه شدند: {error_label}"
    assert report.public_result is not None
    assert report.internal_result is not None
    assert AnalysisReport.model_validate_json(report.model_dump_json()) == report

    if layer_index == 0:
        assert report.layer0.phash_hex == "0" * 16
        assert not settings.archive_path.exists()
        prompt = client.calls[0]["user_prompt"]
        assert "بررسی کیفیت تصویر انجام نشد." not in prompt
        assert "کیفیت تصویر" not in prompt
    elif layer_index == 1:
        assert "- وضعیت متادیتا: نامشخص (خطا در بررسی متادیتا)" in report.plain_report_fa
        assert "متادیتا" not in client.calls[0]["user_prompt"]
    elif layer_index == 2:
        prompt = client.calls[0]["user_prompt"]
        assert "تحلیل پیکسلی انجام نشد." not in prompt
        assert "- تحلیل پیکسلی:" not in prompt
    assert not hasattr(report.layer4, "weights_used")


def test_mock_mode_default_uses_mock_vlm_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("OpenAI-compatible client must not be built in mock mode")

    monkeypatch.setattr(vlm_factory, "OpenAICompatibleVLMClient", _forbidden)
    image = _invoice_image()
    sidecar_dir = tmp_path / "sidecars"
    sidecar_dir.mkdir()
    digest = hashlib.sha256(image).hexdigest()
    (sidecar_dir / f"{digest}.vlm-a.mock.json").write_text(
        _payload(), encoding="utf-8"
    )
    settings = _settings(tmp_path, vlm_mock_sidecar_dir=sidecar_dir)

    report = run_analysis(
        AnalysisRequest(file_bytes=image, claim_id="CLM-MOCK"),
        settings=settings,
        run_id="run-mock",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.mock is True
    assert report.layer3.model == "mock-vlm"
    assert report.layer3.extraction is not None
    assert report.layer3.extraction.field_metadata["payable_total"].read_status.value == "READABLE"
    assert "visual_anomalies" not in report.layer3.extraction.model_dump()
    assert "مشاهدات بصری اولیهٔ VLM-A" not in report.plain_report_fa
    assert report.plain_report_fa.splitlines()[1] == "شناسه ادعا: CLM-MOCK"
    assert AnalysisReport.model_validate_json(report.model_dump_json()) == report


def test_mock_mode_missing_vlm_b_sidecar_records_explicit_review_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("OpenAI-compatible client must not be built in mock mode")

    monkeypatch.setattr(vlm_factory, "OpenAICompatibleVLMClient", _forbidden)
    image = _invoice_image()
    sidecar_dir = tmp_path / "sidecars"
    sidecar_dir.mkdir()
    digest = hashlib.sha256(image).hexdigest()
    (sidecar_dir / f"{digest}.vlm-a.mock.json").write_text(
        _payload(), encoding="utf-8"
    )
    settings = _settings(
        tmp_path,
        vlm_mock_sidecar_dir=sidecar_dir,
        vlm_review_enabled=True,
    )

    report = run_analysis(
        AnalysisRequest(file_bytes=image, claim_id="CLM-MOCK-NO-B"),
        settings=settings,
        run_id="run-mock-missing-b",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.vlm_review is None
    assert report.public_result.status.value != "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.vlm_review_model == "mock-vlm"
    assert report.vlm_review_mock is True
    missing = next(
        conflict
        for conflict in report.internal_result.conflicts
        if conflict["type"] == "vlm_review_missing"
    )
    assert "mock vlm-b sidecar not found" in missing["detail"]


def test_mock_mode_missing_sidecar_fails_softly_without_fabricated_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("OpenAI-compatible client must not be built in mock mode")

    monkeypatch.setattr(vlm_factory, "OpenAICompatibleVLMClient", _forbidden)
    settings = _settings(tmp_path, vlm_mock_sidecar_dir=tmp_path / "empty-sidecars")

    report = run_analysis(
        AnalysisRequest(file_bytes=_invoice_image(), claim_id="CLM-NO-SIDECAR"),
        settings=settings,
        run_id="run-mock-missing-sidecar",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.ERROR
    assert report.layer3.extraction is None
    assert report.layer3.mock is True
    assert report.layer3.model == "mock-vlm"
    assert report.layer4.status is LayerStatus.SKIPPED
    assert report.layer4.math_ok is None
    assert report.layer4.findings == []
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert not any(
        finding.layer in (3, 4) for finding in report.findings
    )
    assert not settings.archive_path.exists()


def test_mock_disabled_without_credentials_raises_before_layers(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        vlm_mock_mode=False,
        vlm_base_url="",
        vlm_api_key=None,
        vlm_model="",
    )

    with pytest.raises(ValueError, match="VLM configuration incomplete") as excinfo:
        run_analysis(_request(), settings=settings, run_id="run-config", today=TODAY)

    message = str(excinfo.value)
    assert "FRAUDGUARD_VLM_BASE_URL" in message
    assert "FRAUDGUARD_VLM_API_KEY" in message
    assert "FRAUDGUARD_VLM_MODEL" in message
    assert not settings.archive_path.exists()
    assert not settings.artifacts_dir.exists()


def test_real_client_is_built_from_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    class _FakeRealClient(VLMClient):
        is_mock = False

        def __init__(
            self,
            *,
            base_url: str,
            api_key: str,
            model: str,
            timeout: float,
            max_retries: int,
            max_tokens: int,
        ) -> None:
            captured.update(
                base_url=base_url,
                api_key=api_key,
                model=model,
                timeout=timeout,
                max_retries=max_retries,
                max_tokens=max_tokens,
            )
            self.model = model

        def complete(
            self,
            *,
            image_bytes: bytes,
            mime_type: str,
            system_prompt: str,
            user_prompt: str,
        ) -> str:
            return _payload()

    monkeypatch.setattr(vlm_factory, "OpenAICompatibleVLMClient", _FakeRealClient)
    settings = _settings(
        tmp_path,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key="test-key",
        vlm_model="test-model",
        vlm_timeout_seconds=12.5,
        vlm_max_retries=0,
        vlm_max_tokens=3072,
    )

    report = run_analysis(_request(), settings=settings, run_id="run-real", today=TODAY)

    assert captured == {
        "base_url": "https://example.invalid/v1",
        "api_key": "test-key",
        "model": "test-model",
        "timeout": 12.5,
        "max_retries": 0,
        "max_tokens": 3072,
    }
    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.model == "test-model"
    assert report.layer3.mock is False


def test_real_client_class_from_settings_is_used_when_mock_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def fake_complete(
        self: OpenAICompatibleVLMClient,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        calls.append((self.model, mime_type))
        return _payload()

    monkeypatch.setattr(OpenAICompatibleVLMClient, "complete", fake_complete)
    settings = _settings(
        tmp_path,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key="test-key",
        vlm_model="test-model",
    )

    report = run_analysis(
        _request(), settings=settings, run_id="run-real-class", today=TODAY
    )

    assert calls == [("test-model", "image/jpeg")]
    assert report.layer3.model == "test-model"
    assert report.layer3.mock is False
    assert report.layer3.status is LayerStatus.OK


def test_role_specific_clients_route_extraction_to_vlm_a_and_review_to_vlm_b(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fraudguard.vlm.reviewer import VLM_B_SYSTEM_PROMPT

    instances = []

    class _RoleClient(VLMClient):
        is_mock = False

        def __init__(
            self,
            *,
            base_url: str,
            api_key: str,
            model: str,
            timeout: float,
            max_retries: int,
            max_tokens: int,
        ) -> None:
            self.model = model
            self.base_url = base_url
            self.api_key = api_key
            self.calls: list[dict[str, object]] = []
            instances.append(self)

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
            if self.model == "strong-vlm-a":
                return _payload()
            return _review_json()

    monkeypatch.setattr(vlm_factory, "OpenAICompatibleVLMClient", _RoleClient)
    settings = _settings(
        tmp_path,
        vlm_mock_mode=False,
        vlm_review_enabled=True,
        store_raw_vlm=True,
        vlm_base_url="https://base.invalid/v1",
        vlm_api_key="base-secret-key",
        vlm_model="base-model",
        vlm_a_model="strong-vlm-a",
        vlm_b_base_url="https://b.invalid/v1",
        vlm_b_api_key="b-secret-key",
        vlm_b_model="cheap-vlm-b",
    )

    report = run_analysis(
        _request(), settings=settings, run_id="run-role-clients", today=TODAY
    )

    assert [client.model for client in instances] == ["strong-vlm-a", "cheap-vlm-b"]
    client_a, client_b = instances
    assert client_a.base_url == "https://base.invalid/v1"
    assert client_a.api_key == "base-secret-key"
    assert client_b.base_url == "https://b.invalid/v1"
    assert client_b.api_key == "b-secret-key"
    assert len(client_a.calls) == 1
    assert len(client_b.calls) == 1
    assert client_a.calls[0]["mime_type"] == "image/jpeg"
    assert client_b.calls[0]["mime_type"] == "image/png"
    assert client_b.calls[0]["system_prompt"] == VLM_B_SYSTEM_PROMPT
    assert report.layer3.model == "strong-vlm-a"
    assert report.vlm_review is not None
    assert report.vlm_review.assessment.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.public_result is not None
    assert report.public_result.status.value == "NO_SIGNIFICANT_SIGNAL"
    raw_artifact = json.loads(
        (settings.artifacts_dir / "run-role-clients" / "vlm_raw.json").read_text(
            encoding="utf-8"
        )
    )
    main_call = next(call for call in raw_artifact["calls"] if call["stage"] == "main")
    review_call = next(
        call for call in raw_artifact["calls"] if call["stage"] == "review"
    )
    assert main_call["model"] == "strong-vlm-a"
    assert review_call["model"] == "cheap-vlm-b"


def test_injected_client_receives_png_and_no_classical_context(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    png = _invoice_image("PNG")
    client = _ScriptedClient(_payload())

    report = run_analysis(
        AnalysisRequest(
            file_bytes=png,
            declared_total=CLEAN_TOTAL,
            declared_date=CLEAN_DATE,
        ),
        settings=settings,
        client=client,
        run_id="run-png",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["image_bytes"] == png
    assert call["mime_type"] == "image/png"
    user_prompt = call["user_prompt"]
    assert "خلاصه شواهد لایه‌های ۰، ۱ و ۲" not in user_prompt
    assert "- کیفیت تصویر:" not in user_prompt
    assert "- تحلیل پیکسلی:" not in user_prompt
    assert "- متادیتا:" not in user_prompt
    assert "وضعیت متادیتا=" not in user_prompt
    assert "pixel_risk" not in user_prompt


def test_invalid_image_raises_without_side_effects(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    with pytest.raises(UnreadableImageError):
        run_analysis(
            AnalysisRequest(file_bytes=b"not-an-image"),
            settings=settings,
            client=_ScriptedClient(_payload()),
            run_id="run-bad-image",
        )

    assert not settings.archive_path.exists()
    assert not settings.artifacts_dir.exists()


def test_missing_file_raises_without_side_effects(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    with pytest.raises(FileNotFoundError):
        run_analysis(
            AnalysisRequest(file_path=tmp_path / "missing.jpg"),
            settings=settings,
            client=_ScriptedClient(_payload()),
            run_id="run-missing",
        )

    assert not settings.archive_path.exists()
    assert not settings.artifacts_dir.exists()


@pytest.mark.parametrize("run_id", ["", "bad/run", "run with space", "الف"])
def test_invalid_run_id_rejected_before_side_effects(tmp_path: Path, run_id: str) -> None:
    settings = _settings(tmp_path)

    with pytest.raises(ValueError, match=r"run_id must match \[A-Za-z0-9_-\]\+"):
        run_analysis(
            _request(),
            settings=settings,
            client=_ScriptedClient(_payload()),
            run_id=run_id,
            today=TODAY,
        )

    assert not settings.archive_path.exists()
    assert not settings.artifacts_dir.exists()


def test_legacy_risk_threshold_does_not_create_decision_path(
    tmp_path: Path,
) -> None:
    settings = _settings(
        tmp_path,
        risk_threshold_medium=2.0,
        vlm_review_enabled=True,
    )
    client = _ReviewScriptedClient([_payload(), _review_json()])

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-threshold",
        today=TODAY,
    )

    assert report.public_result.status.value == "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.verdict.value == "NO_SIGNIFICANT_SIGNAL"
    assert not hasattr(report, "decision")
    assert not hasattr(report, "risk_score")


def test_vlm_context_includes_metadata_and_hotspot_locations() -> None:
    layer0 = Layer0Report(blur_score=200.0, is_blurry=False, phash_hex="0" * 16)
    layer1 = Layer1Report(
        metadata_state=MetadataState.EDITED,
        exif={"Make": "Canon", "Model": "EOS R6", "Software": "Adobe Photoshop 25.0"},
        editor_markers=["Adobe Photoshop"],
        messenger_markers=["WhatsApp"],
        timestamp_anomalies=[
            TimestampAnomaly(
                field="DateTimeOriginal",
                value="2030:01:01 00:00:00",
                reason_fa="زمان در آینده است",
            )
        ],
    )
    layer2 = Layer2Report(
        hotspots=[Hotspot(bbox=(10, 10, 40, 30), score=70.0, method="fusion")],
        pixel_risk=64.5,
    )

    context = pipeline._build_layer3_context(
        layer0, layer1, layer2, image_size=(200, 200)
    )

    assert "ناحیه مشکوک" not in context
    assert "الگوی ناهمگن موضعی" in context
    assert "pixel_risk=64.50" in context
    assert "بالا-چپ" in context
    assert "خودت این نواحی" in context
    assert "وضعیت متادیتا=edited" in context
    assert "دوربین=Canon EOS R6" in context
    assert "نرم‌افزار=Adobe Photoshop 25.0" in context
    assert "نشانه‌های ویرایش=Adobe Photoshop" in context
    assert "نشانه‌های پیام‌رسان=WhatsApp" in context
    assert "DateTimeOriginal: زمان در آینده است" in context


def test_pipeline_does_not_send_layer1_metadata_or_editor_markers_to_vlm(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    img = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(6):
        y = 50 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
        draw.rectangle([30, y - 14, 120, y - 4], fill="black")
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    exif[305] = "Adobe Photoshop 25.0"
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=95, exif=exif)
    client = _ScriptedClient(_payload())

    report = run_analysis(
        AnalysisRequest(file_bytes=buffer.getvalue(), claim_id="CLM-EXIF"),
        settings=settings,
        client=client,
        run_id="run-exif-context",
        today=TODAY,
    )

    assert report.layer1.metadata_state is MetadataState.EDITED
    assert "Adobe Photoshop" in report.layer1.editor_markers
    user_prompt = client.calls[0]["user_prompt"]
    assert "Adobe Photoshop" not in user_prompt
    assert "Canon EOS R6" not in user_prompt
    assert "وضعیت متادیتا=edited" not in user_prompt
    assert "متادیتا" not in user_prompt


def test_vlm_a_visual_anomaly_output_is_rejected_not_turned_into_finding(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    payload = json.loads(_payload())
    payload["visual_anomalies"] = [
        {
            "code": "WHITE_OUT_ERASE",
            "severity": "high",
            "title_fa": "لکه سفید پاک‌کن روی رقم",
            "detail_fa": "لکه سفید روی رقم دوم جدول دیده می‌شود.",
            "location_hint": "ردیف دوم، ستون قیمت کل",
        }
    ]
    client = _ScriptedClient(json.dumps(payload, ensure_ascii=False))

    report = run_analysis(
        _request(),
        settings=settings,
        client=client,
        run_id="run-white-out",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.ERROR
    assert report.layer3.extraction is None
    assert not any(f.code.startswith("L3_") for f in report.findings)
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.public_result.status.value != "NO_SIGNIFICANT_SIGNAL"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert not hasattr(report, "decision")
    assert "لکه سفید پاک‌کن روی رقم" not in report.plain_report_fa


def test_injected_archive_instance_is_used(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    archive = PhashArchive(tmp_path / "custom-archive.json")

    report = run_analysis(
        _request(),
        settings=settings,
        archive=archive,
        client=_ScriptedClient(_payload()),
        run_id="run-archive",
        today=TODAY,
    )

    assert [entry.doc_id for entry in archive.entries()] == ["run-archive"]
    assert not settings.archive_path.exists()
    assert report.layer0.duplicate_candidates == []


def test_pipeline_saves_source_document_metadata_and_can_opt_out(tmp_path: Path) -> None:
    settings = _settings(tmp_path, vlm_typography_check=False)
    source_bytes = _invoice_image()

    report = run_analysis(
        _request(),
        settings=settings,
        client=_ScriptedClient(_payload()),
        run_id="run-doc-keep",
        today=TODAY,
    )

    saved = settings.artifacts_dir / "run-doc-keep" / "document.jpg"
    assert saved.read_bytes() == source_bytes
    assert report.source_document_id == hashlib.sha256(source_bytes).hexdigest()
    assert report.policy_version == "policy-v2"
    assert set(report.prompt_versions) == {
        "vlm_a_extraction",
        "vlm_a_crop_reread",
        "vlm_b_review",
        "typography_locator",
        "typography_comparator",
    }
    assert all(len(value) == 12 for value in report.prompt_versions.values())
    assert report.vlm_review_model is None
    assert report.vlm_review_mock is None

    off_settings = _settings(
        tmp_path,
        artifacts_dir=tmp_path / "artifacts-off",
        archive_path=tmp_path / "archive-off.json",
        store_source_document=False,
        vlm_typography_check=False,
    )
    run_analysis(
        _request(),
        settings=off_settings,
        client=_ScriptedClient(_payload()),
        run_id="run-doc-off",
        today=TODAY,
    )
    assert not (off_settings.artifacts_dir / "run-doc-off" / "document.jpg").exists()
    assert (off_settings.artifacts_dir / "run-doc-off" / "report.json").is_file()

class _QueueScriptedClient(VLMClient):
    is_mock = False

    def __init__(self, responses: list[str | Exception]) -> None:
        self.model = "queue-vlm"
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
        index = len(self.calls)
        if index >= len(self._responses):
            raise AssertionError("unexpected extra VLM call")
        self.calls.append(
            {
                "image_bytes": image_bytes,
                "mime_type": mime_type,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            }
        )
        item = self._responses[index]
        if isinstance(item, Exception):
            raise item
        return item


def _contradiction_reread_payload() -> str:
    return json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "issue_date_raw": "1405/09/27",
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "2",
                        "unit_price": "125000.50",
                        "line_total": "250001.00",
                    }
                ],
                "subtotal": "250001.00",
                "payable_total": "100000.00",
                "stamps": [],
                "handwritten": False,
            },
            "field_metadata": {
                "payable_total": {
                    "value_raw": "100000.00",
                    "value_normalized": "100000.00",
                    "bbox_normalized": [0.2, 0.7, 0.3, 0.1],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                },
                "issue_date_raw": {
                    "value_raw": "1405/09/27",
                    "value_normalized": "1405/09/27",
                    "bbox_normalized": [0.6, 0.1, 0.2, 0.1],
                    "read_status": "AMBIGUOUS",
                    "lineage_id": "vlm-a-extraction",
                },
            },
        },
        ensure_ascii=False,
    )


def test_conditional_crop_reread_adds_lineage_evidence_for_contradiction_and_ambiguity(
    tmp_path: Path,
) -> None:
    issue_reply = json.dumps(
        {
            "value_raw": "1405/09/26",
            "value_normalized": "1405/09/26",
            "read_status": "READABLE",
        },
        ensure_ascii=False,
    )
    payable_reply = json.dumps(
        {
            "value_raw": "100000",
            "value_normalized": "100000.00",
            "read_status": "READABLE",
        },
        ensure_ascii=False,
    )
    client = _QueueScriptedClient(
        [_contradiction_reread_payload(), issue_reply, payable_reply]
    )
    settings = _settings(tmp_path)

    report = run_analysis(
        AnalysisRequest(file_bytes=_invoice_image(), claim_id="CLM-REREAD"),
        settings=settings,
        client=client,
        run_id="run-crop-reread",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.extraction is not None
    assert set(report.layer3.field_rereads) == {"issue_date_raw", "payable_total"}
    issue_reread = report.layer3.field_rereads["issue_date_raw"]
    assert issue_reread.lineage_id == "vlm-a-crop-reread"
    assert issue_reread.bbox_normalized is None
    assert issue_reread.read_status.value == "READABLE"
    original_issue = report.layer3.extraction.field_metadata["issue_date_raw"]
    assert original_issue.read_status.value == "AMBIGUOUS"
    assert original_issue.value_raw == "1405/09/27"
    assert report.layer4.findings

    assert len(client.calls) == 3
    assert client.calls[0]["mime_type"] == "image/jpeg"
    assert client.calls[0]["image_bytes"] == _invoice_image()
    assert [call["mime_type"] for call in client.calls[1:]] == [
        "image/png",
        "image/png",
    ]
    crop_sizes: list[tuple[int, int]] = []
    for call in client.calls[1:]:
        with Image.open(io.BytesIO(call["image_bytes"])) as crop:
            crop_sizes.append(crop.size)
    assert crop_sizes == [(144, 84), (216, 90)]

    package = report.evidence_package
    assert package is not None
    reread_items = [
        item
        for item in package.classical_evidence
        if item.source == "vlm_a_crop_reread"
    ]
    assert [item.evidence_id for item in reread_items] == [
        "ev-l3-reread-1",
        "ev-l3-reread-2",
    ]
    by_field = {item.raw_metrics["field"]: item for item in reread_items}
    issue_item = by_field["issue_date_raw"]
    assert issue_item.code == "L3_FIELD_REREAD_DISAGREEMENT"
    assert issue_item.status is CheckStatus.FOUND
    assert issue_item.severity is Severity.MEDIUM
    assert issue_item.evidence_kind is EvidenceKind.VLM_EXTRACTION
    assert issue_item.lineage_id == "vlm-a-crop-reread"
    assert issue_item.independence_group == "vlm-a-crop-reread"
    assert issue_item.verification_status is VerificationStatus.UNVERIFIED
    assert issue_item.bbox == (216, 26, 72, 26)
    assert issue_item.raw_metrics["crop_bbox"] == [180, 0, 144, 84]
    assert issue_item.raw_metrics["reason"] == "ambiguous_read"
    assert issue_item.raw_metrics["agrees"] is False
    assert issue_item.raw_metrics["reread_value_normalized"] == "1405/09/26"
    payable_item = by_field["payable_total"]
    assert payable_item.code == "L3_FIELD_REREAD_AGREEMENT"
    assert payable_item.status is CheckStatus.PASSED
    assert payable_item.severity is Severity.INFO
    assert payable_item.bbox == (72, 182, 108, 26)
    assert payable_item.raw_metrics["crop_bbox"] == [18, 150, 216, 90]
    assert payable_item.raw_metrics["reason"] == "financial_contradiction"
    assert payable_item.raw_metrics["agrees"] is True
    from fraudguard.policy import _is_strong_item

    assert not any(_is_strong_item(item) for item in reread_items)
    prompt_versions = report.prompt_versions
    assert "vlm_a_crop_reread" in prompt_versions


def test_conditional_crop_reread_failure_keeps_original_extraction(
    tmp_path: Path,
) -> None:
    base_payload = json.loads(_payload())
    base_payload["field_metadata"]["issue_date_raw"] = {
        "value_raw": "1405/09/26",
        "value_normalized": "1405/09/26",
        "bbox_normalized": [0.6, 0.1, 0.2, 0.1],
        "read_status": "AMBIGUOUS",
        "lineage_id": "vlm-a-extraction",
    }
    client = _QueueScriptedClient(
        [json.dumps(base_payload, ensure_ascii=False), VLMError("offline")]
    )
    settings = _settings(tmp_path)

    report = run_analysis(
        AnalysisRequest(file_bytes=_invoice_image(), claim_id="CLM-REREAD-FAIL"),
        settings=settings,
        client=client,
        run_id="run-crop-reread-fail",
        today=TODAY,
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.extraction is not None
    assert report.layer3.field_rereads == {}
    assert (
        report.layer3.extraction.field_metadata["issue_date_raw"].read_status.value
        == "AMBIGUOUS"
    )
    assert [call["mime_type"] for call in client.calls] == ["image/jpeg", "image/png"]
    package = report.evidence_package
    assert package is not None
    assert not any(
        item.source == "vlm_a_crop_reread" for item in package.classical_evidence
    )
    assert report.public_result is not None
    assert report.internal_result is not None


def _typography_test_image() -> bytes:
    from PIL import ImageFont

    try:
        font = ImageFont.load_default(size=28)
    except TypeError:  # pragma: no cover
        font = ImageFont.load_default()
    image = Image.new("RGB", (900, 520), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 20, 880, 500], outline="black", width=2)
    draw.line([(20, 110), (880, 110)], fill="black", width=2)
    texts = [
        "Patient Name: Sara Mohammadi",
        "Doctor Name: Ali Rezaei",
        "Invoice No: 12345",
        "Total Amount: 250000",
    ]
    y = 45
    for line in texts:
        draw.text((45, y), line, font=font, fill=(20, 20, 20))
        y += 95
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_typography_visual_pass_runs_in_vlm_b_stage_and_exposes_artifacts(
    tmp_path: Path,
) -> None:
    from fraudguard.layers import typography
    from fraudguard.policy import _is_strong_item
    from fraudguard.vlm.reviewer import VLM_B_SYSTEM_PROMPT

    image_bytes = _typography_test_image()
    extraction = json.loads(_payload())
    extraction["extraction"]["holder_name"] = "Sara Mohammadi"
    locator = json.dumps(
        {"holder_line": "L1", "reference_lines": ["L2"], "confidence": 0.9}
    )
    mismatch = json.dumps(
        {
            "same_font": False,
            "same_size": True,
            "same_weight": True,
            "confidence": 95,
            "difference": "font",
            "differing_lines": ["B"],
            "evidence_fa": "فونت نام با متن مرجع متفاوت است.",
        },
        ensure_ascii=False,
    )
    review = json.dumps(
        {
            "assessment": "SUSPICIOUS",
            "summary_fa": "در بازرسی متمرکز تایپوگرافی، فونت نام با خط مرجع تفاوت دارد.",
            "key_evidence_ids": ["ev-l3-1"],
            "conflicts": [],
            "missing_evidence": [],
            "recommended_public_action": "UNDER_REVIEW",
            "recommended_internal_priority": "MEDIUM",
        },
        ensure_ascii=False,
    )
    client = _QueueScriptedClient(
        [json.dumps(extraction, ensure_ascii=False), locator, mismatch, review]
    )
    settings = _settings(
        tmp_path,
        vlm_review_enabled=True,
        vlm_typography_check=True,
        store_raw_vlm=True,
    )

    report = run_analysis(
        AnalysisRequest(file_bytes=image_bytes, claim_id="CLM-TYPO"),
        settings=settings,
        client=client,
        run_id="run-typography-visual",
        today=TODAY,
    )

    assert report.layer3.subcheck_status["typography"] is CheckStatus.FOUND
    finding = next(
        item for item in report.findings if item.code == "L3_NAME_FONT_MISMATCH"
    )
    assert finding.severity is Severity.HIGH
    assert finding.layer == 3
    assert "فونت نام با متن مرجع متفاوت است." in finding.detail_fa
    assert finding.evidence["source"] == "typography_pass"
    assert finding.evidence["holder_line"] == 1
    assert finding.evidence["reference_line"] == 2
    assert finding.evidence["confidence"] == 0.95

    artifact_root = settings.artifacts_dir / "run-typography-visual" / "typography"
    assert (artifact_root / "contact_sheet.png").is_file()
    assert (artifact_root / "pair.png").is_file()
    debug = json.loads(
        (artifact_root / "typography_debug.json").read_text(encoding="utf-8")
    )
    assert debug["status"] == "found"
    assert debug["model"] == "queue-vlm"
    assert debug["holder_line"] == 1
    assert debug["reference_lines"] == [2]
    assert debug["artifact_files"] == ["contact_sheet.png", "pair.png"]

    assert len(client.calls) == 4
    assert client.calls[0]["image_bytes"] == image_bytes
    assert client.calls[1]["user_prompt"] == typography.LOCATOR_PROMPT
    assert client.calls[2]["user_prompt"] == typography.COMPARATOR_PROMPT
    assert client.calls[3]["system_prompt"] == VLM_B_SYSTEM_PROMPT
    for call in client.calls[1:]:
        assert call["mime_type"] == "image/png"
        assert bytes(call["image_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")
    assert client.calls[1]["image_bytes"] != client.calls[2]["image_bytes"]
    assert client.calls[2]["image_bytes"] != client.calls[3]["image_bytes"]

    package = report.evidence_package
    assert package is not None
    item = next(
        evidence
        for evidence in package.classical_evidence
        if evidence.code == "L3_NAME_FONT_MISMATCH"
    )
    assert item.source == "typography"
    assert item.evidence_kind is EvidenceKind.VLM_VISUAL
    assert item.verification_status is VerificationStatus.UNVERIFIED
    assert item.lineage_id == VLM_A_LINEAGE_ID
    assert not _is_strong_item(item)
    assert report.vlm_review is not None
    assert report.vlm_review.key_evidence_ids == ["ev-l3-1"]
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"

    raw_artifact = json.loads(
        (settings.artifacts_dir / "run-typography-visual" / "vlm_raw.json").read_text(
            encoding="utf-8"
        )
    )
    assert [call["stage"] for call in raw_artifact["calls"]] == [
        "main",
        "typography_locator",
        "typography_comparator",
        "review",
    ]


def test_typography_visual_check_gating_skips_calls(tmp_path: Path) -> None:
    from fraudguard.schemas import InvoiceExtraction

    class _NoCallClient(VLMClient):
        is_mock = False
        model = "no-call-vlm"

        def __init__(self, *, is_mock: bool = False) -> None:
            self.is_mock = is_mock
            self.calls = 0

        def complete(
            self,
            *,
            image_bytes: bytes,
            mime_type: str,
            system_prompt: str,
            user_prompt: str,
        ) -> str:
            self.calls += 1
            return "{}"

    layer3 = Layer3Report(
        extraction=InvoiceExtraction(holder_name="Sara Mohammadi"),
        model="m",
        mock=False,
    )
    trace: list[dict[str, object]] = []
    enabled_settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_review_enabled=True,
        vlm_typography_check=True,
    )

    mock_result = pipeline._run_typography_visual_check(
        raw=b"image",
        settings=enabled_settings,
        run_id="run-mock-skip",
        layer3=layer3,
        client=_NoCallClient(is_mock=True),
        trace=trace,
    )
    assert mock_result is layer3
    assert mock_result.subcheck_status == {}

    disabled_settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_review_enabled=True,
        vlm_typography_check=False,
    )
    disabled_client = _NoCallClient()
    disabled_result = pipeline._run_typography_visual_check(
        raw=b"image",
        settings=disabled_settings,
        run_id="run-disabled",
        layer3=layer3,
        client=disabled_client,
        trace=trace,
    )
    assert disabled_result is layer3
    assert disabled_client.calls == 0

    no_holder_layer3 = Layer3Report(
        extraction=InvoiceExtraction(holder_name=None),
        model="m",
        mock=False,
    )
    no_holder_client = _NoCallClient()
    no_holder_result = pipeline._run_typography_visual_check(
        raw=b"image",
        settings=enabled_settings,
        run_id="run-no-holder",
        layer3=no_holder_layer3,
        client=no_holder_client,
        trace=trace,
    )
    assert no_holder_result.subcheck_status == {
        "typography": CheckStatus.NOT_APPLICABLE
    }
    assert no_holder_client.calls == 0
    assert trace == []


def test_build_evidence_package_marks_unreadable_reread_inconclusive() -> None:
    from fraudguard.policy import _is_strong_item
    from fraudguard.schemas import ExtractedField, InvoiceExtraction, ReadStatus

    extraction = InvoiceExtraction.model_validate(
        {
            "field_metadata": {
                "payable_total": {
                    "value_raw": "100",
                    "value_normalized": "100",
                    "bbox_normalized": [0.2, 0.7, 0.3, 0.1],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            }
        }
    )
    reread = ExtractedField(
        value_raw=None,
        value_normalized=None,
        read_status=ReadStatus.UNREADABLE,
        lineage_id="vlm-a-crop-reread",
    )
    layer3 = Layer3Report(
        extraction=extraction,
        model="m",
        mock=False,
        field_rereads={"payable_total": reread},
    )

    package = build_evidence_package(
        analysis_id="run-inconclusive",
        layer0=Layer0Report(blur_score=100.0, is_blurry=False, phash_hex="0" * 16),
        layer1=Layer1Report(metadata_state=MetadataState.INTACT),
        layer2=Layer2Report(),
        layer3=layer3,
        layer4=Layer4Report(),
        image_size=(360, 260),
    )

    item = next(
        evidence
        for evidence in package.classical_evidence
        if evidence.source == "vlm_a_crop_reread"
    )
    assert item.code == "L3_FIELD_REREAD_INCONCLUSIVE"
    assert item.status is CheckStatus.ERROR
    assert item.severity is Severity.INFO
    assert item.applicable is True
    assert item.bbox == (72, 182, 108, 26)
    assert item.raw_metrics["agrees"] is None
    assert item.raw_metrics["crop_bbox"] == [18, 150, 216, 90]
    assert item.raw_metrics["reason"] == "financial_contradiction"
    assert item.raw_metrics["reread_read_status"] == "UNREADABLE"
    assert "نتیجهٔ قطعی نداد" in item.summary_fa
    assert "نشانهٔ دست‌کاری نیست" in item.limitations_fa
    assert not _is_strong_item(item)
