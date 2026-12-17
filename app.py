"""Streamlit dashboard entry point for the insurance invoice fraud MVP."""

from __future__ import annotations

import html
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

import streamlit as st

from fraudguard.config import Settings
from fraudguard.imaging import UnreadableImageError
from fraudguard.persian import (
    format_money_fa,
    normalize_digits,
    parse_date,
    parse_money,
    to_persian_digits,
)
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisRequest,
    Decision,
    Finding,
    RiskLevel,
    Severity,
)

APP_TITLE = "سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه"
DECISION_SUPPORT_LABEL = "ابزار کمک‌تصمیم"
APP_TAGLINE = (
    "ترکیب شواهد قطعی، جرم‌شناسی تصویر و تحلیل معنایی؛ خروجی فقط پیشنهاد است "
    "و تصمیم نهایی با بازبین انسانی است."
)
VAZIRMATN_CDN = (
    "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
)
SOURCE_UPLOAD = "بارگذاری فایل"
SOURCE_SAMPLE = "انتخاب نمونه"
SAMPLES_DIR = Path("samples")
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}

_DECISION_LABELS: dict[Decision, str] = {
    Decision.APPROVE: "تأیید",
    Decision.MANUAL_REVIEW: "بررسی دستی",
    Decision.REJECT: "رد",
    Decision.REFER_INSPECTION: "ارجاع به بازرسی",
}
_DECISION_CLASSES: dict[Decision, str] = {
    Decision.APPROVE: "approve",
    Decision.MANUAL_REVIEW: "review",
    Decision.REJECT: "reject",
    Decision.REFER_INSPECTION: "inspect",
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
_LAYER_LABELS: dict[int, str] = {
    0: "کیفیت تصویر",
    1: "متادیتا",
    2: "تحلیل پیکسلی",
    3: "استخراج VLM",
    4: "ممیزی ریاضی/تاریخ",
}

GLOBAL_CSS = f"""<style>
@import url("{VAZIRMATN_CDN}");

html, body, .stApp {{
    direction: rtl;
    text-align: right;
    font-family: "Vazirmatn", Tahoma, sans-serif;
}}

.stApp,
.stApp *:not([data-testid="stIconMaterial"]):not(.material-symbols-rounded) {{
    font-family: "Vazirmatn", Tahoma, sans-serif;
}}

[data-testid="stAppViewContainer"], [data-testid="stSidebar"] {{
    direction: rtl;
    text-align: right;
}}

.stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stWidgetLabel"],
.stApp label, .stApp p, .stApp h1, .stApp h2, .stApp h3, .stApp li {{
    text-align: right;
}}

code, pre {{
    direction: ltr;
    text-align: left;
    font-family: Consolas, "Courier New", monospace !important;
}}

.fg-hero {{
    border: 1px solid #334155;
    border-radius: 16px;
    padding: 1.25rem 1.5rem;
    margin-bottom: 1rem;
    background: linear-gradient(135deg, #111c33 0%, #0f172a 60%, #172554 100%);
}}

.fg-badge {{
    display: inline-block;
    padding: 0.15rem 0.65rem;
    border-radius: 999px;
    border: 1px solid #38bdf8;
    color: #7dd3fc;
    font-size: 0.8rem;
    font-weight: 600;
    margin-bottom: 0.5rem;
}}

.fg-hero h1 {{
    font-size: 1.55rem;
    line-height: 1.6;
    margin: 0 0 0.35rem 0;
    color: #f8fafc;
}}

.fg-hero p {{
    margin: 0;
    color: #cbd5e1;
    font-size: 0.95rem;
}}

.fg-card {{
    border: 1px solid #334155;
    border-right: 6px solid #38bdf8;
    border-radius: 16px;
    padding: 1.1rem 1.4rem;
    margin: 0.75rem 0 1rem 0;
    background: #111c33;
}}

.fg-card-label {{
    color: #94a3b8;
    font-size: 0.85rem;
}}

.fg-decision {{
    font-size: 1.75rem;
    font-weight: 800;
    line-height: 1.5;
    margin: 0.15rem 0 0.45rem 0;
}}

.fg-decision-approve {{ border-right-color: #22c55e; }}
.fg-decision-approve .fg-decision {{ color: #86efac; }}
.fg-decision-review {{ border-right-color: #f59e0b; }}
.fg-decision-review .fg-decision {{ color: #fcd34d; }}
.fg-decision-reject {{ border-right-color: #ef4444; }}
.fg-decision-reject .fg-decision {{ color: #fda4af; }}
.fg-decision-inspect {{ border-right-color: #a855f7; }}
.fg-decision-inspect .fg-decision {{ color: #d8b4fe; }}

.fg-card-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 1.5rem;
    color: #e2e8f0;
    font-size: 0.95rem;
}}

.fg-card-note {{
    color: #94a3b8;
    font-size: 0.78rem;
    margin-top: 0.6rem;
}}

.fg-report {{
    background: #0b1324;
    border: 1px solid #334155;
    border-radius: 12px;
    padding: 1rem 1.25rem;
    white-space: pre-wrap;
    line-height: 2;
    font-size: 0.93rem;
    color: #e2e8f0;
}}

.fg-finding {{
    border: 1px solid #334155;
    border-right: 5px solid #38bdf8;
    border-radius: 12px;
    padding: 0.75rem 1rem;
    margin-bottom: 0.6rem;
    background: #111c33;
}}

.fg-sev-info {{ border-right-color: #38bdf8; }}
.fg-sev-low {{ border-right-color: #22c55e; }}
.fg-sev-medium {{ border-right-color: #f59e0b; }}
.fg-sev-high {{ border-right-color: #fb7185; }}
.fg-sev-critical {{ border-right-color: #ef4444; background: #2a1215; }}

.fg-finding-meta {{
    display: flex;
    justify-content: space-between;
    gap: 0.75rem;
    color: #94a3b8;
    font-size: 0.78rem;
    margin-bottom: 0.25rem;
}}

.fg-finding-title {{
    font-weight: 700;
    color: #f8fafc;
    margin-bottom: 0.2rem;
}}

.fg-finding-detail {{
    color: #cbd5e1;
    font-size: 0.88rem;
    line-height: 1.9;
}}
</style>"""


def inject_global_styles() -> None:
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


def render_header() -> None:
    st.markdown(
        '<div class="fg-hero" dir="rtl">'
        f'<span class="fg-badge">{DECISION_SUPPORT_LABEL}</span>'
        f"<h1>{APP_TITLE}</h1>"
        f"<p>{APP_TAGLINE}</p>"
        "</div>",
        unsafe_allow_html=True,
    )


def parse_declared_total(text: str) -> Decimal | None:
    """Parse the optional claimed total entered by the user; never guesses."""
    if not text or not text.strip():
        return None
    value = parse_money(text)
    if value is None:
        raise ValueError(
            "مبلغ اعلام‌شده نامعتبر است؛ نمونه درست: ۲۵۰٬۰۰۰ یا 250000 ریال."
        )
    return value


def parse_declared_date(text: str) -> str | None:
    """Validate an optional Jalali/Gregorian date and normalize its digits."""
    if not text or not text.strip():
        return None
    cleaned = normalize_digits(text.strip())
    if parse_date(cleaned) is None:
        raise ValueError(
            "تاریخ اعلام‌شده نامعتبر است؛ نمونه درست: ۱۴۰۵/۰۹/۲۶ یا 2026-12-17."
        )
    return cleaned


def normalize_claim_id(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = text.strip()
    return cleaned or None


def build_request(
    *,
    uploaded_bytes: bytes | None = None,
    sample_path: Path | None = None,
    declared_total: Decimal | None = None,
    declared_date: str | None = None,
    claim_id: str | None = None,
) -> AnalysisRequest:
    if (uploaded_bytes is None) == (sample_path is None):
        raise ValueError("provide exactly one of uploaded_bytes or sample_path")
    common = {
        "declared_total": declared_total,
        "declared_date": declared_date,
        "claim_id": claim_id,
    }
    if uploaded_bytes is not None:
        return AnalysisRequest(file_bytes=uploaded_bytes, **common)
    return AnalysisRequest(file_path=sample_path, **common)


def build_settings() -> Settings:
    """Build dashboard settings from process env only (mock VLM by default)."""
    return Settings(_env_file=None)


def list_sample_files(samples_dir: Path) -> list[Path]:
    if not samples_dir.is_dir():
        return []
    files = [
        path
        for path in samples_dir.iterdir()
        if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES
    ]
    return sorted(files, key=lambda path: path.name.lower())


def decision_label(decision: Decision) -> str:
    return _DECISION_LABELS[decision]


def risk_label(risk_level: RiskLevel) -> str:
    return _RISK_LABELS[risk_level]


def severity_label(severity: Severity) -> str:
    return _SEVERITY_LABELS[severity]


def format_score(score: float) -> str:
    return format_money_fa(Decimal(str(score)), unit="")


def top_findings(findings: Sequence[Finding], limit: int = 3) -> list[Finding]:
    return list(findings[: max(0, limit)])


def resolve_overlay_path(report: AnalysisReport, artifacts_dir: Path) -> Path | None:
    if not report.layer2.overlay_path:
        return None
    recorded = Path(report.layer2.overlay_path)
    candidates = (artifacts_dir / report.run_id / recorded.name, recorded)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def render_decision_card_html(report: AnalysisReport) -> str:
    css = _DECISION_CLASSES[report.decision]
    decision = html.escape(decision_label(report.decision))
    risk = html.escape(risk_label(report.risk_level))
    score = html.escape(format_score(report.risk_score))
    return (
        f'<div class="fg-card fg-decision-{css}" dir="rtl">'
        '<div class="fg-card-label">تصمیم پیشنهادی</div>'
        f'<div class="fg-decision">{decision}</div>'
        '<div class="fg-card-row">'
        f"<span>سطح ریسک: <b>{risk}</b></span>"
        f"<span>امتیاز ریسک: <b>{score}</b> از ۱۰۰</span>"
        "</div>"
        '<div class="fg-card-note">'
        "این خروجی پیشنهاد ابزار کمک‌تصمیم است و تصمیم نهایی با بازبین انسانی است."
        "</div>"
        "</div>"
    )


def render_finding_card_html(finding: Finding) -> str:
    severity = html.escape(severity_label(finding.severity))
    layer = html.escape(_LAYER_LABELS[finding.layer])
    title = html.escape(finding.title_fa)
    detail = html.escape(finding.detail_fa)
    return (
        f'<div class="fg-finding fg-sev-{finding.severity.value}" dir="rtl">'
        '<div class="fg-finding-meta">'
        f"<span>شدت: {severity}</span>"
        f"<span>لایه {to_persian_digits(str(finding.layer))} — {layer}</span>"
        "</div>"
        f'<div class="fg-finding-title">{title}</div>'
        f'<div class="fg-finding-detail">{detail}</div>'
        "</div>"
    )


def render_report(report: AnalysisReport, *, artifacts_dir: Path) -> None:
    st.markdown(render_decision_card_html(report), unsafe_allow_html=True)

    summary_col, findings_col = st.columns([1.35, 1.0], gap="large")
    with summary_col:
        st.subheader("خلاصه فارسی")
        st.markdown(
            f'<div class="fg-report" dir="rtl">{html.escape(report.plain_report_fa)}</div>',
            unsafe_allow_html=True,
        )
    with findings_col:
        st.subheader("یافته‌های اصلی")
        findings = top_findings(report.findings, limit=3)
        if findings:
            for finding in findings:
                st.markdown(render_finding_card_html(finding), unsafe_allow_html=True)
        else:
            st.success("یافته‌ای ثبت نشد.")
        st.subheader("نواحی مشکوک (overlay)")
        overlay_path = resolve_overlay_path(report, artifacts_dir)
        if overlay_path is not None:
            st.image(
                str(overlay_path),
                caption="کادر قرمز: نواحی مشکوک به دست‌کاری پیکسلی",
                width="stretch",
            )
        else:
            st.info("تصویر overlay در دسترس نیست (تحلیل پیکسلی انجام نشد).")


def main() -> None:
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon="🧾",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_styles()
    render_header()

    st.subheader("بررسی فاکتور")
    st.caption(
        "فایل JPEG یا PNG بارگذاری کنید یا یک نمونه دمو انتخاب کنید. "
        "تحلیل در این نسخه با VLM شبیه‌سازی‌شده (بدون شبکه) اجرا می‌شود."
    )
    source = st.radio(
        "منبع فاکتور",
        (SOURCE_UPLOAD, SOURCE_SAMPLE),
        horizontal=True,
        key="source_mode",
    )

    uploaded_bytes: bytes | None = None
    sample_path: Path | None = None
    if source == SOURCE_UPLOAD:
        uploaded = st.file_uploader(
            "فایل فاکتور (JPEG یا PNG)",
            type=["jpg", "jpeg", "png"],
            key="invoice_upload",
        )
        if uploaded is not None:
            uploaded_bytes = uploaded.getvalue()
    else:
        sample_files = list_sample_files(SAMPLES_DIR)
        if sample_files:
            names = [path.name for path in sample_files]
            selected_name = st.selectbox("نمونه دمو", options=names, key="sample_choice")
            if selected_name:
                sample_path = SAMPLES_DIR / selected_name
        else:
            st.warning(
                "هیچ نمونه‌ای در پوشه samples پیدا نشد؛ "
                "در حالت «بارگذاری فایل» فایل خود را انتخاب کنید."
            )

    with st.expander("اطلاعات ادعا (اختیاری)", expanded=False):
        claim_id_text = st.text_input("شناسه ادعا", key="claim_id")
        declared_total_text = st.text_input(
            "مبلغ اعلام‌شده در ادعا (ریال)",
            key="declared_total",
            placeholder="مثلاً ۲۵۰٬۰۰۰ یا 250000",
        )
        declared_date_text = st.text_input(
            "تاریخ فاکتور در ادعا",
            key="declared_date",
            placeholder="۱۴۰۵/۰۹/۲۶ یا 2026-12-17",
        )

    has_source = uploaded_bytes is not None or sample_path is not None
    if not has_source:
        st.caption(
            "برای فعال شدن دکمه تحلیل، ابتدا فایل را بارگذاری کنید یا نمونه را انتخاب کنید."
        )
    analyze_clicked = st.button(
        "تحلیل فاکتور",
        type="primary",
        key="analyze_button",
        disabled=not has_source,
    )
    if analyze_clicked:
        try:
            request = build_request(
                uploaded_bytes=uploaded_bytes,
                sample_path=sample_path,
                declared_total=parse_declared_total(declared_total_text),
                declared_date=parse_declared_date(declared_date_text),
                claim_id=normalize_claim_id(claim_id_text),
            )
        except ValueError as exc:
            st.error(f"ورودی نامعتبر است: {exc}")
        else:
            settings = build_settings()
            try:
                with st.spinner("در حال تحلیل فاکتور..."):
                    report = run_analysis(request, settings=settings)
            except (UnreadableImageError, FileNotFoundError, ValueError) as exc:
                st.error(f"تحلیل انجام نشد: {exc}")
            except Exception as exc:
                st.error(f"خطای غیرمنتظره در تحلیل: {exc}")
            else:
                render_report(report, artifacts_dir=settings.artifacts_dir)


if __name__ == "__main__":
    main()
