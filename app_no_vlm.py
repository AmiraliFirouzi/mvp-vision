"""Streamlit dashboard for the standalone classical (VLM-free) edition.

Mirrors the main dashboard flow/tabs without any VLM UI: the customer tab only
shows the conservative public status and uploaded document, the expert tab
shows the classical screening summary/findings, and the technical tab shows the
classical pipeline, detector scores, hotspots/heatmap, evidence, metadata,
archive, raw JSON and logs. It never imports ``.env``/VLM settings or the VLM
pipeline/clients.
"""

from __future__ import annotations

import html
import io
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import streamlit as st
from PIL import Image

from fraudguard.archive import ArchiveError, PhashArchive
from fraudguard.imaging import UnreadableImageError
from fraudguard.logs import LOG_FILE_NAME, configure_logging, read_log_tail
from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_dashboard_css import GLOBAL_CSS
from fraudguard.offline_overlay import render_overlay_preview
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_schemas import (
    OfflineAnalysisReport,
    OfflineAnalysisRequest,
    OfflineAnalysisStatus,
    OfflineEvidencePackage,
    OfflinePriority,
    OfflinePublicStatus,
    OfflineVerdict,
)
from fraudguard.persian import format_money_fa, to_persian_digits
from fraudguard.report import finding_location_fa, humanize_identifiers_fa
from fraudguard.schemas import (
    ArchiveEntry,
    CheckStatus,
    EvidenceItem,
    Finding,
    Layer1Report,
    LayerStatus,
    MetadataState,
    Severity,
)

logger = logging.getLogger("fraudguard.app_no_vlm")

APP_TITLE = "سامانه کلاسیک تشخیص جعل و ممیزی فاکتور بیمه"
DECISION_SUPPORT_LABEL = "ابزار کمک‌تصمیم"
APP_TAGLINE = "ثبت فاکتور، پیگیری وضعیت و بررسی شواهد برای کارشناس خسارت."
OFFLINE_BADGE_LABEL = "نسخهٔ کلاسیک و آفلاین"
TAB_UPLOAD = "ثبت و پیگیری سند"
TAB_REVIEW = "بررسی کارشناس"
TAB_TECHNICAL = "جزئیات فنی و لاگ‌ها"
TAB_EXPERT = TAB_REVIEW
TAB_LAB = TAB_TECHNICAL
SOURCE_UPLOAD = "بارگذاری فایل"
SOURCE_SAMPLE = "انتخاب نمونه"
SAMPLES_DIR = Path("samples")
STATE_REPORT = "fg_offline_report"
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
_OVERLAY_CAPTION = (
    "کادر قرمز: نواحی مشکوک به دست‌کاری پیکسلی · کادر نارنجی: کاندید ناهمگونی "
    "خطوط (کمکی و کالیبره‌نشده)"
)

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
_LAYER_LABELS: dict[int, str] = {
    0: "کیفیت تصویر",
    1: "متادیتا",
    2: "تحلیل پیکسلی",
}
_STATUS_LABELS: dict[LayerStatus, str] = {
    LayerStatus.OK: "موفق",
    LayerStatus.WARNING: "هشدار",
    LayerStatus.ERROR: "خطا",
    LayerStatus.SKIPPED: "ردشده",
}
_OFFLINE_PUBLIC_STATUS_LABELS: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: "در حال بررسی",
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: "در حال بررسی",
    OfflinePublicStatus.RESUBMIT_REQUIRED: "نیاز به تصویر واضح‌تر",
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "موقتاً در دسترس نیست",
}
_OFFLINE_PUBLIC_STATUS_TONES: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: "review",
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: "review",
    OfflinePublicStatus.RESUBMIT_REQUIRED: "warn",
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "muted",
}
_OFFLINE_PUBLIC_NEXT_STEPS: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: (
        "نیازی به ارسال مجدد نیست؛ نتیجه پس از بررسی کارشناس اعلام می‌شود."
    ),
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: (
        "نیازی به ارسال مجدد نیست؛ نتیجه پس از بررسی کارشناس اعلام می‌شود."
    ),
    OfflinePublicStatus.RESUBMIT_REQUIRED: (
        "لطفاً تصویر واضح‌تری از کل سند بارگذاری کنید."
    ),
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "لطفاً چند دقیقهٔ دیگر دوباره تلاش کنید.",
}
_OFFLINE_VERDICT_LABELS: dict[OfflineVerdict, str] = {
    OfflineVerdict.CLASSICAL_SUSPICION: "مشکوک بر پایهٔ شواهد کلاسیک",
    OfflineVerdict.CLASSICAL_HIGH_SUSPICION: "مشکوک شدید بر پایهٔ شواهد کلاسیک",
    OfflineVerdict.CONTENT_REVIEW_REQUIRED: "نیازمند بررسی محتوایی/انسانی",
    OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT: "کیفیت تصویر ناکافی",
    OfflineVerdict.ANALYSIS_FAILED: "تحلیل ناموفق",
}
_OFFLINE_PRIORITY_LABELS: dict[OfflinePriority, str] = {
    OfflinePriority.LOW: "کم",
    OfflinePriority.MEDIUM: "متوسط",
    OfflinePriority.HIGH: "بالا",
    OfflinePriority.CRITICAL: "بحرانی",
}
_OFFLINE_ANALYSIS_STATUS_LABELS: dict[OfflineAnalysisStatus, str] = {
    OfflineAnalysisStatus.CLASSICAL_COMPLETE: "کامل",
    OfflineAnalysisStatus.CLASSICAL_PARTIAL: "ناقص",
    OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT: "ناکافی",
    OfflineAnalysisStatus.FAILED: "ناموفق",
}
_POLICY_CARD_CLASSES: dict[OfflineVerdict, str] = {
    OfflineVerdict.CLASSICAL_SUSPICION: "review",
    OfflineVerdict.CLASSICAL_HIGH_SUSPICION: "reject",
    OfflineVerdict.CONTENT_REVIEW_REQUIRED: "inspect",
    OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT: "inspect",
    OfflineVerdict.ANALYSIS_FAILED: "inspect",
}
_CHECK_STATUS_LABELS: dict[CheckStatus, str] = {
    CheckStatus.PASSED: "بدون یافته",
    CheckStatus.FOUND: "یافته",
    CheckStatus.ERROR: "خطا",
    CheckStatus.SKIPPED: "ردشده",
    CheckStatus.NOT_APPLICABLE: "قابل اجرا نبود",
}
_SOURCE_LABELS: dict[str, str] = {
    "pixel_ela": "ELA (فشرده‌سازی)",
    "pixel_srm": "SRM (نویز باقی‌مانده)",
    "pixel_erasure": "پاک‌کن/وصلهٔ سفید",
    "pixel_residual_stats": "آمار باقی‌مانده",
    "pixel_color_channels": "رنگ جوهر",
    "pixel_copy_move": "کپی-جابه‌جایی",
    "pixel_resampling": "بازنمونه‌گیری",
    "pixel_noise_map": "ناهمگونی نویز محلی",
    "pixel_line_consistency": "ناهمگونی خطوط سند",
    "pixel_fusion": "تلفیق پیکسلی",
    "quality": "کیفیت تصویر",
    "metadata": "متادیتا",
    "pixel": "تحلیل پیکسلی",
}
_DETECTOR_LABELS: dict[str, tuple[str, bool]] = {
    "ela": ("ELA (فشرده‌سازی)", False),
    "srm": ("SRM (نویز باقی‌مانده)", False),
    "erasure": ("پاک‌کن/وصلهٔ سفید", False),
    "residual_stats": ("آمار باقی‌مانده", True),
    "color_channels": ("رنگ جوهر", True),
    "copy_move": ("کپی-جابه‌جایی", True),
    "resampling": ("بازنمونه‌گیری", True),
}
_CHECK_LABELS_FA: dict[str, str] = {
    "layer0_quality": "کیفیت تصویر",
    "layer1_metadata": "متادیتا",
    "layer2_pixel": "تحلیل پیکسلی",
    "line_consistency": "خودسازگاری خطوط سند",
}
_ERROR_LABELS_FA: dict[str, str] = {
    "layer0_failed": "بررسی کیفیت تصویر/تکرار با خطا متوقف شد",
    "layer1_failed": "بررسی متادیتا با خطا متوقف شد",
    "layer2_failed": "تحلیل پیکسلی با خطا متوقف شد",
    "line_consistency_failed": "بررسی خودسازگاری خطوط با خطا متوقف شد",
}
OFFLINE_BANNER_TEXT = (
    "بدون خواندن محتوای سند؛ خروجی صرفاً غربالگری شواهد فایل/تصویر است و "
    "به‌تنهایی سند را سالم اعلام نمی‌کند."
)


BRAND_NAME = "بیمه"
_BRAND_MARK_SVG = (
    '<svg class="fg-brand-mark" viewBox="0 0 32 32" width="32" height="32" fill="none" '
    'aria-hidden="true" focusable="false">'
    '<path d="M16 3.5 26 7.2V15c0 6.1-4.1 10.7-10 12.9C10.1 25.7 6 21.1 6 15V7.2L16 3.5Z" '
    'stroke="#0C2D6D" stroke-width="1.6" stroke-linejoin="round"/>'
    '<path d="M10.5 16.5C12 11.5 20 21.5 21.5 16.5" stroke="#1A4CAC" stroke-width="1.6" '
    'stroke-linecap="round"/>'
    '<path d="M10.5 16.5C12 21.5 20 11.5 21.5 16.5" stroke="#1A4CAC" stroke-width="1.6" '
    'stroke-linecap="round"/>'
    "</svg>"
)
_WEAVE_SVG = (
    '<svg class="fg-weave" width="88" height="10" viewBox="0 0 88 10" fill="none" '
    'aria-hidden="true" focusable="false">'
    '<path d="M2 5C9 .5 16 .5 23 5S37 9.5 44 5 58 .5 65 5 79 9.5 86 5" '
    'stroke="#1A4CAC" stroke-width="1.5" stroke-linecap="round"/>'
    '<path d="M2 5C9 9.5 16 9.5 23 5S37 .5 44 5 58 9.5 65 5 79 .5 86 5" '
    'stroke="#0C2D6D" stroke-opacity=".45" stroke-width="1.5" stroke-linecap="round"/>'
    "</svg>"
)
_ICON_PATHS: dict[str, str] = {
    "clipboard-list": (
        '<rect width="8" height="4" x="8" y="2" rx="1" ry="1"/>'
        '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'
        '<path d="M12 11h4"/><path d="M12 16h4"/>'
        '<path d="M8 11h.01"/><path d="M8 16h.01"/>'
    ),
    "scan-line": (
        '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
        '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
        '<path d="M7 12h10"/>'
    ),
    "shield-check": (
        '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 '
        '1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>'
        '<path d="m9 12 2 2 4-4"/>'
    ),
    "search": '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "octagon-alert": (
        '<path d="M12 16h.01"/><path d="M12 8v4"/>'
        '<path d="M15.312 2a2 2 0 0 1 1.414.586l4.688 4.688A2 2 0 0 1 22 8.688v6.624'
        'a2 2 0 0 1-.586 1.414l-4.688 4.688a2 2 0 0 1-1.414.586H8.688a2 2 0 0 1-1.414-.586'
        'l-4.688-4.688A2 2 0 0 1 2 15.312V8.688a2 2 0 0 1 .586-1.414l4.688-4.688A2 2 0 0 1 '
        '8.688 2z"/>'
    ),
    "circle-help": (
        '<circle cx="12" cy="12" r="10"/>'
        '<path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>'
    ),
}
_OFFLINE_VERDICT_ICONS: dict[OfflineVerdict, str] = {
    OfflineVerdict.CLASSICAL_SUSPICION: "search",
    OfflineVerdict.CLASSICAL_HIGH_SUSPICION: "octagon-alert",
    OfflineVerdict.CONTENT_REVIEW_REQUIRED: "circle-help",
    OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT: "circle-help",
    OfflineVerdict.ANALYSIS_FAILED: "circle-help",
}


def _icon_svg(name: str, *, size: int = 18) -> str:
    return (
        f'<svg class="fg-icon" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true" focusable="false">{_ICON_PATHS[name]}</svg>'
    )


def inject_global_styles() -> None:
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


def render_offline_banner_html() -> str:
    return (
        '<div class="fg-offline-banner" dir="rtl">'
        f"<b>{html.escape(OFFLINE_BADGE_LABEL)}</b>"
        f'<div class="fg-offline-sub">{html.escape(OFFLINE_BANNER_TEXT)}</div>'
        "</div>"
    )


def render_header() -> None:
    st.markdown(
        '<header class="fg-hero" dir="rtl" lang="fa">'
        '<div class="fg-brand-row">'
        f'<div class="fg-brand">{_BRAND_MARK_SVG}'
        f'<span class="fg-brand-name">{BRAND_NAME}</span></div>'
        f'<span class="fg-masthead-note">{DECISION_SUPPORT_LABEL}</span>'
        "</div>"
        f'<h1 class="fg-title">{APP_TITLE}</h1>'
        f'<p class="fg-tagline">{APP_TAGLINE}</p>'
        f'<div class="fg-weave-rule" aria-hidden="true">{_WEAVE_SVG}</div>'
        "</header>",
        unsafe_allow_html=True,
    )


def build_settings() -> OfflineSettings:
    """Build standalone offline settings (no .env/env VLM fields)."""
    return OfflineSettings()


def log_file_path(settings: OfflineSettings) -> Path:
    return Path(settings.log_dir) / LOG_FILE_NAME


def build_request(
    *,
    uploaded_bytes: bytes | None = None,
    sample_path: Path | None = None,
    claim_id: str | None = None,
) -> OfflineAnalysisRequest:
    if (uploaded_bytes is None) == (sample_path is None):
        raise ValueError("provide exactly one of uploaded_bytes or sample_path")
    normalized_claim = claim_id.strip() if claim_id and claim_id.strip() else None
    if uploaded_bytes is not None:
        return OfflineAnalysisRequest(file_bytes=uploaded_bytes, claim_id=normalized_claim)
    return OfflineAnalysisRequest(file_path=sample_path, claim_id=normalized_claim)


def list_sample_files(samples_dir: Path) -> list[Path]:
    if not samples_dir.is_dir():
        return []
    files = [
        path
        for path in samples_dir.iterdir()
        if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES
    ]
    return sorted(files, key=lambda path: path.name.lower())


def severity_label(severity: Severity) -> str:
    return _SEVERITY_LABELS[severity]


def metadata_state_label(layer1: Layer1Report) -> str:
    if layer1.status is LayerStatus.ERROR:
        return "نامشخص (خطا در بررسی متادیتا)"
    return _METADATA_LABELS[layer1.metadata_state]


def layer_status_label(status: LayerStatus) -> str:
    return _STATUS_LABELS[status]


def format_score(score: float) -> str:
    return format_money_fa(Decimal(str(score)), unit="")


def format_number_fa(value: int | float | str) -> str:
    if isinstance(value, (int, float)):
        return format_money_fa(Decimal(str(value)), unit="")
    return to_persian_digits(value)


def format_datetime_fa(value: datetime) -> str:
    return to_persian_digits(value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"))


def resolve_artifact_path(
    report: OfflineAnalysisReport, recorded_path: str | None, artifacts_dir: Path
) -> Path | None:
    if not recorded_path:
        return None
    recorded = Path(recorded_path)
    candidates = (artifacts_dir / report.analysis_id / recorded.name, recorded)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def resolve_overlay_path(
    report: OfflineAnalysisReport, artifacts_dir: Path
) -> Path | None:
    return resolve_artifact_path(report, report.layer2.overlay_path, artifacts_dir)


def clear_stored_report() -> None:
    st.session_state.pop(STATE_REPORT, None)


def _clear_on_input_change() -> None:
    clear_stored_report()


def render_decision_card_html(report: OfflineAnalysisReport) -> str:
    result = report.internal_result
    css = _POLICY_CARD_CLASSES[result.verdict]
    verdict = html.escape(_OFFLINE_VERDICT_LABELS[result.verdict])
    priority = html.escape(_OFFLINE_PRIORITY_LABELS[result.priority])
    analysis = html.escape(_OFFLINE_ANALYSIS_STATUS_LABELS[result.analysis_status])
    coverage_pct = round(result.classical_coverage * 100)
    coverage = html.escape(format_number_fa(coverage_pct))
    seal = _icon_svg(_OFFLINE_VERDICT_ICONS.get(result.verdict, "circle-help"), size=24)
    return (
        f'<div class="fg-card fg-result-card fg-decision-{css}" dir="rtl">'
        '<div class="fg-result-main">'
        f'<div class="fg-seal" aria-hidden="true">{seal}</div>'
        '<div class="fg-result-copy">'
        '<div class="fg-card-label">نتیجهٔ سیاست غربالگری کلاسیک</div>'
        f'<div class="fg-decision">{verdict}</div>'
        '<div class="fg-pill-row">'
        f'<span class="fg-pill">اولویت بررسی: <b>{priority}</b></span>'
        f'<span class="fg-pill">وضعیت تحلیل: <b>{analysis}</b></span>'
        '<span class="fg-offline-chip">محتوا بررسی نشده</span>'
        "</div>"
        "</div>"
        "</div>"
        '<div class="fg-score-box">'
        '<div class="fg-score-label">پوشش شواهد کلاسیک</div>'
        f'<div class="fg-score-value">{coverage}<span>٪</span></div>'
        '<div class="fg-score-track">'
        f'<div class="fg-score-fill" style="width: {coverage_pct}%"></div>'
        "</div>"
        "</div>"
        '<div class="fg-card-note">'
        "این خروجی فقط غربالگری شواهد کلاسیک است؛ محتوا بررسی نشده و تصمیم نهایی با "
        "بازبین انسانی است."
        "</div>"
        "</div>"
    )


def render_finding_card_html(finding: Finding) -> str:
    severity = html.escape(severity_label(finding.severity))
    layer = html.escape(_LAYER_LABELS.get(finding.layer, "شواهد کلاسیک"))
    title = html.escape(finding.title_fa)
    detail = html.escape(humanize_identifiers_fa(finding.detail_fa))
    code = html.escape(finding.code)
    location = finding_location_fa(finding)
    location_html = (
        f'<div class="fg-finding-location">محل تقریبی: {html.escape(location)}</div>'
        if location
        else ""
    )
    return (
        f'<div class="fg-finding fg-sev-{finding.severity.value}" dir="rtl">'
        '<div class="fg-finding-meta">'
        f"<span>شدت: {severity}</span>"
        f'<span><span class="fg-finding-code">{code}</span>'
        f" · لایه {to_persian_digits(str(finding.layer))} — {layer}</span>"
        "</div>"
        f'<div class="fg-finding-title">{title}</div>'
        f'<div class="fg-finding-detail">{detail}</div>'
        f"{location_html}"
        "</div>"
    )


def render_result_bar_html(report: OfflineAnalysisReport) -> str:
    analysis_id = html.escape(report.analysis_id)
    created = html.escape(format_datetime_fa(report.created_at))
    return (
        '<div class="fg-result-bar" dir="rtl">'
        '<span class="fg-mini-chip fg-mini-chip-accent">نتیجه آخرین تحلیل</span>'
        f'<span class="fg-mini-chip">شناسه اجرا: <b dir="ltr">{analysis_id}</b></span>'
        '<span class="fg-mini-chip">حالت: <b>کلاسیک و آفلاین</b></span>'
        f'<span class="fg-mini-chip">زمان ثبت: <bdi class="fg-ltr" dir="ltr">{created}</bdi></span>'
        "</div>"
    )


def render_table_html(
    *,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    empty_text: str = "موردی ثبت نشد.",
) -> str:
    if not rows:
        return f'<div class="fg-empty-inline" dir="rtl">{html.escape(empty_text)}</div>'
    head = "".join(f"<th>{html.escape(header)}</th>" for header in headers)
    body = "".join(
        "<tr>"
        + "".join(f"<td><bdi>{html.escape(str(cell))}</bdi></td>" for cell in row)
        + "</tr>"
        for row in rows
    )
    return (
        '<div class="fg-table-wrap" dir="rtl">'
        '<table class="fg-table"><thead><tr>'
        f"{head}</tr></thead><tbody>{body}</tbody></table>"
        "</div>"
    )


def _line_consistency_status(report: OfflineAnalysisReport) -> LayerStatus:
    status = report.evidence_package.check_statuses.get("line_consistency")
    if status is CheckStatus.ERROR:
        return LayerStatus.ERROR
    if status is CheckStatus.FOUND:
        return LayerStatus.WARNING
    if status in (CheckStatus.PASSED, CheckStatus.NOT_APPLICABLE):
        return LayerStatus.OK
    return LayerStatus.SKIPPED


def _pipeline_meta(*, duration_ms: int | None) -> str:
    meta = (
        f"زمان: {format_number_fa(duration_ms)} میلی‌ثانیه"
        if duration_ms is not None
        else "—"
    )
    return f'<div class="fg-pipeline-meta">{meta}</div>'


def render_pipeline_overview_html(report: OfflineAnalysisReport) -> str:
    steps: list[dict[str, object]] = [
        {
            "num": "۱",
            "title": "کیفیت تصویر",
            "desc": "کنترل وضوح و جست‌وجوی سند تکراری در آرشیو",
            "status": report.layer0.status,
            "meta": _pipeline_meta(duration_ms=report.durations_ms.get("layer0")),
        },
        {
            "num": "۲",
            "title": "متادیتا",
            "desc": "بررسی EXIF/XMP و نشانه‌های فایل",
            "status": report.layer1.status,
            "meta": _pipeline_meta(duration_ms=report.durations_ms.get("layer1")),
        },
        {
            "num": "۳",
            "title": "تحلیل پیکسلی کلاسیک",
            "desc": "تحلیل نواحی مشکوک پیکسلی سند",
            "status": report.layer2.status,
            "meta": _pipeline_meta(duration_ms=report.durations_ms.get("layer2")),
        },
        {
            "num": "۴",
            "title": "خودسازگاری خطوط سند",
            "desc": "بررسی ناهمگونی ظاهری خطوط متن",
            "status": _line_consistency_status(report),
            "meta": _pipeline_meta(
                duration_ms=report.durations_ms.get("line_consistency")
            ),
        },
    ]
    cards: list[str] = []
    for step in steps:
        status = step["status"]
        status_label = layer_status_label(status)  # type: ignore[arg-type]
        status_class = html.escape(status.value)  # type: ignore[union-attr]
        cards.append(
            '<div class="fg-pipeline-card">'
            '<div class="fg-pipeline-head">'
            f'<span class="fg-step-num">{step["num"]}</span>'
            f'<span class="fg-pipeline-title">{html.escape(str(step["title"]))}</span>'
            f'<span class="fg-status fg-status-{status_class}">'
            f"{html.escape(status_label)}</span>"
            "</div>"
            f'<div class="fg-pipeline-desc">{html.escape(str(step["desc"]))}</div>'
            f'{step["meta"]}'
            "</div>"
        )
    return f'<div class="fg-pipeline-grid" dir="rtl">{"".join(cards)}</div>'


def render_detector_scores_html(report: OfflineAnalysisReport) -> str:
    scores = report.layer2.detector_scores
    if not scores:
        return (
            '<div class="fg-empty-inline" dir="rtl">'
            "امتیاز تحلیل‌گری برای این اجرا ثبت نشد."
            "</div>"
        )
    evidence_by_source = {
        item.source: item for item in report.layer2.detector_evidence
    }
    cards: list[str] = []
    for method, score in scores.items():
        label, auxiliary = _DETECTOR_LABELS.get(
            method, (humanize_identifiers_fa(method), False)
        )
        evidence = evidence_by_source.get(f"pixel_{method}")
        not_applicable = evidence is not None and (
            evidence.status is CheckStatus.NOT_APPLICABLE or not evidence.applicable
        )
        tags: list[str] = []
        if auxiliary:
            tags.append("کمکی")
        if not_applicable:
            tags.append("قابل اجرا نبود")
        elif evidence is not None and evidence.status is CheckStatus.ERROR:
            tags.append("خطا")
        tag = (
            f'<span class="fg-detector-tag">{" · ".join(tags)}</span>'
            if tags
            else ""
        )
        value = (
            "—"
            if auxiliary or not_applicable
            else format_number_fa(round(float(score), 1))
        )
        cards.append(
            '<div class="fg-detector-card">'
            f'<span class="fg-detector-name">{html.escape(label)}{tag}</span>'
            f'<span class="fg-detector-score">{html.escape(value)}</span>'
            "</div>"
        )
    return f'<div class="fg-detector-grid" dir="rtl">{"".join(cards)}</div>'


def render_hotspots_table_html(report: OfflineAnalysisReport) -> str:
    rows: list[tuple[str, str, str]] = []
    for hotspot in report.layer2.hotspots:
        bbox_text = "(" + "، ".join(format_number_fa(value) for value in hotspot.bbox) + ")"
        rows.append(
            (
                bbox_text,
                format_number_fa(round(hotspot.score, 2)),
                hotspot.method,
            )
        )
    return render_table_html(
        headers=("محدوده (x، y، w، h)", "امتیاز", "روش"),
        rows=rows,
        empty_text="ناحیه مشکوکی ثبت نشد.",
    )


def _candidate_rule_label(raw_metrics: dict[str, object]) -> str:
    rule = raw_metrics.get("candidate_rule")
    if rule == "extreme_geometry":
        return "انحراف شدید هندسی یک شاخص"
    if rule == "multi_metric":
        return "چند شاخص"
    if rule:
        return humanize_identifiers_fa(str(rule))
    return "—"


def _candidate_metrics_text(item: EvidenceItem) -> str:
    raw_metrics = item.raw_metrics if isinstance(item.raw_metrics, dict) else {}
    flagged = raw_metrics.get("flagged_metrics")
    if not isinstance(flagged, list):
        flagged = []
    comparisons = raw_metrics.get("comparisons")
    if not isinstance(comparisons, dict):
        comparisons = {}
    parts: list[str] = []
    for metric in flagged:
        metric_name = str(metric)
        comparison = comparisons.get(metric_name)
        if isinstance(comparison, dict):
            value = format_number_fa(
                round(float(comparison.get("value", 0.0)), 2)
            )
            reference = format_number_fa(
                round(float(comparison.get("reference_median", 0.0)), 2)
            )
            relative = format_number_fa(
                round(float(comparison.get("relative_deviation", 0.0)), 2)
            )
            robust_z = format_number_fa(
                round(float(comparison.get("robust_z", 0.0)), 2)
            )
            parts.append(
                f"{metric_name}: {value} در برابر {reference} "
                f"(انحراف {relative}، z={robust_z})"
            )
        else:
            parts.append(metric_name)
    if not parts:
        return "—"
    return "؛ ".join(parts)


def render_line_candidates_html(report: OfflineAnalysisReport) -> str:
    rows: list[tuple[str, str, str, str]] = []
    for item in report.line_consistency_candidates:
        raw_metrics = item.raw_metrics if isinstance(item.raw_metrics, dict) else {}
        line_index = raw_metrics.get("line_index")
        line_text = format_number_fa(line_index) if line_index is not None else "—"
        if item.bbox is not None:
            bbox_text = "(" + "، ".join(
                format_number_fa(value) for value in item.bbox
            ) + ")"
        else:
            bbox_text = "—"
        rows.append(
            (
                line_text,
                bbox_text,
                _candidate_rule_label(raw_metrics),
                _candidate_metrics_text(item),
            )
        )
    return render_table_html(
        headers=(
            "خط",
            "محدوده (x، y، w، h)",
            "قاعدهٔ کاندید",
            "شاخص‌های علامت‌خورده (مقدار در برابر مرجع)",
        ),
        rows=rows,
        empty_text="کاندید ناهمگونی خطی ثبت نشد.",
    )


def render_metadata_summary_html(report: OfflineAnalysisReport) -> str:
    layer1 = report.layer1
    summary = report.metadata_summary
    state = html.escape(metadata_state_label(layer1))
    state_class = (
        "fg-chip fg-chip-warn" if layer1.status is not LayerStatus.OK else "fg-chip fg-chip-ok"
    )
    chips = [f'<span class="{state_class}">وضعیت متادیتا: {state}</span>']
    chips.append(
        f'<span class="fg-chip">فیلدهای EXIF: '
        f"{format_number_fa(summary.exif_fields_count)}</span>"
    )
    chips.append(
        f'<span class="fg-chip">فیلدهای XMP: '
        f"{format_number_fa(summary.xmp_fields_count)}</span>"
    )
    if summary.xmp_history_events:
        chips.append(
            f'<span class="fg-chip fg-chip-warn">رویدادهای تاریخچهٔ XMP: '
            f"{format_number_fa(summary.xmp_history_events)}</span>"
        )
    if summary.timestamp_anomalies_count:
        chips.append(
            f'<span class="fg-chip fg-chip-warn">ناهنجاری‌های زمانی: '
            f"{format_number_fa(summary.timestamp_anomalies_count)}</span>"
        )
    if summary.dimension_mismatch_detected:
        chips.append(
            '<span class="fg-chip fg-chip-warn">'
            "ناهمخوانی ابعاد اعلام‌شدهٔ EXIF با تصویر</span>"
        )
    if summary.metadata_conflicts_count:
        chips.append(
            '<span class="fg-chip fg-chip-warn">ناهم‌خوانی EXIF/XMP: '
            f"{format_number_fa(summary.metadata_conflicts_count)}</span>"
        )
    if layer1.editor_markers:
        for marker in layer1.editor_markers:
            chips.append(
                f'<span class="fg-chip fg-chip-warn">'
                f"نشانهٔ ویرایش: {html.escape(marker)}</span>"
            )
    else:
        chips.append('<span class="fg-chip">نشانهٔ ویرایش: ندارد</span>')
    if layer1.messenger_markers:
        for marker in layer1.messenger_markers:
            chips.append(
                f'<span class="fg-chip fg-chip-warn">'
                f"نشانهٔ پیام‌رسان: {html.escape(marker)}</span>"
            )
    else:
        chips.append('<span class="fg-chip">نشانهٔ پیام‌رسان: ندارد</span>')
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


def _format_count_map(values: object) -> str:
    if not isinstance(values, dict) or not values:
        return "ندارد"
    return "، ".join(
        f"{name}×{format_number_fa(int(count))}"
        for name, count in values.items()
    )


def render_file_structure_html(report: OfflineAnalysisReport) -> str:
    structure = report.metadata_summary.file_structure
    rows: list[tuple[str, str]] = []
    if structure:
        fmt = str(structure.get("format", "UNKNOWN"))
        rows.append(("قالب فایل", fmt))
        rows.append(
            ("حجم فایل (بایت)", format_number_fa(int(structure.get("size_bytes", 0))))
        )
        trailing = int(structure.get("trailing_bytes", 0))
        rows.append(
            (
                "دادهٔ پس از پایان تصویر (بایت)",
                format_number_fa(trailing),
            )
        )
        jpeg = structure.get("jpeg")
        if isinstance(jpeg, dict):
            rows.append(
                ("وضعیت پایان JPEG (EOI)", "یافت شد" if jpeg.get("eoi_found") else "یافت نشد")
            )
            rows.append(
                (
                    "تعداد جدول‌های کوانتیزاسیون",
                    format_number_fa(int(jpeg.get("quantization_table_count", 0))),
                )
            )
            if "luma_quantization_sum" in jpeg:
                rows.append(
                    (
                        "مجموع جدول کوانتیزاسیون روشنایی",
                        format_number_fa(int(jpeg["luma_quantization_sum"])),
                    )
                )
            if "luma_quantization_min" in jpeg and "luma_quantization_max" in jpeg:
                rows.append(
                    (
                        "بازهٔ جدول کوانتیزاسیون روشنایی",
                        f"{format_number_fa(int(jpeg['luma_quantization_min']))}–"
                        f"{format_number_fa(int(jpeg['luma_quantization_max']))}",
                    )
                )
            if "chroma_quantization_sum" in jpeg:
                rows.append(
                    (
                        "مجموع جدول کوانتیزاسیون رنگ",
                        format_number_fa(int(jpeg["chroma_quantization_sum"])),
                    )
                )
            if "ijg_quality_estimate" in jpeg:
                distance = int(jpeg.get("ijg_table_distance", 0))
                quality_label = (
                    "استاندارد IJG"
                    if jpeg.get("ijg_table_matches_standard")
                    else f"فاصلهٔ جدول: {format_number_fa(distance)}"
                )
                rows.append(
                    (
                        "تخمین کیفیت جدول IJG",
                        f"{format_number_fa(int(jpeg['ijg_quality_estimate']))} "
                        f"({quality_label})",
                    )
                )
            if "progressive" in jpeg:
                rows.append(
                    (
                        "نوع فشرده‌سازی JPEG",
                        "Progressive" if jpeg.get("progressive") else "Baseline",
                    )
                )
            if jpeg.get("chroma_subsampling"):
                rows.append(
                    (
                        "زیرنمونه‌برداری رنگ (Chroma)",
                        str(jpeg["chroma_subsampling"]),
                    )
                )
            rows.append(("بخش‌های APP/COM", _format_count_map(jpeg.get("segments"))))
            rows.append(
                (
                    "تعداد کامنت‌های JPEG",
                    format_number_fa(int(jpeg.get("comment_count", 0))),
                )
            )
            rows.append(
                (
                    "حجم کامنت‌های JPEG (بایت)",
                    format_number_fa(int(jpeg.get("comment_bytes", 0))),
                )
            )
        png = structure.get("png")
        if isinstance(png, dict):
            rows.append(
                ("وضعیت پایان PNG (IEND)", "یافت شد" if png.get("iend_found") else "یافت نشد")
            )
            rows.append(("بخش‌های PNG", _format_count_map(png.get("chunks"))))
            text_keys = png.get("text_keys")
            if isinstance(text_keys, list) and text_keys:
                rows.append(
                    ("کلیدهای متن PNG", "، ".join(str(key) for key in text_keys))
                )
            else:
                rows.append(("کلیدهای متن PNG", "ندارد"))
    return render_table_html(
        headers=("ویژگی ساختاری", "مقدار"),
        rows=rows,
        empty_text="اطلاعات ساختاری فایل در دسترس نیست.",
    )


def render_exif_table_html(report: OfflineAnalysisReport) -> str:
    rows = [(key, value) for key, value in sorted(report.layer1.exif.items())]
    return render_table_html(
        headers=("فیلد", "مقدار"),
        rows=rows,
        empty_text="هیچ فیلد EXIF استخراج نشد.",
    )


def render_xmp_table_html(report: OfflineAnalysisReport) -> str:
    rows = [(key, value) for key, value in sorted(report.layer1.xmp.items())]
    return render_table_html(
        headers=("فیلد", "مقدار"),
        rows=rows,
        empty_text="هیچ فیلد XMP استخراج نشد.",
    )


def render_xmp_history_table_html(report: OfflineAnalysisReport) -> str:
    if not report.layer1.xmp_history:
        return ""
    rows = [
        (
            event.get("action", ""),
            event.get("software_agent", ""),
            event.get("when", ""),
            event.get("instance_id", ""),
        )
        for event in report.layer1.xmp_history
    ]
    return render_table_html(
        headers=("عملیات", "نرم‌افزار", "زمان", "شناسه نمونه"),
        rows=rows,
        empty_text="رویداد تاریخچهٔ XMP ثبت نشد.",
    )


def render_timestamp_anomalies_html(report: OfflineAnalysisReport) -> str:
    anomalies = report.layer1.timestamp_anomalies
    if not anomalies:
        return ""
    rows = [(anomaly.field, anomaly.value, anomaly.reason_fa) for anomaly in anomalies]
    return render_table_html(
        headers=("فیلد زمان", "مقدار", "توضیح"),
        rows=rows,
    )


def render_duplicates_table_html(report: OfflineAnalysisReport) -> str:
    rows = [
        (
            candidate.doc_id,
            candidate.filename,
            format_number_fa(candidate.hamming_distance),
            format_datetime_fa(candidate.created_at),
        )
        for candidate in report.layer0.duplicate_candidates
    ]
    return render_table_html(
        headers=("شناسه سند", "نام فایل", "فاصله همینگ", "زمان ثبت"),
        rows=rows,
        empty_text="سند مشابهی در آرشیو پیدا نشد.",
    )


def load_archive_entries(path: Path) -> tuple[list[ArchiveEntry], str | None]:
    try:
        entries = PhashArchive(path).entries()
    except ArchiveError as exc:
        return [], f"خواندن آرشیو ناموفق بود: {exc}"
    return entries, None


def render_archive_table_html(entries: Sequence[ArchiveEntry]) -> str:
    rows = [
        (
            entry.doc_id,
            entry.filename,
            entry.phash_hex,
            entry.source,
            format_datetime_fa(entry.created_at),
        )
        for entry in entries
    ]
    return render_table_html(
        headers=("شناسه سند", "نام فایل", "pHash", "منبع", "زمان ثبت"),
        rows=rows,
        empty_text="آرشیو هنوز خالی است.",
    )


def render_empty_state_html(*, icon: str, title: str, text: str) -> str:
    return (
        '<div class="fg-empty" dir="rtl">'
        f'<div class="fg-empty-icon">{icon}</div>'
        f'<div class="fg-empty-title">{html.escape(title)}</div>'
        f'<div class="fg-empty-text">{html.escape(text)}</div>'
        "</div>"
    )


def resolve_source_document_path(
    report: OfflineAnalysisReport, artifacts_dir: Path
) -> Path | None:
    base = Path(artifacts_dir) / report.analysis_id
    for name in ("document.jpg", "document.png"):
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def render_public_result_card_html(report: OfflineAnalysisReport) -> str:
    public = report.public_result
    tone = _OFFLINE_PUBLIC_STATUS_TONES[public.status]
    label = html.escape(_OFFLINE_PUBLIC_STATUS_LABELS[public.status])
    message_html = html.escape(public.message_fa)
    analysis_html = html.escape(public.analysis_id)
    next_step = html.escape(_OFFLINE_PUBLIC_NEXT_STEPS[public.status])
    return (
        f'<div class="fg-public-card fg-public-{tone}" dir="rtl">'
        '<div class="fg-public-kicker">وضعیت درخواست شما</div>'
        f'<div class="fg-public-status">{label}</div>'
        f'<div class="fg-public-message">{message_html}</div>'
        '<div class="fg-public-meta">'
        f'<span>کد پیگیری: <b class="fg-public-code">{analysis_html}</b></span>'
        f'<span class="fg-public-note">{next_step}</span>'
        "</div>"
        "</div>"
    )


def render_internal_result_strip_html(report: OfflineAnalysisReport) -> str:
    result = report.internal_result
    coverage = format_number_fa(round(result.classical_coverage * 100)) + "٪"
    items = [
        ("نتیجهٔ داخلی", _OFFLINE_VERDICT_LABELS[result.verdict]),
        ("اولویت بررسی", _OFFLINE_PRIORITY_LABELS[result.priority]),
        ("وضعیت تحلیل", _OFFLINE_ANALYSIS_STATUS_LABELS[result.analysis_status]),
        ("پوشش شواهد", coverage),
    ]
    cards = "".join(
        '<div class="fg-internal-item">'
        f'<div class="fg-internal-label">{html.escape(label)}</div>'
        f'<div class="fg-internal-value">{html.escape(value)}</div>'
        "</div>"
        for label, value in items
    )
    chips = [
        '<span class="fg-offline-chip">محتوا بررسی نشده</span>',
        '<span class="fg-chip">نیاز به بازبینی انسانی</span>',
    ]
    return (
        f'<div class="fg-internal-strip" dir="rtl">{cards}</div>'
        f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'
    )


def _source_label(source: str) -> str:
    if source in _SOURCE_LABELS:
        return _SOURCE_LABELS[source]
    if source.startswith("pixel_"):
        method = source.removeprefix("pixel_")
        if method in _DETECTOR_LABELS:
            return _DETECTOR_LABELS[method][0]
    return humanize_identifiers_fa(source)


def render_evidence_summary_html(package: OfflineEvidencePackage) -> str:
    chips = [
        '<span class="fg-chip">'
        f"پوشش تحلیل: {format_number_fa(round(package.classical_coverage * 100))}٪</span>",
    ]
    if package.missing_checks:
        labels = "، ".join(
            html.escape(_CHECK_LABELS_FA.get(item, humanize_identifiers_fa(item)))
            for item in package.missing_checks
        )
        chips.append(f'<span class="fg-chip fg-chip-warn">بررسی‌های ناقص: {labels}</span>')
    if package.archive_matches:
        chips.append(
            '<span class="fg-chip fg-chip-warn">'
            f"سند مشابه در آرشیو: {format_number_fa(len(package.archive_matches))}</span>"
        )
    auxiliary_count = sum(
        1
        for item in package.classical_evidence
        if item.status is CheckStatus.FOUND
        and bool(item.raw_metrics.get("auxiliary", False))
    )
    if auxiliary_count:
        chips.append(
            '<span class="fg-chip fg-chip-warn">'
            f"کاندید کمکی/کالیبره‌نشده: {format_number_fa(auxiliary_count)}</span>"
        )
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


def render_evidence_table_html(package: OfflineEvidencePackage) -> str:
    if not package.classical_evidence:
        return (
            '<div class="fg-empty-inline" dir="rtl">'
            "شاهد ساخت‌یافته‌ای در بستهٔ شواهد ثبت نشده است."
            "</div>"
        )
    rows: list[tuple[str, str, str, str]] = []
    for item in package.classical_evidence:
        status_label = _CHECK_STATUS_LABELS.get(item.status, item.status.value)
        if item.status is CheckStatus.FOUND and bool(
            item.raw_metrics.get("auxiliary", False)
        ):
            status_label = f"{status_label} · کمکی/کالیبره‌نشده"
        rows.append(
            (
                _source_label(item.source),
                status_label,
                severity_label(item.severity),
                humanize_identifiers_fa(item.summary_fa),
            )
        )
    return render_table_html(
        headers=("منبع", "وضعیت", "شدت", "توضیح"),
        rows=rows,
        empty_text="شاهد ساخت‌یافته‌ای در بستهٔ شواهد ثبت نشده است.",
    )


def _image_thumbnail_bytes(
    source: bytes | str, *, max_width: int, max_height: int
) -> bytes | None:
    try:
        if isinstance(source, bytes):
            image = Image.open(io.BytesIO(source))
        else:
            image = Image.open(source)
        with image:
            rgb = image.convert("RGB")
            rgb.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            rgb.save(buffer, format="JPEG", quality=85)
            return buffer.getvalue()
    except Exception:
        return None


def _render_customer_result_preview(
    report: OfflineAnalysisReport,
    settings: OfflineSettings,
    *,
    uploaded_bytes: bytes | None,
    sample_path: Path | None,
) -> None:
    st.markdown(render_public_result_card_html(report), unsafe_allow_html=True)
    document_path = resolve_source_document_path(report, settings.artifacts_dir)
    preview: bytes | str | None = None
    if document_path is not None:
        preview = str(document_path)
    elif uploaded_bytes is not None:
        preview = uploaded_bytes
    elif sample_path is not None:
        preview = str(sample_path)
    if preview is not None:
        thumbnail = _image_thumbnail_bytes(preview, max_width=520, max_height=420)
        if thumbnail is not None:
            st.image(thumbnail, caption="تصویر سند ارسالی", width="content")
        else:
            st.image(preview, caption="تصویر سند ارسالی", width="stretch")
    st.caption(
        "گزارش کارشناسی در تب «بررسی کارشناس» و جزئیات فنی در تب "
        "«جزئیات فنی و لاگ‌ها» ثبت شده است."
    )


def render_customer_tab(settings: OfflineSettings) -> None:
    st.markdown(
        '<div class="fg-section-title">ارسال فاکتور برای بررسی</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="fg-panel-lead">'
        "تصویر فاکتور را بارگذاری کنید تا وضعیت اولیهٔ آن را ببینید."
        "</div>",
        unsafe_allow_html=True,
    )
    form_col, side_col = st.columns([1.05, 0.95], gap="large")
    uploaded_bytes: bytes | None = None
    sample_path: Path | None = None
    with form_col:
        with st.container(border=True):
            st.markdown(
                '<div class="fg-panel-title">اطلاعات سند</div>',
                unsafe_allow_html=True,
            )
            source = st.radio(
                "منبع فاکتور",
                (SOURCE_UPLOAD, SOURCE_SAMPLE),
                horizontal=True,
                key="source_mode",
                on_change=_clear_on_input_change,
            )
            if source == SOURCE_UPLOAD:
                uploaded = st.file_uploader(
                    "فایل فاکتور (JPEG یا PNG)",
                    type=["jpg", "jpeg", "png"],
                    key="invoice_upload",
                    on_change=_clear_on_input_change,
                )
                if uploaded is not None:
                    uploaded_bytes = uploaded.getvalue()
            else:
                sample_files = list_sample_files(SAMPLES_DIR)
                if sample_files:
                    names = [path.name for path in sample_files]
                    selected_name = st.selectbox(
                        "نمونه دمو",
                        options=names,
                        key="sample_choice",
                        on_change=_clear_on_input_change,
                    )
                    if selected_name:
                        sample_path = SAMPLES_DIR / selected_name
                else:
                    st.warning(
                        "هیچ نمونه‌ای در پوشه samples پیدا نشد؛ "
                        "در حالت «بارگذاری فایل» فایل خود را انتخاب کنید."
                    )

            has_source = uploaded_bytes is not None or sample_path is not None
            analyze_clicked = st.button(
                "بررسی فاکتور",
                type="primary",
                key="analyze_button",
                disabled=not has_source,
                width="stretch",
            )
            if not has_source:
                st.caption("برای فعال شدن دکمه، ابتدا تصویر فاکتور را انتخاب کنید.")

    if analyze_clicked and has_source:
        try:
            request = build_request(
                uploaded_bytes=uploaded_bytes,
                sample_path=sample_path,
            )
            with st.spinner("در حال بررسی فاکتور..."):
                new_report = run_offline_analysis(request, settings=settings)
        except (UnreadableImageError, FileNotFoundError, ValueError) as exc:
            clear_stored_report()
            logger.exception("offline analysis failed: %s", exc)
            st.error(f"تحلیل انجام نشد: {exc}")
            st.caption(f"جزئیات فنی در فایل لاگ ثبت شد: {log_file_path(settings)}")
        except Exception as exc:
            clear_stored_report()
            logger.exception("unexpected offline analysis error: %s", exc)
            st.error(f"خطای غیرمنتظره در تحلیل: {exc}")
            st.caption(f"جزئیات فنی در فایل لاگ ثبت شد: {log_file_path(settings)}")
        else:
            st.session_state[STATE_REPORT] = new_report

    stored = st.session_state.get(STATE_REPORT)
    with side_col:
        if isinstance(stored, OfflineAnalysisReport):
            _render_customer_result_preview(
                stored,
                settings,
                uploaded_bytes=uploaded_bytes,
                sample_path=sample_path,
            )
        else:
            with st.container(border=True):
                st.markdown(
                    '<div class="fg-panel-title">مراحل بررسی</div>',
                    unsafe_allow_html=True,
                )
                st.markdown(
                    '<div class="fg-flow-steps" dir="rtl">'
                    '<div class="fg-flow-step"><span class="fg-step-num">۱</span>'
                    "<span>تصویر فاکتور را بارگذاری کنید یا یک نمونه انتخاب کنید.</span></div>"
                    '<div class="fg-flow-step"><span class="fg-step-num">۲</span>'
                    "<span>دکمهٔ «بررسی فاکتور» را بزنید.</span></div>"
                    '<div class="fg-flow-step"><span class="fg-step-num">۳</span>'
                    "<span>وضعیت درخواست و کد پیگیری همین‌جا نمایش داده می‌شود.</span></div>"
                    "</div>",
                    unsafe_allow_html=True,
                )


def render_review_tab(settings: OfflineSettings) -> None:
    stored = st.session_state.get(STATE_REPORT)
    if not isinstance(stored, OfflineAnalysisReport):
        st.markdown(
            render_empty_state_html(
                icon=_icon_svg("clipboard-list", size=20),
                title="هنوز نتیجه‌ای برای بررسی ثبت نشده است",
                text=(
                    "پس از ارسال سند در تب «ثبت و پیگیری سند»، خلاصهٔ تحلیل، "
                    "دلایل و نواحی مشکوک اینجا نمایش داده می‌شود."
                ),
            ),
            unsafe_allow_html=True,
        )
        return
    report = stored
    st.markdown(render_decision_card_html(report), unsafe_allow_html=True)
    st.markdown(render_internal_result_strip_html(report), unsafe_allow_html=True)

    summary_col, visual_col = st.columns([1.65, 0.75], gap="large")
    with summary_col:
        st.markdown(
            '<div class="fg-section-title">خلاصهٔ تحلیل</div>',
            unsafe_allow_html=True,
        )
        summary_text = humanize_identifiers_fa(report.plain_report_fa)
        st.markdown(
            f'<div class="fg-report" dir="rtl">{html.escape(summary_text)}</div>',
            unsafe_allow_html=True,
        )
    with visual_col:
        st.markdown(
            '<div class="fg-section-title">نمای سند</div>',
            unsafe_allow_html=True,
        )
        overlay_path = resolve_overlay_path(report, settings.artifacts_dir)
        if overlay_path is not None:
            preview_source = (
                resolve_source_document_path(report, settings.artifacts_dir)
                or overlay_path
            )
            try:
                preview = render_overlay_preview(
                    preview_source,
                    hotspots=report.layer2.hotspots,
                    line_candidates=report.line_consistency_candidates,
                )
            except OSError:
                preview = None
            if preview is not None:
                st.image(
                    preview,
                    caption=_OVERLAY_CAPTION,
                    width="content",
                )
            else:
                thumbnail = _image_thumbnail_bytes(
                    str(overlay_path), max_width=420, max_height=300
                )
                if thumbnail is not None:
                    st.image(
                        thumbnail,
                        caption=_OVERLAY_CAPTION,
                        width="content",
                    )
                else:
                    st.image(
                        str(overlay_path),
                        caption=_OVERLAY_CAPTION,
                        width="stretch",
                    )
        else:
            st.markdown(
                '<div class="fg-empty-inline" dir="rtl">'
                "تصویر overlay در دسترس نیست (تحلیل پیکسلی انجام نشد)."
                "</div>",
                unsafe_allow_html=True,
            )

    findings_count = format_number_fa(len(report.findings))
    st.markdown(
        f'<div class="fg-section-title">دلایل و یافته‌ها ({findings_count} مورد)</div>',
        unsafe_allow_html=True,
    )
    if report.findings:
        finding_columns = st.columns(2, gap="medium")
        for index, finding in enumerate(report.findings):
            with finding_columns[index % 2]:
                st.markdown(render_finding_card_html(finding), unsafe_allow_html=True)
    else:
        st.markdown(
            '<div class="fg-empty-inline" dir="rtl">'
            "یافتهٔ کلاسیکی ثبت نشد؛ این وضعیت به معنی تأیید سلامت سند نیست و بررسی "
            "محتوایی/انسانی الزامی است."
            "</div>",
            unsafe_allow_html=True,
        )


def render_log_expander(settings: OfflineSettings) -> None:
    path = log_file_path(settings)
    with st.expander("لاگ سیستم", expanded=False):
        st.caption(f"فایل لاگ: {path}")
        tail = read_log_tail(path)
        if tail:
            st.code(tail, language="text")
        else:
            st.caption("هنوز رویدادی در لاگ ثبت نشده است.")


def render_technical_tab(settings: OfflineSettings) -> None:
    stored = st.session_state.get(STATE_REPORT)
    if not isinstance(stored, OfflineAnalysisReport):
        st.markdown(
            render_empty_state_html(
                icon=_icon_svg("scan-line", size=20),
                title="هنوز تحلیلی انجام نشده است",
                text=(
                    "پس از بررسی سند، جدول خط لوله، متادیتا، شواهد تحلیل‌گرها، "
                    "آرشیو و لاگ سیستم در این تب نمایش داده می‌شود."
                ),
            ),
            unsafe_allow_html=True,
        )
        render_log_expander(settings)
        return
    report = stored
    artifacts_dir = settings.artifacts_dir
    st.markdown(render_result_bar_html(report), unsafe_allow_html=True)
    st.markdown(
        '<div class="fg-section-title">خط لوله تحلیل (کلاسیک و آفلاین)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_pipeline_overview_html(report), unsafe_allow_html=True)

    if report.errors:
        failed = "، ".join(_ERROR_LABELS_FA.get(code, code) for code in report.errors)
        st.warning(f"برخی بررسی‌ها با خطا مواجه شدند: {failed}")

    st.markdown(
        '<div class="fg-section-title">امتیاز تحلیل‌گرهای پیکسلی</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_detector_scores_html(report), unsafe_allow_html=True)

    hotspots_col, heatmap_col = st.columns([1.0, 1.15], gap="large")
    with hotspots_col:
        st.markdown(
            '<div class="fg-section-title">نواحی مشکوک (hotspots)</div>',
            unsafe_allow_html=True,
        )
        st.markdown(render_hotspots_table_html(report), unsafe_allow_html=True)
    with heatmap_col:
        st.markdown(
            '<div class="fg-section-title">نقشه حرارتی تلفیقی</div>',
            unsafe_allow_html=True,
        )
        heatmap_path = resolve_artifact_path(
            report, report.layer2.heatmap_path, artifacts_dir
        )
        if heatmap_path is not None:
            st.image(str(heatmap_path), caption="نقشه حرارتی ELA + SRM", width="stretch")
        else:
            st.markdown(
                '<div class="fg-empty-inline" dir="rtl">'
                "تصویر heatmap در دسترس نیست (تحلیل پیکسلی انجام نشد)."
                "</div>",
                unsafe_allow_html=True,
            )

    if report.line_consistency_candidates:
        st.markdown(
            '<div class="fg-subsection-title">'
            "کاندیدهای ناهمگونی خطوط (کمکی و کالیبره‌نشده)</div>",
            unsafe_allow_html=True,
        )
        st.markdown(render_line_candidates_html(report), unsafe_allow_html=True)

    with st.expander("فهرست شواهد تحلیل‌گرها", expanded=False):
        st.markdown(
            render_evidence_summary_html(report.evidence_package),
            unsafe_allow_html=True,
        )
        st.markdown(
            render_evidence_table_html(report.evidence_package),
            unsafe_allow_html=True,
        )

    st.markdown(
        '<div class="fg-section-title">متادیتا (EXIF / XMP)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_metadata_summary_html(report), unsafe_allow_html=True)
    st.markdown(
        '<div class="fg-subsection-title">ساختار فایل (JPEG / PNG)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_file_structure_html(report), unsafe_allow_html=True)
    xmp_history_html = render_xmp_history_table_html(report)
    if xmp_history_html:
        st.markdown(
            '<div class="fg-subsection-title">تاریخچهٔ ویرایش XMP</div>',
            unsafe_allow_html=True,
        )
        st.markdown(xmp_history_html, unsafe_allow_html=True)
    anomalies_html = render_timestamp_anomalies_html(report)
    if anomalies_html:
        st.markdown(
            '<div class="fg-subsection-title">ناهنجاری‌های زمانی</div>',
            unsafe_allow_html=True,
        )
        st.markdown(anomalies_html, unsafe_allow_html=True)
    exif_col, xmp_col = st.columns(2, gap="large")
    with exif_col:
        st.markdown('<div class="fg-subsection-title">EXIF</div>', unsafe_allow_html=True)
        st.markdown(render_exif_table_html(report), unsafe_allow_html=True)
    with xmp_col:
        st.markdown('<div class="fg-subsection-title">XMP</div>', unsafe_allow_html=True)
        st.markdown(render_xmp_table_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">سوابق تکراری و آرشیو</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_duplicates_table_html(report), unsafe_allow_html=True)
    st.markdown(
        '<div class="fg-subsection-title">آرشیو pHash</div>', unsafe_allow_html=True
    )
    entries, archive_error = load_archive_entries(settings.archive_path)
    if archive_error is not None:
        st.warning(archive_error)
    else:
        st.markdown(render_archive_table_html(entries), unsafe_allow_html=True)

    with st.expander("JSON خام گزارش", expanded=False):
        st.code(report.model_dump_json(indent=2), language="json")
    render_log_expander(settings)


def main() -> None:
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon=":material/policy:",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    settings = build_settings()
    log_path = configure_logging(settings.log_dir)
    logger.info(
        "offline dashboard start mode=classical_offline log_file=%s",
        log_path,
    )
    inject_global_styles()
    render_header()
    st.markdown(render_offline_banner_html(), unsafe_allow_html=True)
    upload_tab, review_tab, technical_tab = st.tabs(
        [TAB_UPLOAD, TAB_REVIEW, TAB_TECHNICAL]
    )
    with upload_tab:
        render_customer_tab(settings)
    with review_tab:
        render_review_tab(settings)
    with technical_tab:
        render_technical_tab(settings)


if __name__ == "__main__":
    main()
