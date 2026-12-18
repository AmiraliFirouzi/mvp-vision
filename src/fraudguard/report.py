"""Deterministic Persian plain-language report builder.

``ReportComposer`` turns layer outputs and the single policy result
(``PublicResult``/``InternalResult``) into one human-readable Persian text. It
performs no arithmetic on money or dates: every number is formatted from values
already computed by layer 4/policy, and the VLM narrative is included only as a
descriptive section.
"""

from __future__ import annotations

from decimal import Decimal

from fraudguard.persian import format_money_fa, to_persian_digits
from fraudguard.schemas import (
    AnalysisStatus,
    CheckStatus,
    Finding,
    InternalPriority,
    InternalResult,
    InternalVerdict,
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

_TITLE = "گزارش ساده تحلیل فاکتور بیمه"

_PUBLIC_STATUS_LABELS: dict[PublicStatus, str] = {
    PublicStatus.RESUBMIT_REQUIRED: "نیاز به ارسال تصویر واضح‌تر",
    PublicStatus.UNDER_REVIEW: "در حال بررسی",
    PublicStatus.NO_SIGNIFICANT_SIGNAL: "بدون نشانهٔ قابل توجه",
    PublicStatus.TEMPORARILY_UNAVAILABLE: "موقتاً در دسترس نیست",
}
_INTERNAL_VERDICT_LABELS: dict[InternalVerdict, str] = {
    InternalVerdict.NO_SIGNIFICANT_SIGNAL: "بدون نشانهٔ قابل توجه",
    InternalVerdict.SUSPICIOUS: "مشکوک",
    InternalVerdict.HIGH_SUSPICION: "احتمال بالای تقلب",
    InternalVerdict.INCONCLUSIVE: "نتیجه‌گیری نامشخص",
    InternalVerdict.ANALYSIS_FAILED: "تحلیل ناموفق",
}
_PRIORITY_LABELS: dict[InternalPriority, str] = {
    InternalPriority.LOW: "کم",
    InternalPriority.MEDIUM: "متوسط",
    InternalPriority.HIGH: "بالا",
    InternalPriority.CRITICAL: "بحرانی",
}
_ANALYSIS_STATUS_LABELS: dict[AnalysisStatus, str] = {
    AnalysisStatus.COMPLETE: "کامل",
    AnalysisStatus.PARTIAL: "ناقص",
    AnalysisStatus.INSUFFICIENT: "ناکافی",
    AnalysisStatus.FAILED: "ناموفق",
}
_SEVERITY_LABELS: dict[Severity, str] = {
    Severity.INFO: "اطلاعاتی",
    Severity.LOW: "کم",
    Severity.MEDIUM: "متوسط",
    Severity.HIGH: "بالا",
    Severity.CRITICAL: "بحرانی",
}
_SEVERITY_RANK: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}
_METADATA_LABELS: dict[MetadataState, str] = {
    MetadataState.INTACT: "سالم",
    MetadataState.EDITED: "دارای نشانه ویرایش",
    MetadataState.STRIPPED_MESSENGER: "حذف‌شده (پیام‌رسان)",
    MetadataState.STRIPPED_UNKNOWN: "حذف‌شده (نامشخص)",
}
_LAYER_LABELS: dict[int, str] = {
    0: "کیفیت تصویر",
    1: "متادیتا",
    2: "تحلیل پیکسلی",
    3: "استخراج VLM",
    4: "ممیزی ریاضی/تاریخ",
}
_SUBCHECK_LABELS: dict[str, str] = {
    "typography": "تایپوگرافی نام",
    "digit_scripts": "بازبینی خط ارقام",
}


def _decimal_fa(value: Decimal | float) -> str:
    return format_money_fa(Decimal(str(value)), unit="")


_MISMATCH_CODES = frozenset(
    {"L4_LINE_TOTAL_MISMATCH", "L4_TOTAL_MISMATCH", "L4_CLAIM_TOTAL_MISMATCH"}
)
_REVIEW_MATH_TEXT = "بررسی ریاضی نیازمند بازبینی است (مقدار غیرمثبت یا اطلاعات ناقص در اقلام)."
_DIFF_LINES: tuple[tuple[str, str], ...] = (
    ("items_subtotal_diff", "اختلاف جمع اقلام"),
    ("subtotal_payable_diff", "اختلاف مبلغ قابل پرداخت"),
    ("claim_document_diff", "اختلاف جمع سند با مبلغ ادعاشده"),
)
_IDENTIFIER_LABELS_FA: tuple[tuple[str, str], ...] = (
    ("non_covered_total", "مبلغ غیر بیمه‌ای"),
    ("item_shares_total", "جمع سهم‌های ردیف"),
    ("item_line_total", "جمع ردیف"),
    ("subtotal_payable", "مبلغ قابل پرداخت"),
    ("split_payable", "مبلغ قابل پرداخت سهم‌ها"),
    ("subtotal_split", "تجمیع سهم‌ها/جمع اقلام"),
    ("items_subtotal", "جمع اقلام"),
    ("claim_document", "جمع سند/ادعا"),
    ("items_total", "جمع کل اقلام"),
    ("insurance_share", "سهم بیمه‌گر"),
    ("patient_copay", "سهم بیمار"),
    ("payable_total", "مبلغ قابل پرداخت"),
    ("declared_total", "جمع کل اعلام‌شده"),
    ("national_id_raw", "کد ملی"),
    ("invoice_number", "شماره فاکتور"),
    ("issue_date_raw", "تاریخ سند"),
    ("holder_name", "نام صاحب سند"),
    ("vendor_name", "نام فروشنده"),
    ("document_type", "نوع سند"),
    ("unit_price", "قیمت واحد"),
    ("line_total", "جمع ردیف"),
    ("quantity", "تعداد"),
    ("subtotal", "جمع اقلام"),
)
_LOCATION_NOTES_FA: dict[str, str] = {
    "L4_TOTAL_MISMATCH": "بخش جمع‌بندی مالی سند (جمع اقلام/سهم بیمه/سهم بیمار/مبلغ قابل پرداخت)",
    "L4_LINE_TOTAL_MISMATCH": "ردیف‌های جدول اقلام سند",
    "L4_CLAIM_TOTAL_MISMATCH": "جمع کل سند در برابر مبلغ ادعاشده",
    "L4_PAYMENT_ROLE_SWAP_SUSPECTED": "سهم بیمه‌گر و سهم بیمار در بخش جمع‌بندی سند",
    "L3_AMOUNT_DISAGREEMENT": "مبالغ و نقش‌های پرداخت در بخش جمع‌بندی سند",
    "L4_NATIONAL_ID_INVALID": "کد ملی در بخش مشخصات بیمار",
    "L3_NUMERAL_SCRIPT_INCONSISTENCY": "کد ملی، شماره فاکتور و تاریخ در بخش مشخصات سند",
    "L4_NUMERAL_SCRIPT_MISMATCH": "کد ملی، شماره فاکتور و تاریخ در بخش مشخصات سند",
    "L3_NAME_FONT_MISMATCH": (
        "نام بیمار در نیمهٔ بالای سند (خط ۷ در برابر خط ۸ کانتکت‌شیت تایپوگرافی)"
    ),
    "L1_METADATA_MISSING": "متادیتای فایل (EXIF/XMP)",
    "L0_DUPLICATE_CANDIDATE": "کل تصویر در مقایسه با آرشیو",
}
_AUDIT_CHECK_LABELS_FA: dict[str, str] = {
    "items_subtotal": "جمع اقلام در برابر جمع ردیف‌ها",
    "subtotal_split": "جمع اقلام در برابر مجموع سهم بیمه/بیمار/غیر بیمه‌ای",
    "subtotal_payable": "مبلغ قابل پرداخت در برابر جمع اقلام/کسورات/سهم‌ها",
    "items_total": "جمع ردیف‌ها در برابر جمع کل سند",
    "split_payable": "مبلغ قابل پرداخت در برابر سهم بیمار + غیر بیمه‌ای + مالیات",
    "claim_document": "جمع کل سند در برابر مبلغ ادعاشده",
    "item_line_total": "جمع ردیف در برابر تعداد × قیمت واحد",
    "item_shares_total": "جمع ردیف در برابر سهم بیمه + سهم بیمار",
}


def humanize_identifiers_fa(text: str) -> str:
    """Replace raw field/audit identifiers in display text with Persian labels."""
    result = text
    for identifier, label in _IDENTIFIER_LABELS_FA:
        result = result.replace(identifier, label)
    return result


def finding_location_fa(finding: Finding) -> str | None:
    """Return a human-readable approximate location for one finding."""
    location_hint = finding.evidence.get("location_hint")
    if isinstance(location_hint, str) and location_hint.strip():
        hint = location_hint.strip()
        if finding.code == "L3_NAME_FONT_MISMATCH":
            return f"نیمهٔ بالای سند ({hint})"
        return hint
    return _LOCATION_NOTES_FA.get(finding.code)


def _audit_check_label(check_name: str) -> str:
    base, _, remainder = check_name.partition("[")
    label = _AUDIT_CHECK_LABELS_FA.get(base)
    if label is None:
        return humanize_identifiers_fa(check_name)
    if remainder:
        row = remainder.rstrip("]")
        return f"{label} (ردیف {to_persian_digits(row)})"
    return label


def _audit_check_lines(layer4: Layer4Report) -> list[str]:
    lines: list[str] = []
    for check in layer4.audit_checks:
        if check.status is not CheckStatus.FOUND:
            continue
        parts: list[str] = []
        if check.actual_value is not None:
            parts.append(f"مقدار سند {_decimal_fa(check.actual_value)}")
        if check.expected_value is not None:
            parts.append(f"مقدار مورد انتظار {_decimal_fa(check.expected_value)}")
        if check.difference is not None:
            parts.append(f"اختلاف {_decimal_fa(check.difference)}")
        if parts:
            lines.append(
                f"- بررسی «{_audit_check_label(check.check_name)}»: "
                + "، ".join(parts)
            )
    return lines


def _mismatch_diffs(layer4: Layer4Report) -> list[str]:
    lines: list[str] = []
    for field_name, label in _DIFF_LINES:
        value = getattr(layer4, field_name)
        if value is not None and value != 0:
            lines.append(f"- {label}: {_decimal_fa(value)}")
    return lines


def _math_status(layer4: Layer4Report) -> str:
    if layer4.math_ok is None:
        return "ممیزی جمع فاکتور انجام نشد."
    if layer4.math_ok:
        return "جمع‌های فاکتور درست است."
    has_mismatch = any(finding.code in _MISMATCH_CODES for finding in layer4.findings)
    if _mismatch_diffs(layer4):
        has_mismatch = True
    if has_mismatch:
        return "جمع‌های فاکتور ناسازگار است."
    return _REVIEW_MATH_TEXT


def _date_status(date_valid: bool | None) -> str:
    if date_valid is None:
        return "بررسی تاریخ انجام نشد."
    if date_valid:
        return "تاریخ سند معتبر است."
    return "تاریخ سند نامعتبر یا مشکوک است."


def _finding_line(finding: Finding) -> str:
    label = _SEVERITY_LABELS[finding.severity]
    detail = humanize_identifiers_fa(finding.detail_fa)
    location = finding_location_fa(finding)
    suffix = ""
    if location and location not in detail:
        suffix = f" — محل تقریبی: {location}"
    return f"- [{label}] {finding.title_fa}: {detail}{suffix}"


class ReportComposer:
    """Compose the deterministic Persian plain report from policy results."""

    def compose(
        self,
        *,
        layer0: Layer0Report,
        layer1: Layer1Report,
        layer2: Layer2Report,
        layer3: Layer3Report,
        layer4: Layer4Report,
        public_result: PublicResult,
        internal_result: InternalResult,
        claim_id: str | None = None,
    ) -> str:
        lines: list[str] = [_TITLE]
        if claim_id and claim_id.strip():
            lines.append(f"شناسه ادعا: {claim_id.strip()}")

        coverage = to_persian_digits(f"{internal_result.evidence_coverage * 100:.0f}")
        lines.extend(
            [
                "",
                "نتیجه کلی",
                f"- وضعیت کاربر: {_PUBLIC_STATUS_LABELS[public_result.status]}",
                f"- نتیجه داخلی: {_INTERNAL_VERDICT_LABELS[internal_result.verdict]}",
                f"- اولویت بررسی: {_PRIORITY_LABELS[internal_result.priority]}",
                f"- وضعیت تحلیل: {_ANALYSIS_STATUS_LABELS[internal_result.analysis_status]}",
                f"- پوشش شواهد: {coverage}٪",
                "",
                "ممیزی عددی و تاریخ",
                f"- جمع‌های فاکتور: {_math_status(layer4)}",
            ]
        )
        lines.extend(_mismatch_diffs(layer4))
        lines.extend(_audit_check_lines(layer4))
        metadata_label = (
            "نامشخص (خطا در بررسی متادیتا)"
            if layer1.status is LayerStatus.ERROR
            else _METADATA_LABELS[layer1.metadata_state]
        )
        lines.extend(
            [
                f"- تاریخ سند: {_date_status(layer4.date_valid)}",
                f"- وضعیت متادیتا: {metadata_label}",
            ]
        )

        reports = (layer0, layer1, layer2, layer3, layer4)
        findings = sorted(
            (finding for report in reports for finding in report.findings),
            key=lambda finding: (-_SEVERITY_RANK[finding.severity], finding.layer),
        )
        lines.extend(["", "یافته‌ها"])
        if findings:
            high_count = sum(
                1
                for finding in findings
                if finding.severity in (Severity.HIGH, Severity.CRITICAL)
            )
            lines.append(
                f"- جمع‌بندی: {to_persian_digits(str(len(findings)))} یافته ثبت شد "
                f"(شدت بالا/بحرانی: {to_persian_digits(str(high_count))})."
            )
            lines.extend(_finding_line(finding) for finding in findings)
        else:
            lines.append("یافته‌ای ثبت نشد.")

        narrative = layer3.narrative_fa.strip() if layer3.narrative_fa else ""
        if narrative:
            lines.extend(
                [
                    "",
                    "مشاهدات بصری اولیهٔ VLM-A (توصیفی؛ فهرست کامل یافته‌ها در بخش «یافته‌ها» است):",
                    narrative,
                ]
            )

        failed = [
            _LAYER_LABELS[index]
            for index, report in enumerate(reports)
            if report.status is LayerStatus.ERROR
        ]
        failed.extend(
            _SUBCHECK_LABELS.get(name, name)
            for name, status in layer3.subcheck_status.items()
            if status is CheckStatus.ERROR
        )
        if failed:
            lines.extend(["", "توجه: این بررسی‌ها با خطا مواجه شدند: " + "، ".join(failed)])

        return "\n".join(lines)
