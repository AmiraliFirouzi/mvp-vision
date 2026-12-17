"""Deterministic Persian plain-language report builder.

``ReportComposer`` turns layer outputs and the scored ``Layer4Report`` into one
human-readable Persian text. It performs no arithmetic on money or dates: every
number is formatted from values already computed by layer 4 or scoring, and the
VLM narrative is included only as a descriptive section.
"""

from __future__ import annotations

from decimal import Decimal

from fraudguard.persian import format_money_fa
from fraudguard.schemas import (
    CheckStatus,
    Decision,
    Finding,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    LayerStatus,
    MetadataState,
    RiskLevel,
    Severity,
)

_TITLE = "گزارش ساده تحلیل فاکتور بیمه"

_DECISION_LABELS: dict[Decision, str] = {
    Decision.APPROVE: "تأیید",
    Decision.MANUAL_REVIEW: "بررسی دستی",
    Decision.REJECT: "رد",
    Decision.REFER_INSPECTION: "ارجاع به بازرسی",
}
_RISK_LABELS: dict[RiskLevel, str] = {
    RiskLevel.LOW: "کم",
    RiskLevel.MEDIUM: "متوسط",
    RiskLevel.HIGH: "بالا",
    RiskLevel.CRITICAL: "بحرانی",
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
    return f"- [{label}] {finding.title_fa}: {finding.detail_fa}"


class ReportComposer:
    """Compose the deterministic Persian plain report for a scored claim."""

    def compose(
        self,
        *,
        layer0: Layer0Report,
        layer1: Layer1Report,
        layer2: Layer2Report,
        layer3: Layer3Report,
        layer4: Layer4Report,
        claim_id: str | None = None,
    ) -> str:
        lines: list[str] = [_TITLE]
        if claim_id and claim_id.strip():
            lines.append(f"شناسه ادعا: {claim_id.strip()}")

        lines.extend(
            [
                "",
                "نتیجه کلی",
                f"- تصمیم پیشنهادی: {_DECISION_LABELS[layer4.decision]}",
                f"- سطح ریسک: {_RISK_LABELS[layer4.risk_level]}",
                f"- امتیاز ریسک: {_decimal_fa(layer4.risk_score)} از ۱۰۰",
                "",
                "ممیزی عددی و تاریخ",
                f"- جمع‌های فاکتور: {_math_status(layer4)}",
            ]
        )
        lines.extend(_mismatch_diffs(layer4))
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
            lines.extend(_finding_line(finding) for finding in findings)
        else:
            lines.append("یافته‌ای ثبت نشد.")

        narrative = layer3.narrative_fa.strip() if layer3.narrative_fa else ""
        if narrative:
            lines.extend(["", "روایت مشاهدات سند (توصیفی):", narrative])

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
