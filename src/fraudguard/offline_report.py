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
from fraudguard.schemas import LayerStatus, MetadataState, Severity

_TITLE = "گزارش غربالگری کلاسیک سند (نسخهٔ آفلاین بدون VLM)"

_PUBLIC_STATUS_LABELS: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: "در حال بررسی",
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: "در حال بررسی",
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
_METADATA_LABELS: dict[MetadataState, str] = {
    MetadataState.INTACT: "دارای متادیتای دوربین",
    MetadataState.EDITED: "دارای نشانهٔ ویرایش",
    MetadataState.STRIPPED_MESSENGER: "حذف‌شده (پیام‌رسان)",
    MetadataState.STRIPPED_UNKNOWN: "حذف‌شده/نامشخص",
}
_ERROR_LABELS_FA: dict[str, str] = {
    "layer0_failed": "بررسی کیفیت تصویر/تکرار با خطا متوقف شد",
    "layer1_failed": "بررسی متادیتا با خطا متوقف شد",
    "layer2_failed": "تحلیل پیکسلی کلاسیک با خطا متوقف شد",
    "line_consistency_failed": "تحلیل خودسازگاری خطوط سند با خطا متوقف شد",
}


def _finding_line(finding) -> str:
    label = _SEVERITY_LABELS[finding.severity]
    detail = humanize_identifiers_fa(finding.detail_fa)
    location = finding_location_fa(finding)
    suffix = ""
    if location and location not in detail:
        suffix = f" — محل تقریبی: {location}"
    return f"- [{label}] {finding.title_fa}: {detail}{suffix}"


def compose_offline_report(report: OfflineAnalysisReport) -> str:
    """Compose a concise conservative Persian text report from an offline result."""
    public = report.public_result
    internal = report.internal_result
    coverage = to_persian_digits(f"{internal.classical_coverage * 100:.0f}")
    metadata_label = (
        "نامشخص (خطا در بررسی متادیتا)"
        if report.layer1.status is LayerStatus.ERROR
        else _METADATA_LABELS[report.layer1.metadata_state]
    )
    lines: list[str] = [_TITLE]
    if report.claim_id and report.claim_id.strip():
        lines.append(f"شناسه ادعا: {report.claim_id.strip()}")
    lines.extend(
        [
            "",
            "نتیجه کلی",
            f"- وضعیت کاربر: {_PUBLIC_STATUS_LABELS[public.status]}",
            f"- نتیجه داخلی: {_VERDICT_LABELS[internal.verdict]}",
            f"- اولویت بررسی: {_PRIORITY_LABELS[internal.priority]}",
            f"- وضعیت تحلیل: {_ANALYSIS_STATUS_LABELS[internal.analysis_status]}",
            f"- پوشش شواهد کلاسیک: {coverage}٪",
            "- بررسی محتوا: محتوای سند در این نسخه بررسی نشده؛ بررسی محتوایی/انسانی الزامی است.",
            f"- وضعیت متادیتا: {metadata_label}",
            "",
            "یافته‌ها",
        ]
    )
    if report.findings:
        high_count = sum(
            1
            for finding in report.findings
            if finding.severity in (Severity.HIGH, Severity.CRITICAL)
        )
        lines.append(
            f"- جمع‌بندی: {to_persian_digits(str(len(report.findings)))} یافته ثبت شد "
            f"(شدت بالا/بحرانی: {to_persian_digits(str(high_count))})."
        )
        lines.extend(_finding_line(finding) for finding in report.findings)
    else:
        lines.append(
            "یافتهٔ کلاسیکی ثبت نشد؛ این وضعیت به معنی تأیید سلامت سند نیست و بررسی "
            "محتوایی/انسانی الزامی است."
        )
    if report.errors:
        failed = "، ".join(_ERROR_LABELS_FA.get(code, code) for code in report.errors)
        lines.extend(["", f"توجه: برخی بررسی‌ها با خطا مواجه شدند: {failed}"])
    return "\n".join(lines)
