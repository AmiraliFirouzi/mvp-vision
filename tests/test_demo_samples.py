"""End-to-end tests for the eight demo samples and their reproducible generator."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import ModuleType

from fraudguard.config import Settings
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisRequest,
    DocumentType,
    LayerStatus,
    MetadataState,
    Severity,
)
from fraudguard.vlm.mock import MockVLMClient

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
TODAY = date(2026, 12, 17)  # equivalent to the samples' 1405/09/26

PHARMACY = "01_pharmacy_clean.jpg"
AUTO_REPAIR = "02_auto_repair_edited_exif.jpg"
HOSPITAL = "03_hospital_paint_erased.jpg"
POLICE = "04_police_report.jpg"
ENGLISH_CLEAN = "05_english_general_invoice_clean.jpg"
ENGLISH_ROLE_SWAP = "06_english_invoice_roles_swapped.jpg"
WHATSAPP_TAMPER = "07_whatsapp_pharmacy_digit_tamper.jpg"
CERTIFICATE_FONT = "08_medical_certificate_font_mismatch.jpg"
SAMPLE_FILES = (
    PHARMACY,
    AUTO_REPAIR,
    HOSPITAL,
    POLICE,
    ENGLISH_CLEAN,
    ENGLISH_ROLE_SWAP,
    WHATSAPP_TAMPER,
    CERTIFICATE_FONT,
)


def _load_script() -> ModuleType:
    script_path = ROOT / "scripts" / "make_demo_samples.py"
    spec = importlib.util.spec_from_file_location("make_demo_samples", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_sample(name: str, tmp_path: Path) -> AnalysisReport:
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_mock_mode=True,
    )
    return run_analysis(
        AnalysisRequest(file_path=SAMPLES / name),
        settings=settings,
        client=MockVLMClient(sidecar_dir=SAMPLES),
        run_id=f"demo-{name[:2]}",
        today=TODAY,
    )


def test_make_demo_samples_is_reproducible(tmp_path: Path) -> None:
    script = _load_script()
    generated_dir = tmp_path / "samples"

    generated = script.generate_samples(generated_dir)

    committed = sorted(path for path in SAMPLES.iterdir() if path.is_file())
    assert sorted(path.name for path in generated) == [path.name for path in committed]
    assert {path.name for path in committed} >= set(SAMPLE_FILES)
    assert len([p for p in committed if p.name.endswith(".mock.json")]) == 8
    for path in committed:
        assert (generated_dir / path.name).read_bytes() == path.read_bytes()


def test_pharmacy_clean_demo_has_no_strong_findings(tmp_path: Path) -> None:
    report = _run_sample(PHARMACY, tmp_path)

    assert report.layer1.status is LayerStatus.OK
    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.layer2.pixel_risk == 0.0
    assert report.layer2.hotspots == []
    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.MEDICAL_PRESCRIPTION
    assert report.layer3.findings == []
    assert report.layer4.math_ok is True
    assert report.layer4.date_valid is True
    assert report.layer4.findings == []
    assert report.findings == []
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert "- وضعیت کاربر: موقتاً در دسترس نیست" in report.plain_report_fa
    assert "یافته‌ای ثبت نشد." in report.plain_report_fa


def test_auto_repair_edited_demo_is_rejected(tmp_path: Path) -> None:
    report = _run_sample(AUTO_REPAIR, tmp_path)

    assert report.layer1.metadata_state is MetadataState.EDITED
    assert "Adobe Photoshop" in report.layer1.editor_markers
    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.AUTO_REPAIR
    assert report.layer4.math_ok is False
    codes = {finding.code for finding in report.findings}
    assert "L1_EDITOR_MARKERS" in codes
    assert "L4_LINE_TOTAL_MISMATCH" in codes
    editor_finding = next(f for f in report.findings if f.code == "L1_EDITOR_MARKERS")
    assert editor_finding.severity is Severity.HIGH
    line_finding = next(f for f in report.findings if f.code == "L4_LINE_TOTAL_MISMATCH")
    assert line_finding.severity is Severity.HIGH
    assert "نشانه احتمال دست‌کاری مبلغ در سند" in line_finding.detail_fa
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "HIGH_SUSPICION"
    assert "- نتیجه داخلی: احتمال بالای تقلب" in report.plain_report_fa


def test_hospital_paint_erased_demo_flags_all_three_layers(tmp_path: Path) -> None:
    report = _run_sample(HOSPITAL, tmp_path)

    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.HOSPITAL_BILL

    assert report.layer2.pixel_risk > 0.0
    assert report.layer2.hotspots
    erasure_hotspots = [h for h in report.layer2.hotspots if h.method == "erasure"]
    assert erasure_hotspots
    assert any(
        130 <= hotspot.bbox[0] <= 150 and 515 <= hotspot.bbox[1] <= 540
        for hotspot in erasure_hotspots
    )
    assert any(
        finding.code == "L2_SUSPICIOUS_REGION" and finding.severity is Severity.HIGH
        for finding in report.layer2.findings
    )

    layer3_codes = {finding.code for finding in report.layer3.findings}
    assert "L3_WHITE_OUT_ERASE" in layer3_codes
    white_out = next(f for f in report.layer3.findings if f.code == "L3_WHITE_OUT_ERASE")
    assert white_out.severity is Severity.HIGH
    assert white_out.layer == 3
    assert white_out.evidence["location_hint"] == "ستون مبلغ قابل پرداخت"

    layer4_codes = {finding.code for finding in report.layer4.findings}
    assert "L4_TOTAL_MISMATCH" in layer4_codes
    total_finding = next(
        finding for finding in report.layer4.findings if finding.code == "L4_TOTAL_MISMATCH"
    )
    assert total_finding.severity is Severity.HIGH
    assert "نشانه احتمال دست‌کاری مبلغ در سند" in total_finding.detail_fa
    assert report.layer4.math_ok is False

    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value in {"SUSPICIOUS", "HIGH_SUSPICION"}
    assert report.public_result.status.value != "NO_SIGNIFICANT_SIGNAL"
    assert "- وضعیت کاربر: در حال بررسی" in report.plain_report_fa
    assert "لکه سفید پاک‌کن روی رقم مبلغ" in report.plain_report_fa
    assert "ناحیه" in report.plain_report_fa


def test_police_report_demo_is_manual_review(tmp_path: Path) -> None:
    report = _run_sample(POLICE, tmp_path)

    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.POLICE_REPORT
    assert report.layer3.extraction.items == []
    assert report.layer4.status is LayerStatus.WARNING
    assert report.layer4.math_ok is True
    assert report.layer4.date_valid is True
    codes = [finding.code for finding in report.layer4.findings]
    assert codes == ["L4_NON_FINANCIAL_DOCUMENT"]
    finding = report.layer4.findings[0]
    assert finding.severity is Severity.INFO
    assert finding.evidence["document_type"] == "police_report"
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
    assert report.public_result.status.value != "NO_SIGNIFICANT_SIGNAL"
    assert "- نتیجه داخلی: نتیجه‌گیری نامشخص" in report.plain_report_fa


def test_english_general_invoice_demo_has_no_strong_findings(tmp_path: Path) -> None:
    report = _run_sample(ENGLISH_CLEAN, tmp_path)

    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.GENERAL_INVOICE
    assert report.layer3.extraction.insurance_share == 700000
    assert report.layer3.extraction.patient_copay == 300000
    assert report.layer4.math_ok is True
    assert report.layer4.findings == []
    assert report.findings == []
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"


def test_english_role_swap_demo_is_manual_review_not_tampering_mismatch(
    tmp_path: Path,
) -> None:
    report = _run_sample(ENGLISH_ROLE_SWAP, tmp_path)

    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.GENERAL_INVOICE
    assert report.layer3.extraction.insurance_share == 300000
    assert report.layer3.extraction.patient_copay == 700000
    assert report.layer4.math_ok is True
    codes = [finding.code for finding in report.findings]
    assert codes == ["L3_AMOUNT_DISAGREEMENT", "L4_PAYMENT_ROLE_SWAP_SUSPECTED"]
    assert "L4_TOTAL_MISMATCH" not in codes
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value in {"SUSPICIOUS", "HIGH_SUSPICION"}


def test_whatsapp_digit_tamper_demo_combines_messenger_and_tampering(
    tmp_path: Path,
) -> None:
    report = _run_sample(WHATSAPP_TAMPER, tmp_path)

    assert report.layer1.metadata_state is MetadataState.STRIPPED_MESSENGER
    assert "WhatsApp" in report.layer1.messenger_markers
    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.MEDICAL_PRESCRIPTION
    codes = [finding.code for finding in report.findings]
    assert codes == [
        "L3_DIGIT_TAMPERING",
        "L4_TOTAL_MISMATCH",
        "L1_METADATA_STRIPPED_MESSENGER",
    ]
    messenger = next(
        f for f in report.findings if f.code == "L1_METADATA_STRIPPED_MESSENGER"
    )
    assert messenger.severity is Severity.LOW
    assert report.public_result.status.value == "UNDER_REVIEW"
    assert report.internal_result.verdict.value == "SUSPICIOUS"


def test_medical_certificate_font_mismatch_demo_is_rejected(tmp_path: Path) -> None:
    report = _run_sample(CERTIFICATE_FONT, tmp_path)

    assert report.layer3.extraction is not None
    assert report.layer3.extraction.document_type is DocumentType.MEDICAL_CERTIFICATE
    codes = [finding.code for finding in report.findings]
    assert codes == ["L3_NAME_FONT_MISMATCH", "L4_NON_FINANCIAL_DOCUMENT"]
    name_font = next(f for f in report.findings if f.code == "L3_NAME_FONT_MISMATCH")
    assert name_font.severity is Severity.HIGH
    non_financial = next(
        f for f in report.findings if f.code == "L4_NON_FINANCIAL_DOCUMENT"
    )
    assert non_financial.severity is Severity.INFO
    assert report.layer4.math_ok is True
    assert report.public_result.status.value == "TEMPORARILY_UNAVAILABLE"
    assert report.internal_result.verdict.value == "INCONCLUSIVE"
