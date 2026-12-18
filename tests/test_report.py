"""Tests for ReportComposer: deterministic Persian plain report without arithmetic."""

from decimal import Decimal

import pytest

from fraudguard.report import ReportComposer, finding_location_fa, humanize_identifiers_fa
from fraudguard.schemas import (
    AnalysisStatus,
    AuditCheck,
    CheckStatus,
    Finding,
    InternalPriority,
    InternalResult,
    InternalVerdict,
    InvoiceExtraction,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    LayerStatus,
    MetadataState,
    PublicResult,
    PublicStatus,
    Severity,
)

PHASH = "0123456789abcdef"


def _finding(
    severity: Severity,
    layer: int,
    *,
    title: str = "عنوان آزمایشی",
    detail: str = "جزئیات آزمایشی",
) -> Finding:
    return Finding(
        code=f"T_{layer}",
        severity=severity,
        title_fa=title,
        detail_fa=detail,
        layer=layer,
    )


def _layer0(
    *, status: LayerStatus = LayerStatus.OK, findings: list[Finding] | None = None
) -> Layer0Report:
    return Layer0Report(
        status=status,
        blur_score=200.0,
        is_blurry=False,
        phash_hex=PHASH,
        findings=findings or [],
    )


def _layer1(
    *,
    status: LayerStatus = LayerStatus.OK,
    metadata_state: MetadataState = MetadataState.INTACT,
    findings: list[Finding] | None = None,
) -> Layer1Report:
    return Layer1Report(
        status=status,
        metadata_state=metadata_state,
        findings=findings or [],
    )


def _layer2(
    *, status: LayerStatus = LayerStatus.OK, findings: list[Finding] | None = None
) -> Layer2Report:
    return Layer2Report(status=status, pixel_risk=0.0, findings=findings or [])


def _layer3(
    *,
    status: LayerStatus = LayerStatus.OK,
    narrative_fa: str | None = None,
    findings: list[Finding] | None = None,
    extraction: InvoiceExtraction | None = None,
    subcheck_status: dict[str, CheckStatus] | None = None,
) -> Layer3Report:
    return Layer3Report(
        status=status,
        extraction=extraction,
        narrative_fa=narrative_fa,
        model="mock-vlm",
        mock=True,
        findings=findings or [],
        subcheck_status=subcheck_status or {},
    )


def _layer4(
    *,
    status: LayerStatus = LayerStatus.OK,
    math_ok: bool | None = True,
    items_subtotal_diff: Decimal | None = None,
    subtotal_payable_diff: Decimal | None = None,
    claim_document_diff: Decimal | None = None,
    date_valid: bool | None = True,
    findings: list[Finding] | None = None,
    audit_checks: list[AuditCheck] | None = None,
) -> Layer4Report:
    return Layer4Report(
        status=status,
        math_ok=math_ok,
        items_subtotal_diff=items_subtotal_diff,
        subtotal_payable_diff=subtotal_payable_diff,
        claim_document_diff=claim_document_diff,
        date_valid=date_valid,
        findings=findings or [],
        audit_checks=audit_checks or [],
    )


def _public_result(status: PublicStatus = PublicStatus.NO_SIGNIFICANT_SIGNAL) -> PublicResult:
    return PublicResult(
        status=status,
        message_fa="پیام امن.",
        analysis_id="run-report",
    )


def _internal_result(
    *,
    verdict: InternalVerdict = InternalVerdict.NO_SIGNIFICANT_SIGNAL,
    priority: InternalPriority = InternalPriority.LOW,
    analysis_status: AnalysisStatus = AnalysisStatus.COMPLETE,
    coverage: float = 1.0,
) -> InternalResult:
    return InternalResult(
        verdict=verdict,
        priority=priority,
        review_required=verdict is not InternalVerdict.NO_SIGNIFICANT_SIGNAL,
        analysis_status=analysis_status,
        evidence_coverage=coverage,
    )


def _compose(
    *,
    layer0: Layer0Report | None = None,
    layer1: Layer1Report | None = None,
    layer2: Layer2Report | None = None,
    layer3: Layer3Report | None = None,
    layer4: Layer4Report | None = None,
    public_result: PublicResult | None = None,
    internal_result: InternalResult | None = None,
    claim_id: str | None = None,
) -> str:
    return ReportComposer().compose(
        layer0=layer0 or _layer0(),
        layer1=layer1 or _layer1(),
        layer2=layer2 or _layer2(),
        layer3=layer3 or _layer3(),
        layer4=layer4 or _layer4(),
        public_result=public_result or _public_result(),
        internal_result=internal_result or _internal_result(),
        claim_id=claim_id,
    )


def test_clean_approved_report() -> None:
    report = _compose(claim_id="CLM-1042")

    assert report.splitlines()[0] == "گزارش ساده تحلیل فاکتور بیمه"
    assert "شناسه ادعا: CLM-1042" in report
    assert "- وضعیت کاربر: بدون نشانهٔ قابل توجه" in report
    assert "- نتیجه داخلی: بدون نشانهٔ قابل توجه" in report
    assert "- اولویت بررسی: کم" in report
    assert "- وضعیت تحلیل: کامل" in report
    assert "- پوشش شواهد: ۱۰۰٪" in report
    assert "تصمیم پیشنهادی" not in report
    assert "امتیاز ریسک" not in report
    assert "- جمع‌های فاکتور: جمع‌های فاکتور درست است." in report
    assert not any(line.startswith("- اختلاف ") for line in report.splitlines())
    assert "اختلاف جمع کل" not in report
    assert "- تاریخ سند: تاریخ سند معتبر است." in report
    assert "- وضعیت متادیتا: سالم" in report
    assert "یافته‌ای ثبت نشد." in report
    assert "روایت مشاهدات سند" not in report
    assert "با خطا مواجه شدند" not in report


def test_findings_sorted_by_severity_then_layer_and_input_order() -> None:
    findings = [
        _finding(Severity.MEDIUM, 4, title="متوسط-لایه۴"),
        _finding(Severity.LOW, 1, title="کم-لایه۱"),
        _finding(Severity.HIGH, 4, title="بالا-لایه۴"),
        _finding(Severity.HIGH, 1, title="بالا-لایه۱"),
        _finding(Severity.CRITICAL, 0, title="بحرانی-لایه۰"),
        _finding(Severity.MEDIUM, 4, title="متوسط-لایه۴-دوم"),
    ]
    report = _compose(
        layer0=_layer0(findings=[findings[4]]),
        layer1=_layer1(findings=[findings[1], findings[3]]),
        layer2=_layer2(),
        layer3=_layer3(),
        layer4=_layer4(
            findings=[findings[0], findings[2], findings[5]],
            math_ok=False,
        ),
        public_result=_public_result(PublicStatus.UNDER_REVIEW),
        internal_result=_internal_result(
            verdict=InternalVerdict.SUSPICIOUS,
            priority=InternalPriority.HIGH,
        ),
    )

    finding_lines = [line for line in report.splitlines() if line.startswith("- [")]
    assert finding_lines == [
        "- [بحرانی] بحرانی-لایه۰: جزئیات آزمایشی",
        "- [بالا] بالا-لایه۱: جزئیات آزمایشی",
        "- [بالا] بالا-لایه۴: جزئیات آزمایشی",
        "- [متوسط] متوسط-لایه۴: جزئیات آزمایشی",
        "- [متوسط] متوسط-لایه۴-دوم: جزئیات آزمایشی",
        "- [کم] کم-لایه۱: جزئیات آزمایشی",
    ]
    assert "- وضعیت کاربر: در حال بررسی" in report
    assert "- نتیجه داخلی: مشکوک" in report
    assert "- اولویت بررسی: بالا" in report


def test_mismatch_dates_and_persian_number_formatting() -> None:
    report = _compose(
        layer4=_layer4(
            math_ok=False,
            subtotal_payable_diff=Decimal("-50000"),
            date_valid=False,
        )
    )
    assert "- جمع‌های فاکتور: جمع‌های فاکتور ناسازگار است." in report
    assert "- اختلاف مبلغ قابل پرداخت: -۵۰٬۰۰۰" in report
    assert "اختلاف جمع کل" not in report
    assert "- تاریخ سند: تاریخ سند نامعتبر یا مشکوک است." in report
    assert "-50,000" not in report


def test_missing_audit_values_and_vlm_error_noted() -> None:
    report = _compose(
        layer3=_layer3(status=LayerStatus.ERROR, narrative_fa=None),
        layer4=_layer4(
            status=LayerStatus.SKIPPED,
            math_ok=None,
            date_valid=None,
        ),
    )
    assert "- جمع‌های فاکتور: ممیزی جمع فاکتور انجام نشد." in report
    assert "- تاریخ سند: بررسی تاریخ انجام نشد." in report
    assert "اختلاف" not in report
    assert "روایت مشاهدات سند" not in report
    assert report.endswith("توجه: این بررسی‌ها با خطا مواجه شدند: استخراج VLM")


def test_zero_value_only_does_not_print_mismatch_phrase() -> None:
    zero_finding = Finding(
        code="L4_NON_POSITIVE_VALUE",
        severity=Severity.MEDIUM,
        title_fa="مقدار غیرمثبت در سند",
        detail_fa="مقدار صفر است.",
        layer=4,
    )
    report = _compose(
        layer4=_layer4(
            math_ok=False,
            items_subtotal_diff=Decimal("0"),
            findings=[zero_finding],
        )
    )
    assert "جمع‌های فاکتور ناسازگار است." not in report
    assert not any(line.startswith("- اختلاف ") for line in report.splitlines())
    assert (
        "- جمع‌های فاکتور: بررسی ریاضی نیازمند بازبینی است "
        "(مقدار غیرمثبت یا اطلاعات ناقص در اقلام)."
    ) in report


def test_incomplete_extraction_shows_review_text() -> None:
    incomplete = Finding(
        code="L4_EXTRACTION_INCOMPLETE",
        severity=Severity.MEDIUM,
        title_fa="استخراج ناقص اقلام",
        detail_fa="ردیف ناقص است.",
        layer=4,
    )
    report = _compose(
        layer4=_layer4(
            math_ok=False,
            findings=[incomplete],
        )
    )
    assert "جمع‌های فاکتور ناسازگار است." not in report
    assert "بررسی ریاضی نیازمند بازبینی است (مقدار غیرمثبت یا اطلاعات ناقص در اقلام)." in report


def test_hospital_payable_diff_minus_850000_shows_only_the_real_difference() -> None:
    from datetime import date

    from fraudguard.layers import layer4_audit
    from fraudguard.schemas import DocumentType, InvoiceItem

    extraction = InvoiceExtraction(
        document_type=DocumentType.HOSPITAL_BILL,
        items=[
            InvoiceItem(
                description="خدمات بیمارستانی",
                quantity=Decimal("1"),
                unit_price=Decimal("1850000"),
                line_total=Decimal("1850000"),
            )
        ],
        subtotal=Decimal("1850000"),
        insurance_share=Decimal("1000000"),
        payable_total=Decimal("0"),
        issue_date_raw="1405/09/26",
    )
    layer4 = layer4_audit.audit(extraction, today=date(2026, 12, 22))

    assert layer4.items_subtotal_diff is None
    assert layer4.subtotal_payable_diff == Decimal("-850000")
    assert layer4.claim_document_diff is None
    report = _compose(layer4=layer4)

    assert "- جمع‌های فاکتور: جمع‌های فاکتور ناسازگار است." in report
    assert "- اختلاف مبلغ قابل پرداخت: -۸۵۰٬۰۰۰" in report
    assert "- اختلاف جمع اقلام" not in report
    assert "- اختلاف جمع کل" not in report
    assert "- اختلاف جمع سند با مبلغ ادعاشده" not in report


def test_error_layers_are_listed_but_skipped_layers_are_not() -> None:
    report = _compose(
        layer0=_layer0(status=LayerStatus.SKIPPED),
        layer1=_layer1(status=LayerStatus.ERROR),
        layer2=_layer2(status=LayerStatus.ERROR),
        layer3=_layer3(status=LayerStatus.SKIPPED),
        layer4=_layer4(status=LayerStatus.SKIPPED),
    )
    error_line = next(line for line in report.splitlines() if line.startswith("توجه:"))
    assert error_line == "توجه: این بررسی‌ها با خطا مواجه شدند: متادیتا، تحلیل پیکسلی"


def test_failed_subchecks_are_reported_and_not_treated_as_clean() -> None:
    report = _compose(
        layer3=_layer3(
            subcheck_status={
                "typography": CheckStatus.ERROR,
                "digit_scripts": CheckStatus.PASSED,
            }
        )
    )
    error_line = next(line for line in report.splitlines() if line.startswith("توجه:"))
    assert error_line == "توجه: این بررسی‌ها با خطا مواجه شدند: تایپوگرافی نام"
    assert "بازبینی خط ارقام" not in error_line


def test_finding_lines_include_humanized_labels_location_and_audit_details() -> None:
    typography = Finding(
        code="L3_NAME_FONT_MISMATCH",
        severity=Severity.HIGH,
        title_fa="ناهمگونی فونت یا اندازه نام/کد ملی",
        detail_fa="فونت نام در خط 7 با خط مرجع متفاوت است.",
        evidence={
            "source": "typography_pass",
            "location_hint": "خط 7 در برابر خط 8",
        },
        layer=3,
    )
    role_swap = Finding(
        code="L4_PAYMENT_ROLE_SWAP_SUSPECTED",
        severity=Severity.MEDIUM,
        title_fa="احتمال جابه‌جایی سهم بیمه‌گر و سهم بیمار",
        detail_fa=(
            "مقادیر insurance_share و patient_copay با payable_total فقط با جابه‌جایی "
            "می‌خوانند."
        ),
        evidence={"insurance_share": "12031447", "patient_copay": "43559400"},
        layer=4,
    )
    check = AuditCheck(
        check_name="subtotal_payable",
        actual_value=Decimal("55926847"),
        expected_value=Decimal("74283853"),
        difference=Decimal("-18357006"),
        tolerance=Decimal("371419"),
        source_fields=["extraction.payable_total", "extraction.subtotal"],
        status=CheckStatus.FOUND,
    )
    report = _compose(
        layer3=_layer3(findings=[typography]),
        layer4=_layer4(
            math_ok=False,
            subtotal_payable_diff=Decimal("-18357006"),
            findings=[role_swap],
            audit_checks=[check],
        ),
    )

    typography_line = next(
        line for line in report.splitlines() if "ناهمگونی فونت" in line
    )
    assert "محل تقریبی: نیمهٔ بالای سند (خط 7 در برابر خط 8)" in typography_line
    role_line = next(
        line for line in report.splitlines() if "جابه‌جایی سهم بیمه‌گر" in line
    )
    assert "سهم بیمه‌گر" in role_line
    assert "سهم بیمار" in role_line
    assert "insurance_share" not in role_line
    assert "محل تقریبی: سهم بیمه‌گر و سهم بیمار در بخش جمع‌بندی سند" in role_line
    audit_line = next(
        line
        for line in report.splitlines()
        if line.startswith("- بررسی «مبلغ قابل پرداخت")
    )
    assert "مقدار سند ۵۵٬۹۲۶٬۸۴۷" in audit_line
    assert "مقدار مورد انتظار ۷۴٬۲۸۳٬۸۵۳" in audit_line
    assert "اختلاف -۱۸٬۳۵۷٬۰۰۶" in audit_line
    assert "- جمع‌بندی: ۲ یافته ثبت شد (شدت بالا/بحرانی: ۱)." in report
    assert finding_location_fa(typography) == "نیمهٔ بالای سند (خط 7 در برابر خط 8)"
    assert humanize_identifiers_fa("insurance_share") == "سهم بیمه‌گر"


def test_narrative_section_only_when_present() -> None:
    narrative = "مهر فروشنده کج چاپ شده و تاریخ دست‌نویس به نظر می‌رسد."
    report = _compose(layer3=_layer3(narrative_fa=narrative))
    assert (
        "مشاهدات بصری اولیهٔ VLM-A (توصیفی؛ فهرست کامل یافته‌ها در بخش «یافته‌ها» است):\n"
        + narrative
        in report
    )

    blank = _compose(layer3=_layer3(narrative_fa="  \n  "))
    assert "مشاهدات بصری اولیهٔ VLM-A" not in blank


@pytest.mark.parametrize(
    ("state", "label"),
    [
        (MetadataState.INTACT, "سالم"),
        (MetadataState.EDITED, "دارای نشانه ویرایش"),
        (MetadataState.STRIPPED_MESSENGER, "حذف‌شده (پیام‌رسان)"),
        (MetadataState.STRIPPED_UNKNOWN, "حذف‌شده (نامشخص)"),
    ],
)
def test_metadata_state_labels(state: MetadataState, label: str) -> None:
    report = _compose(layer1=_layer1(metadata_state=state))
    assert f"- وضعیت متادیتا: {label}" in report


@pytest.mark.parametrize(
    ("public_status", "public_label"),
    [
        (PublicStatus.RESUBMIT_REQUIRED, "نیاز به ارسال تصویر واضح‌تر"),
        (PublicStatus.UNDER_REVIEW, "در حال بررسی"),
        (PublicStatus.NO_SIGNIFICANT_SIGNAL, "بدون نشانهٔ قابل توجه"),
        (PublicStatus.TEMPORARILY_UNAVAILABLE, "موقتاً در دسترس نیست"),
    ],
)
def test_public_status_labels(
    public_status: PublicStatus, public_label: str
) -> None:
    report = _compose(public_result=_public_result(public_status))
    assert f"- وضعیت کاربر: {public_label}" in report


@pytest.mark.parametrize(
    ("verdict", "verdict_label"),
    [
        (InternalVerdict.NO_SIGNIFICANT_SIGNAL, "بدون نشانهٔ قابل توجه"),
        (InternalVerdict.SUSPICIOUS, "مشکوک"),
        (InternalVerdict.HIGH_SUSPICION, "احتمال بالای تقلب"),
        (InternalVerdict.INCONCLUSIVE, "نتیجه‌گیری نامشخص"),
        (InternalVerdict.ANALYSIS_FAILED, "تحلیل ناموفق"),
    ],
)
def test_internal_verdict_labels(
    verdict: InternalVerdict, verdict_label: str
) -> None:
    report = _compose(internal_result=_internal_result(verdict=verdict))
    assert f"- نتیجه داخلی: {verdict_label}" in report


@pytest.mark.parametrize(
    ("coverage", "expected"),
    [
        (0.0, "۰٪"),
        (0.25, "۲۵٪"),
        (0.5, "۵۰٪"),
        (0.875, "۸۸٪"),
        (1.0, "۱۰۰٪"),
    ],
)
def test_coverage_formatting(coverage: float, expected: str) -> None:
    report = _compose(internal_result=_internal_result(coverage=coverage))
    assert f"- پوشش شواهد: {expected}" in report


@pytest.mark.parametrize("claim_id", [None, "", "   "])
def test_claim_id_omitted_when_blank(claim_id: str | None) -> None:
    report = _compose(claim_id=claim_id)
    assert "شناسه ادعا" not in report


def test_claim_id_is_trimmed() -> None:
    report = _compose(claim_id="  CLM-7  ")
    assert "شناسه ادعا: CLM-7" in report


def test_layer1_error_shows_unknown_metadata_state() -> None:
    report = _compose(layer1=_layer1(status=LayerStatus.ERROR))
    assert "- وضعیت متادیتا: نامشخص (خطا در بررسی متادیتا)" in report
    assert report.endswith("توجه: این بررسی‌ها با خطا مواجه شدند: متادیتا")


def test_compose_is_deterministic_and_does_not_mutate_inputs() -> None:
    layer0 = _layer0(findings=[_finding(Severity.LOW, 0)])
    layer1 = _layer1(findings=[_finding(Severity.MEDIUM, 1)])
    layer2 = _layer2()
    layer3 = _layer3(narrative_fa="مشاهده آزمایشی")
    layer4 = _layer4(
        findings=[_finding(Severity.HIGH, 4)],
        math_ok=False,
    )
    layers = (layer0, layer1, layer2, layer3, layer4)
    before = [layer.model_dump() for layer in layers]
    composer = ReportComposer()
    public_result = _public_result(PublicStatus.UNDER_REVIEW)
    internal_result = _internal_result(
        verdict=InternalVerdict.SUSPICIOUS,
        priority=InternalPriority.MEDIUM,
    )

    first = composer.compose(
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        layer3=layer3,
        layer4=layer4,
        public_result=public_result,
        internal_result=internal_result,
        claim_id="CLM-1",
    )
    second = composer.compose(
        layer0=layer0,
        layer1=layer1,
        layer2=layer2,
        layer3=layer3,
        layer4=layer4,
        public_result=public_result,
        internal_result=internal_result,
        claim_id="CLM-1",
    )

    assert first == second
    assert [layer.model_dump() for layer in layers] == before
