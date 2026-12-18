"""Streamlit dashboard for the standalone classical (VLM-free) edition.

Uses only offline settings/pipeline/schemas, classical layers and the offline
policy; it never imports the VLM pipeline, VLM clients or ``.env`` settings.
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
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_schemas import (
    CONTENT_NOT_CHECKED_FA,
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
    Finding,
    Layer1Report,
    LayerStatus,
    MetadataState,
    Severity,
)

logger = logging.getLogger("fraudguard.app_no_vlm")

APP_TITLE = "سامانه غربالگری کلاسیک فاکتور بیمه"
DECISION_SUPPORT_LABEL = "ابزار کمک‌تصمیم"
APP_TAGLINE = "بررسی شواهد فایل و تصویر بدون خواندن محتوا؛ خروجی فقط غربالگری اولیه است."
OFFLINE_BADGE_LABEL = "نسخهٔ کلاسیک/آفلاین بدون VLM"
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
    2: "تحلیل پیکسلی کلاسیک",
}
_STATUS_LABELS: dict[LayerStatus, str] = {
    LayerStatus.OK: "موفق",
    LayerStatus.WARNING: "هشدار",
    LayerStatus.ERROR: "خطا",
    LayerStatus.SKIPPED: "ردشده",
}
_OFFLINE_PUBLIC_STATUS_LABELS: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: "نیازمند بررسی کارشناس",
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: "نیازمند بررسی محتوایی/انسانی",
    OfflinePublicStatus.RESUBMIT_REQUIRED: "نیاز به تصویر واضح‌تر",
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "موقتاً در دسترس نیست",
}
_OFFLINE_PUBLIC_STATUS_TONES: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: "review",
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: "warn",
    OfflinePublicStatus.RESUBMIT_REQUIRED: "warn",
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "muted",
}
_OFFLINE_PUBLIC_NEXT_STEPS: dict[OfflinePublicStatus, str] = {
    OfflinePublicStatus.CLASSICAL_REVIEW_SUGGESTED: (
        "نتیجه فقط غربالگری کلاسیک است؛ بررسی محتوایی و انسانی سند الزامی است."
    ),
    OfflinePublicStatus.CONTENT_REVIEW_REQUIRED: (
        "بررسی محتوایی و انسانی سند در این نسخه انجام نشده و باید جداگانه انجام شود."
    ),
    OfflinePublicStatus.RESUBMIT_REQUIRED: (
        "لطفاً تصویر واضح‌تری از کل سند بارگذاری کنید."
    ),
    OfflinePublicStatus.TEMPORARILY_UNAVAILABLE: "لطفاً کمی بعد دوباره تلاش کنید.",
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
    OfflineAnalysisStatus.CLASSICAL_COMPLETE: "بررسی‌های کلاسیک کامل",
    OfflineAnalysisStatus.CLASSICAL_PARTIAL: "بررسی‌های کلاسیک ناقص",
    OfflineAnalysisStatus.CLASSICAL_INSUFFICIENT: "بررسی‌های کلاسیک ناکافی",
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
    "layer2_pixel": "تحلیل پیکسلی کلاسیک",
    "line_consistency": "خودسازگاری خطوط سند",
}
_ERROR_LABELS_FA: dict[str, str] = {
    "layer0_failed": "بررسی کیفیت تصویر/تکرار با خطا متوقف شد",
    "layer1_failed": "بررسی متادیتا با خطا متوقف شد",
    "layer2_failed": "تحلیل پیکسلی کلاسیک با خطا متوقف شد",
    "line_consistency_failed": "تحلیل خودسازگاری خطوط سند با خطا متوقف شد",
}
OFFLINE_BANNER_TEXT = (
    "در این نسخه محتوای سند خوانده نمی‌شود (بدون OCR/استخراج)؛ خروجی صرفاً غربالگری "
    "شواهد فایل/تصویر است و به‌تنهایی سند را سالم اعلام نمی‌کند. جمع‌ها، تاریخ‌ها، "
    "اعتبار کد ملی، جابه‌جایی نقش‌ها و تغییر متن به‌صورت محتوایی تأیید نمی‌شوند و "
    "بررسی محتوایی/انسانی الزامی است."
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
        '<div class="fg-hero" dir="rtl">'
        '<div class="fg-hero-main">'
        f'<span class="fg-badge">{DECISION_SUPPORT_LABEL}</span>'
        f"<h1>{APP_TITLE}</h1>"
        f"<p>{APP_TAGLINE}</p>"
        "</div>"
        "</div>",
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


def _format_bbox(bbox: tuple[int, int, int, int] | None) -> str:
    if bbox is None:
        return "—"
    return "(" + "، ".join(format_number_fa(value) for value in bbox) + ")"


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
    return (
        f'<div class="fg-card fg-result-card fg-decision-{css}" dir="rtl">'
        '<div class="fg-result-main">'
        '<div class="fg-card-label">نتیجهٔ سیاست غربالگری کلاسیک</div>'
        f'<div class="fg-decision">{verdict}</div>'
        '<div class="fg-pill-row">'
        f'<span class="fg-pill">اولویت بررسی: <b>{priority}</b></span>'
        f'<span class="fg-pill">وضعیت بررسی‌های کلاسیک: <b>{analysis}</b></span>'
        '<span class="fg-offline-chip">محتوا بررسی نشده</span>'
        "</div>"
        "</div>"
        '<div class="fg-score-box">'
        '<div class="fg-score-label">پوشش بررسی‌های کلاسیک</div>'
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
        '<span class="fg-mini-chip fg-mini-chip-accent">نتیجه آخرین تحلیل آفلاین</span>'
        f'<span class="fg-mini-chip">شناسه اجرا: <b dir="ltr">{analysis_id}</b></span>'
        '<span class="fg-mini-chip">حالت: <b>کلاسیک/آفلاین بدون VLM</b></span>'
        f'<span class="fg-mini-chip">زمان ثبت: {created}</span>'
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
        + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row)
        + "</tr>"
        for row in rows
    )
    return (
        '<div class="fg-table-wrap" dir="rtl">'
        '<table class="fg-table"><thead><tr>'
        f"{head}</tr></thead><tbody>{body}</tbody></table>"
        "</div>"
    )


def layer_overview_rows(
    report: OfflineAnalysisReport,
) -> list[tuple[int, LayerStatus, int | None, str]]:
    statuses: list[tuple[int, LayerStatus]] = [
        (0, report.layer0.status),
        (1, report.layer1.status),
        (2, report.layer2.status),
    ]
    rows: list[tuple[int, LayerStatus, int | None, str]] = []
    for index, status in statuses:
        duration = report.durations_ms.get(f"layer{index}")
        if index == 0:
            note = f"مقیاس تاری: {format_score(report.layer0.blur_score)}"
            if report.layer0.duplicate_candidates:
                duplicate_count = format_number_fa(
                    len(report.layer0.duplicate_candidates)
                )
                note += f" · تکرار آرشیو: {duplicate_count}"
        elif index == 1:
            note = metadata_state_label(report.layer1)
        else:
            note = (
                f"نواحی مشکوک: {format_number_fa(len(report.layer2.hotspots))} · "
                f"امتیاز پیکسلی: {format_score(report.layer2.pixel_risk)}"
            )
        rows.append((index, status, duration, note))
    return rows


def _line_consistency_status(report: OfflineAnalysisReport) -> LayerStatus:
    status = report.evidence_package.check_statuses.get("line_consistency")
    if status is CheckStatus.ERROR:
        return LayerStatus.ERROR
    if status is CheckStatus.FOUND:
        return LayerStatus.WARNING
    if status in (CheckStatus.PASSED, CheckStatus.NOT_APPLICABLE):
        return LayerStatus.OK
    return LayerStatus.SKIPPED


def _pipeline_meta(
    *,
    duration_ms: int | None,
    extra_html: str = "",
) -> str:
    parts: list[str] = []
    if duration_ms is not None:
        parts.append(f"زمان: {format_number_fa(duration_ms)} میلی‌ثانیه")
    if extra_html:
        parts.append(extra_html)
    meta = " · ".join(parts) if parts else "—"
    return f'<div class="fg-pipeline-meta">{meta}</div>'


def render_pipeline_overview_html(report: OfflineAnalysisReport) -> str:
    line_status = _line_consistency_status(report)
    steps: list[dict[str, object]] = [
        {
            "num": "۱",
            "title": "کیفیت تصویر",
            "desc": "کنترل تاری و جست‌وجوی سند تکراری در آرشیو pHash",
            "status": report.layer0.status,
            "meta": _pipeline_meta(duration_ms=report.durations_ms.get("layer0")),
        },
        {
            "num": "۲",
            "title": "متادیتا",
            "desc": "بررسی EXIF/XMP، تاریخچهٔ ویرایش، نشانه‌های ویرایشگر و ناهنجاری زمانی",
            "status": report.layer1.status,
            "meta": _pipeline_meta(duration_ms=report.durations_ms.get("layer1")),
        },
        {
            "num": "۳",
            "title": "تحلیل پیکسلی کلاسیک",
            "desc": "ELA، SRM، پاک‌کن سند، آمار/رنگ، Copy-Move و Resampling (کمکی)",
            "status": report.layer2.status,
            "meta": _pipeline_meta(duration_ms=report.durations_ms.get("layer2")),
        },
        {
            "num": "۴",
            "title": "خودسازگاری خطوط سند",
            "desc": "کاندید ناهمگونی ظاهری/نویز خطوط بدنه نسبت به سایر خطوط همان سند",
            "status": line_status,
            "meta": _pipeline_meta(
                duration_ms=report.durations_ms.get("line_consistency"),
                extra_html=(
                    '<span class="fg-chip">کاندید: '
                    f"{format_number_fa(len(report.line_consistency_candidates))}</span>"
                ),
            ),
        },
        {
            "num": "۵",
            "title": "بررسی محتوا (انجام نشده)",
            "desc": (
                "خواندن محتوا/OCR در این نسخه فعال نیست؛ بررسی محتوایی و انسانی سند "
                "الزامی است."
            ),
            "status": LayerStatus.SKIPPED,
            "meta": _pipeline_meta(
                duration_ms=None,
                extra_html='<span class="fg-offline-chip">محتوا بررسی نشده</span>',
            ),
        },
    ]
    cards: list[str] = []
    for step in steps:
        status = step["status"]
        if step["title"] == "بررسی محتوا (انجام نشده)":
            status_label = "انجام نشده"
        else:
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


def render_layers_table_html(report: OfflineAnalysisReport) -> str:
    body_parts: list[str] = []
    for index, status, duration, note in layer_overview_rows(report):
        duration_text = (
            f"{format_number_fa(duration)} میلی‌ثانیه" if duration is not None else "—"
        )
        status_label = html.escape(layer_status_label(status))
        status_class = html.escape(status.value)
        layer_label = html.escape(_LAYER_LABELS[index])
        note_html = html.escape(note) if note else "—"
        body_parts.append(
            "<tr>"
            f"<td>لایه {to_persian_digits(str(index))} — {layer_label}</td>"
            f'<td><span class="fg-status fg-status-{status_class}">{status_label}</span></td>'
            f"<td>{html.escape(duration_text)}</td>"
            f"<td>{note_html}</td>"
            "</tr>"
        )
    return (
        '<div class="fg-table-wrap" dir="rtl">'
        '<table class="fg-table"><thead><tr>'
        "<th>لایه</th><th>وضعیت</th><th>زمان</th><th>توضیح</th>"
        "</tr></thead><tbody>"
        + "".join(body_parts)
        + "</tbody></table></div>"
    )


def render_hotspots_table_html(report: OfflineAnalysisReport) -> str:
    rows: list[tuple[str, str, str]] = []
    for hotspot in report.layer2.hotspots:
        rows.append(
            (
                _format_bbox(hotspot.bbox),
                format_number_fa(round(hotspot.score, 2)),
                hotspot.method,
            )
        )
    return render_table_html(
        headers=("محدوده (x، y، w، h)", "امتیاز", "روش"),
        rows=rows,
        empty_text="ناحیه مشکوکی در تحلیل پیکسلی ثبت نشد.",
    )


def render_detectors_table_html(report: OfflineAnalysisReport) -> str:
    scores = report.layer2.detector_scores
    evidence_by_source = {
        item.source: item for item in report.layer2.detector_evidence
    }
    rows: list[tuple[str, str, str, str, str]] = []
    for method, score in scores.items():
        label, auxiliary = _DETECTOR_LABELS.get(
            method, (humanize_identifiers_fa(method), False)
        )
        evidence = evidence_by_source.get(f"pixel_{method}")
        status_label = (
            _CHECK_STATUS_LABELS.get(evidence.status, evidence.status.value)
            if evidence is not None
            else "—"
        )
        not_applicable = evidence is not None and (
            evidence.status is CheckStatus.NOT_APPLICABLE or not evidence.applicable
        )
        score_value = (
            "—"
            if auxiliary or not_applicable
            else format_number_fa(round(float(score), 1))
        )
        summary = (
            humanize_identifiers_fa(evidence.summary_fa)
            if evidence is not None
            else "—"
        )
        rows.append(
            (
                label,
                "کمکی" if auxiliary else "اصلی",
                score_value,
                status_label,
                summary,
            )
        )
    return render_table_html(
        headers=("روش", "نوع", "امتیاز", "وضعیت", "توضیح"),
        rows=rows,
        empty_text="امتیاز تحلیل‌گری برای این اجرا ثبت نشد.",
    )


def render_metadata_summary_html(report: OfflineAnalysisReport) -> str:
    layer1 = report.layer1
    state = html.escape(metadata_state_label(layer1))
    state_class = (
        "fg-chip fg-chip-warn" if layer1.status is not LayerStatus.OK else "fg-chip fg-chip-ok"
    )
    chips = [f'<span class="{state_class}">وضعیت متادیتا: {state}</span>']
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
    chips.append(
        '<span class="fg-chip">'
        f"EXIF: {format_number_fa(len(layer1.exif))} · "
        f"XMP: {format_number_fa(len(layer1.xmp))} · "
        f"تاریخچهٔ XMP: {format_number_fa(len(layer1.xmp_history))}</span>"
    )
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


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
    rows = [
        (
            event.get("action", "—"),
            event.get("software_agent", "—"),
            event.get("when", "—"),
            event.get("instance_id", "—"),
        )
        for event in report.layer1.xmp_history
        if isinstance(event, dict)
    ]
    return render_table_html(
        headers=("اقدام", "نرم‌افزار", "زمان", "شناسهٔ نمونه"),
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
        '<div class="fg-public-kicker">وضعیت درخواست شما (غربالگری کلاسیک)</div>'
        f'<div class="fg-public-status">{label}</div>'
        f'<div class="fg-public-message">{message_html}</div>'
        '<div class="fg-public-meta">'
        f'<span>کد پیگیری: <b class="fg-public-code">{analysis_html}</b></span>'
        f'<span class="fg-public-note">{next_step}</span>'
        "</div>"
        "</div>"
    )


def render_content_not_checked_html() -> str:
    return (
        '<div class="fg-content-warning" dir="rtl">'
        f"<b>محتوا بررسی نشده است:</b> {html.escape(CONTENT_NOT_CHECKED_FA)}"
        "</div>"
    )


def render_limitations_html(report: OfflineAnalysisReport) -> str:
    items = "".join(
        f"<li>{html.escape(item)}</li>" for item in report.limitations_fa
    )
    return (
        '<div class="fg-info-box" dir="rtl">'
        '<div class="fg-subsection-title">محدودیت‌های این نسخه</div>'
        f'<ul class="fg-limitation-list">{items}</ul>'
        "</div>"
    )


def render_internal_result_strip_html(report: OfflineAnalysisReport) -> str:
    result = report.internal_result
    coverage = format_number_fa(round(result.classical_coverage * 100)) + "٪"
    items = [
        ("حکم غربالگری کلاسیک", _OFFLINE_VERDICT_LABELS[result.verdict]),
        ("اولویت بررسی", _OFFLINE_PRIORITY_LABELS[result.priority]),
        ("وضعیت بررسی‌های کلاسیک", _OFFLINE_ANALYSIS_STATUS_LABELS[result.analysis_status]),
        ("پوشش بررسی‌های کلاسیک", coverage),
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
        '<span class="fg-chip">'
        f"گروه‌های شاهد قوی: {format_number_fa(len(result.strong_evidence_groups))}</span>",
        '<span class="fg-chip">'
        f"کاندیدهای کمکی/غیرقوی: {format_number_fa(len(result.weak_evidence_ids))}</span>",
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
        '<span class="fg-chip">پوشش بررسی‌های کلاسیک: '
        f"{format_number_fa(round(package.classical_coverage * 100))}٪</span>",
        '<span class="fg-offline-chip">محتوا بررسی نشده</span>',
    ]
    for name, status in package.check_statuses.items():
        label = _CHECK_LABELS_FA.get(name, humanize_identifiers_fa(name))
        status_label = _CHECK_STATUS_LABELS.get(status, status.value)
        css = "fg-chip fg-chip-warn" if status in (
            CheckStatus.ERROR,
            CheckStatus.NOT_APPLICABLE,
        ) else "fg-chip"
        chips.append(
            f'<span class="{css}">{html.escape(label)}: {html.escape(status_label)}</span>'
        )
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
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


def render_evidence_table_html(package: OfflineEvidencePackage) -> str:
    if not package.classical_evidence:
        return (
            '<div class="fg-empty-inline" dir="rtl">'
            "شاهد ساخت‌یافته‌ای در بستهٔ شواهد کلاسیک ثبت نشده است."
            "</div>"
        )
    rows: list[tuple[str, ...]] = []
    for item in package.classical_evidence:
        limitation = item.limitations_fa or "—"
        rows.append(
            (
                _source_label(item.source),
                item.code,
                _CHECK_STATUS_LABELS.get(item.status, item.status.value),
                severity_label(item.severity),
                _format_bbox(item.bbox),
                item.lineage_id,
                humanize_identifiers_fa(item.summary_fa),
                limitation,
            )
        )
    return render_table_html(
        headers=(
            "منبع",
            "کد",
            "وضعیت",
            "شدت",
            "محدوده",
            "تبار",
            "توضیح",
            "محدودیت",
        ),
        rows=rows,
        empty_text="شاهد ساخت‌یافته‌ای در بستهٔ شواهد کلاسیک ثبت نشده است.",
    )


def render_line_candidates_table_html(report: OfflineAnalysisReport) -> str:
    rows: list[tuple[str, ...]] = []
    for candidate in report.line_consistency_candidates:
        metrics = candidate.raw_metrics
        flagged = metrics.get("flagged_metrics") or []
        flagged_text = "، ".join(str(item) for item in flagged) if flagged else "—"
        line_index = metrics.get("line_index")
        rows.append(
            (
                format_number_fa(line_index) if line_index is not None else "—",
                _format_bbox(candidate.bbox),
                flagged_text,
                format_number_fa(int(metrics.get("reference_line_count", 0) or 0)),
                candidate.limitations_fa or "—",
            )
        )
    return render_table_html(
        headers=("خط", "محدوده", "شاخص‌های ناهمسان", "خطوط مرجع", "محدودیت"),
        rows=rows,
        empty_text="کاندید ناهمگونی خطی در این سند ثبت نشد.",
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


def _humanize_summary_text(report: OfflineAnalysisReport, text: str) -> str:
    rendered = humanize_identifiers_fa(text)
    for finding in sorted(report.findings, key=lambda item: len(item.code), reverse=True):
        rendered = rendered.replace(finding.code, finding.title_fa)
    return rendered


def _render_customer_result_preview(
    report: OfflineAnalysisReport,
    settings: OfflineSettings,
    *,
    uploaded_bytes: bytes | None,
    sample_path: Path | None,
) -> None:
    st.markdown(render_public_result_card_html(report), unsafe_allow_html=True)
    st.markdown(render_content_not_checked_html(), unsafe_allow_html=True)
    findings_count = format_number_fa(len(report.findings))
    st.markdown(
        f'<div class="fg-section-title">دلایل کلاسیک ({findings_count} مورد)</div>',
        unsafe_allow_html=True,
    )
    if report.findings:
        for finding in report.findings:
            st.markdown(render_finding_card_html(finding), unsafe_allow_html=True)
    else:
        st.markdown(
            '<div class="fg-empty-inline" dir="rtl">'
            "یافتهٔ کلاسیکی ثبت نشد؛ این وضعیت به معنی تأیید سلامت سند نیست و بررسی "
            "محتوایی/انسانی الزامی است."
            "</div>",
            unsafe_allow_html=True,
        )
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
        "جزئیات شواهد کلاسیک در تب «بررسی کارشناس» و وضعیت فنی در تب "
        "«جزئیات فنی و لاگ‌ها» ثبت شده است."
    )


def render_customer_tab(settings: OfflineSettings) -> None:
    st.markdown(
        '<div class="fg-section-title">ارسال فاکتور برای غربالگری کلاسیک</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="fg-panel-lead">'
        "تصویر فاکتور را بارگذاری کنید تا شواهد فایل و تصویر به‌صورت کلاسیک غربالگری "
        "شوند. محتوای سند در این نسخه خوانده نمی‌شود."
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
                "غربالگری کلاسیک فاکتور",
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
            with st.spinner("در حال غربالگری کلاسیک فاکتور..."):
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
            st.markdown(
                '<div class="fg-panel-title">مراحل بررسی</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                '<div class="fg-flow-steps" dir="rtl">'
                '<div class="fg-flow-step"><span class="fg-step-num">۱</span>'
                "<span>تصویر فاکتور را بارگذاری کنید یا یک نمونه انتخاب کنید.</span></div>"
                '<div class="fg-flow-step"><span class="fg-step-num">۲</span>'
                "<span>دکمهٔ «غربالگری کلاسیک فاکتور» را بزنید.</span></div>"
                '<div class="fg-flow-step"><span class="fg-step-num">۳</span>'
                "<span>وضعیت درخواست، محدودیت‌ها و شواهد کلاسیک همین‌جا نمایش "
                "داده می‌شود.</span></div>"
                "</div>",
                unsafe_allow_html=True,
            )


def render_review_tab(settings: OfflineSettings) -> None:
    stored = st.session_state.get(STATE_REPORT)
    if not isinstance(stored, OfflineAnalysisReport):
        st.markdown(
            render_empty_state_html(
                icon="📋",
                title="هنوز نتیجه‌ای برای بررسی ثبت نشده است",
                text=(
                    "پس از ارسال سند در تب «ثبت و پیگیری سند»، خلاصهٔ غربالگری کلاسیک، "
                    "دلایل، متادیتا و نواحی مشکوک اینجا نمایش داده می‌شود."
                ),
            ),
            unsafe_allow_html=True,
        )
        return
    report = stored
    st.markdown(render_decision_card_html(report), unsafe_allow_html=True)
    st.markdown(render_internal_result_strip_html(report), unsafe_allow_html=True)
    st.markdown(render_content_not_checked_html(), unsafe_allow_html=True)

    summary_col, visual_col = st.columns([1.65, 0.75], gap="large")
    with summary_col:
        st.markdown(
            '<div class="fg-section-title">خلاصهٔ شواهد کلاسیک</div>',
            unsafe_allow_html=True,
        )
        summary_text = _humanize_summary_text(report, report.plain_report_fa)
        st.markdown(
            f'<div class="fg-report" dir="rtl">{html.escape(summary_text)}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(render_limitations_html(report), unsafe_allow_html=True)
    with visual_col:
        st.markdown(
            '<div class="fg-section-title">نمای سند</div>',
            unsafe_allow_html=True,
        )
        overlay_path = resolve_overlay_path(report, settings.artifacts_dir)
        if overlay_path is not None:
            thumbnail = _image_thumbnail_bytes(
                str(overlay_path), max_width=420, max_height=300
            )
            if thumbnail is not None:
                st.image(
                    thumbnail,
                    caption="کادر قرمز: نواحی مشکوک به دست‌کاری پیکسلی",
                    width="content",
                )
            else:
                st.image(
                    str(overlay_path),
                    caption="کادر قرمز: نواحی مشکوک به دست‌کاری پیکسلی",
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
        f'<div class="fg-section-title">دلایل و یافته‌های کلاسیک ({findings_count} مورد)</div>',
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

    st.markdown(
        '<div class="fg-section-title">متادیتا (EXIF / XMP / تاریخچه)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_metadata_summary_html(report), unsafe_allow_html=True)
    anomalies_html = render_timestamp_anomalies_html(report)
    if anomalies_html:
        st.markdown(
            '<div class="fg-subsection-title">ناهنجاری‌های زمانی</div>',
            unsafe_allow_html=True,
        )
        st.markdown(anomalies_html, unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">نواحی مشکوک و کاندیدهای خطی</div>',
        unsafe_allow_html=True,
    )
    hotspots_col, lines_col = st.columns(2, gap="large")
    with hotspots_col:
        st.markdown(
            '<div class="fg-subsection-title">نواحی مشکوک (hotspots)</div>',
            unsafe_allow_html=True,
        )
        st.markdown(render_hotspots_table_html(report), unsafe_allow_html=True)
    with lines_col:
        st.markdown(
            '<div class="fg-subsection-title">کاندیدهای L2_LINE_CONSISTENCY</div>',
            unsafe_allow_html=True,
        )
        st.markdown(render_line_candidates_table_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">جدول شواهد و محدودیت‌ها</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        render_evidence_summary_html(report.evidence_package), unsafe_allow_html=True
    )
    st.markdown(
        render_evidence_table_html(report.evidence_package), unsafe_allow_html=True
    )

    st.markdown(
        '<div class="fg-section-title">سوابق تکراری آرشیو</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_duplicates_table_html(report), unsafe_allow_html=True)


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
                icon="🔬",
                title="هنوز تحلیلی انجام نشده است",
                text=(
                    "پس از غربالگری سند، وضعیت لایه‌های کلاسیک، متادیتا، "
                    "تحلیل‌گرهای پیکسلی، کاندیدهای خطی، شواهد، آرشیو و لاگ سیستم در این "
                    "تب نمایش داده می‌شود."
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
        '<div class="fg-section-title">خط لوله غربالگری کلاسیک</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_pipeline_overview_html(report), unsafe_allow_html=True)

    if report.errors:
        failed = "، ".join(
            _ERROR_LABELS_FA.get(code, code) for code in report.errors
        )
        st.warning(f"برخی بررسی‌های کلاسیک با خطا مواجه شدند: {failed}")

    st.markdown(
        '<div class="fg-section-title">وضعیت لایه‌های کلاسیک</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_layers_table_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">امتیاز و وضعیت تحلیل‌گرهای پیکسلی</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_detectors_table_html(report), unsafe_allow_html=True)

    hotspots_col, heatmap_col = st.columns([1.0, 1.15], gap="large")
    with hotspots_col:
        st.markdown(
            '<div class="fg-section-title">نواحی مشکوک (hotspots)</div>',
            unsafe_allow_html=True,
        )
        st.markdown(render_hotspots_table_html(report), unsafe_allow_html=True)
    with heatmap_col:
        st.markdown(
            '<div class="fg-section-title">نقشه حرارتی و overlay</div>',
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
        overlay_path = resolve_overlay_path(report, artifacts_dir)
        if overlay_path is not None:
            st.image(
                str(overlay_path),
                caption="overlay: کادر قرمز نواحی مشکوک پیکسلی",
                width="stretch",
            )

    st.markdown(
        '<div class="fg-section-title">کاندیدهای ناهمگونی خطوط سند (L2_LINE_CONSISTENCY)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_line_candidates_table_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">متادیتا (EXIF / XMP / تاریخچه)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_metadata_summary_html(report), unsafe_allow_html=True)
    anomalies_html = render_timestamp_anomalies_html(report)
    if anomalies_html:
        st.markdown(
            '<div class="fg-subsection-title">ناهنجاری‌های زمانی</div>',
            unsafe_allow_html=True,
        )
        st.markdown(anomalies_html, unsafe_allow_html=True)
    st.markdown(
        '<div class="fg-subsection-title">تاریخچهٔ XMP</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_xmp_history_table_html(report), unsafe_allow_html=True)
    exif_col, xmp_col = st.columns(2, gap="large")
    with exif_col:
        st.markdown('<div class="fg-subsection-title">EXIF</div>', unsafe_allow_html=True)
        st.markdown(render_exif_table_html(report), unsafe_allow_html=True)
    with xmp_col:
        st.markdown('<div class="fg-subsection-title">XMP</div>', unsafe_allow_html=True)
        st.markdown(render_xmp_table_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">بستهٔ شواهد کلاسیک (EvidencePackage)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        render_evidence_summary_html(report.evidence_package), unsafe_allow_html=True
    )
    st.markdown(
        render_evidence_table_html(report.evidence_package), unsafe_allow_html=True
    )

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
        page_icon="🧾",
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
