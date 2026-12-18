"""Deterministic Persian plain report for the classical (VLM-free) edition."""

from __future__ import annotations

from fraudguard.offline_schemas import (
    OfflineAnalysisReport,
    OfflineAnalysisStatus,
    OfflinePriority,
    OfflinePublicStatus,
    OfflineVerdict,
)
from fraudguard.persian import to_persian_digits
from fraudguard.report import finding_location_fa, humanize_identifiers_fa
from fraudguard.schemas import Severity

_TITLE = "گزارش غربالگری کلاسیک سند (نسخهٔ آفلاین بدون VLM)"

_PUBLIC_STATUS_LABELS: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: "نیازمند بررسی کارشناس",
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: "نیازمند بررسی محتوایی/انسانی",
    OfflinePublicStatus.RESUBMIT_REQUIRED: "نیاز به تصویر واضح‌تر",
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "موقتاً در دسترس نیست",
}
_VERDICT_LABELS: dict[OfflineVerdict, str] = {
    OfflineVerdict.CLASSICAL_SUSPICION: "مشکوک بر پایهٔ شواهد کلاسیک",
    OfflineVerdict.CLASSICAL_HIGH_SUSPICION: "مشکوک شدید بر پایهٔ شواهد کلاسیک",
    OfflineVerdict.CONTENT_REVIEW_REQUIRED: "نیازمند بررسی محتوایی/انسانی",
    OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT: "کیفیت تصویر ناکافی",
    OfflineVerdict.ANALYSIS_FAILED: "تحلیل ناموفق",
}
_PRIORITY_LABELS: dict[OfflinePriority, str] = {
    OfflinePriority.LOW: "کم",
    OfflinePriority.MEDIUM: "متوسط",
    OfflinePriority.HIGH: "بالا",
    OfflinePriority.CRITICAL: "بحرانی",
}
_ANALYSIS_STATUS_LABELS: dict[OfflineAnalysisStatus, str] = {
    OfflineAnalysisStatus.CLASSICAL_COMPLETE: "بررسی‌های کلاسیک کامل",
    OfflineAnalysisStatus.CLASSICAL_PARTIAL: "بررسی‌های کلاسیک ناقص",
    OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT: "بررسی‌های کلاسیک ناکافی",
    OfflineAnalysisStatus.FAILED: "ناموفق",
}
_SEVERITY_LABELS: dict[Severity, str] = {
    Severity.INFO: "اطلاعاتی",
    Severity.LOW: "کم",
    Severity.MEDIUM: "متوسط",
    Severity.HIGH: "بالا",
    Severity.CRITICAL: "بحرانی",
}
_ERROR_LABELS_FA: dict[str, str] = {
    "layer0_failed": "بررسی کیفیت تصویر/تکرار با خطا متوقف شد",
    "layer1_failed": "بررسی متادیتا با خطا متوقف شد",
    "layer2_failed": "تحلیل پیکسلی کلاسیک با خطا متوقف شد",
    "line_consistency_failed": "تحلیل خودسازگاری خطوط سند با خطا متوقف شد",
}


def _finding_line(report: OfflineAnalysisReport, finding) -> str:
    label = _SEVERITY_LABELS[finding.severity]
    detail = humanize_identifiers_fa(finding.detail_fa)
    location = finding_location_fa(finding)
    suffix = ""
    if location and location not in detail:
        suffix = f" — محل تقریبی: {location}"
    return f"- [{label}] {finding.title_fa}: {detail}{suffix}"


def compose_offline_report(report: OfflineAnalysisReport) -> str:
    """Compose a conservative Persian text report from an offline result."""
    public = report.public_result
    internal = report.internal_result
    coverage = to_persian_digits(f"{internal.classical_coverage * 100:.0f}")
    lines: list[str] = [_TITLE]
    if report.claim_id and report.claim_id.strip():
        lines.append(f"شناسه ادعا: {report.claim_id.strip()}")
    lines.extend(
        [
            "",
            "نتیجه کلی",
            f"- وضعیت عمومی: {_PUBLIC_STATUS_LABELS[public.status]}",
            f"- حکم غربالگری کلاسیک: {_VERDICT_LABELS[internal.verdict]}",
            f"- اولویت بررسی انسانی: {_PRIORITY_LABELS[internal.priority]}",
            f"- وضعیت بررسی‌های کلاسیک: {_ANALYSIS_STATUS_LABELS[internal.analysis_status]}",
            f"- پوشش بررسی‌های کلاسیک: {coverage}٪",
            "- بررسی محتوا: محتوا و فیلدهای سند در این نسخه بررسی نشده‌اند.",
            f"- پیام عمومی: {public.message_fa}",
            "",
            "محدودیت‌ها",
        ]
    )
    lines.extend(f"- {item}" for item in report.limitations_fa)
    lines.extend(["", "یافته‌ها و کاندیدهای کلاسیک"])
    if report.findings:
        high_count = sum(
            1
            for finding in report.findings
            if finding.severity in (Severity.HIGH, Severity.CRITICAL)
        )
        lines.append(
            f"- جمع‌بندی: {to_persian_digits(str(len(report.findings)))} مورد ثبت شد "
            f"(شدت بالا/بحرانی: {to_persian_digits(str(high_count))})."
        )
        lines.extend(_finding_line(report, finding) for finding in report.findings)
    else:
        lines.append(
            "- هیچ یافته یا کاندید کلاسیکی ثبت نشد؛ این وضعیت به معنی تأیید سلامت سند "
            "نیست و بررسی محتوایی/انسانی الزامی است."
        )
    lines.extend(
        [
            "",
            "خلاصهٔ شواهد کلاسیک",
            "- تعداد شواهد ثبت‌شده: "
            f"{to_persian_digits(str(len(report.evidence_package.classical_evidence)))}",
            f"- گروه‌های شاهد قوی: "
            f"{to_persian_digits(str(len(internal.strong_evidence_groups)))}",
            f"- کاندیدهای کمکی/غیرقوی: {to_persian_digits(str(len(internal.weak_evidence_ids)))}",
            f"- نواحی مشکوک پیکسلی (hotspots): {to_persian_digits(str(len(report.hotspots)))}",
            f"- کاندیدهای ناهمگونی خطوط: "
            f"{to_persian_digits(str(len(report.line_consistency_candidates)))}",
            f"- اقدام پیشنهادی: {internal.suggested_action_fa}",
        ]
    )
    if report.errors:
        failed = "، ".join(_ERROR_LABELS_FA.get(code, code) for code in report.errors)
        lines.extend(["", f"توجه: برخی بررسی‌ها با خطا مواجه شدند: {failed}"])
    return "\n".join(lines)
