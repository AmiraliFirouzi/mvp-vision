"""Streamlit dashboard entry point for the insurance invoice fraud MVP."""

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
from fraudguard.config import Settings, missing_vlm_fields
from fraudguard.imaging import UnreadableImageError
from fraudguard.logs import LOG_FILE_NAME, configure_logging, read_log_tail, register_secret
from fraudguard.persian import format_money_fa, parse_money, to_persian_digits
from fraudguard.pipeline import run_analysis
from fraudguard.policy import PUBLIC_MESSAGES_FA
from fraudguard.report import finding_location_fa, humanize_identifiers_fa
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisRequest,
    AnalysisStatus,
    ArchiveEntry,
    CheckStatus,
    Decision,
    DocumentType,
    EvidencePackage,
    Finding,
    InternalPriority,
    InternalVerdict,
    Layer1Report,
    LayerStatus,
    MetadataState,
    PublicStatus,
    ReviewAssessment,
    RiskLevel,
    Severity,
)

logger = logging.getLogger("fraudguard.app")

APP_TITLE = "سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه"
DECISION_SUPPORT_LABEL = "ابزار کمک‌تصمیم"
APP_TAGLINE = "ارسال فاکتور، مشاهدهٔ نتیجهٔ اولیه و بررسی گزارش در یک داشبورد ساده."
VAZIRMATN_CDN = (
    "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
)
TAB_UPLOAD = "ثبت و پیگیری سند"
TAB_REVIEW = "بررسی کارشناس"
TAB_TECHNICAL = "جزئیات فنی و لاگ‌ها"
TAB_EXPERT = TAB_REVIEW
TAB_LAB = TAB_TECHNICAL
SOURCE_UPLOAD = "بارگذاری فایل"
SOURCE_SAMPLE = "انتخاب نمونه"
SAMPLES_DIR = Path("samples")
STATE_REPORT = "fg_report"
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}

_DECISION_LABELS: dict[Decision, str] = {
    Decision.APPROVE: "تأیید",
    Decision.MANUAL_REVIEW: "بررسی دستی",
    Decision.REJECT: "رد",
    Decision.REFER_INSPECTION: "ارجاع به بازرسی",
}
_VERDICT_LABELS: dict[Decision, str] = {
    Decision.APPROVE: "بدون نشانه تقلب",
    Decision.MANUAL_REVIEW: "نیازمند بررسی انسانی",
    Decision.REJECT: "مشکوک به تقلب",
    Decision.REFER_INSPECTION: "مشکوک به تقلب",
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
_METADATA_LABELS: dict[MetadataState, str] = {
    MetadataState.INTACT: "سالم",
    MetadataState.EDITED: "ویرایش‌شده",
    MetadataState.STRIPPED_MESSENGER: "پاک‌شده (پیام‌رسان)",
    MetadataState.STRIPPED_UNKNOWN: "پاک‌شده/نامشخص",
}
_LAYER_LABELS: dict[int, str] = {
    0: "کیفیت تصویر",
    1: "متادیتا",
    2: "تحلیل پیکسلی",
    3: "VLM-A (استخراج)",
    4: "ممیزی ریاضی/تاریخ",
}
_WEIGHT_LABELS: dict[str, str] = {
    "l1": "متادیتا",
    "l2": "تحلیل پیکسلی",
    "l3": "VLM-A (استخراج)",
    "l4": "ممیزی ریاضی/تاریخ",
}
_STATUS_LABELS: dict[LayerStatus, str] = {
    LayerStatus.OK: "موفق",
    LayerStatus.WARNING: "هشدار",
    LayerStatus.ERROR: "خطا",
    LayerStatus.SKIPPED: "ردشده",
}
_PUBLIC_STATUS_LABELS: dict[PublicStatus, str] = {
    PublicStatus.RESUBMIT_REQUIRED: "نیاز به تصویر واضح‌تر",
    PublicStatus.UNDER_REVIEW: "در حال بررسی",
    PublicStatus.NO_SIGNIFICANT_SIGNAL: "بدون نشانهٔ قابل توجه",
    PublicStatus.TEMPORARILY_UNAVAILABLE: "موقتاً در دسترس نیست",
}
_PUBLIC_STATUS_TONES: dict[PublicStatus, str] = {
    PublicStatus.RESUBMIT_REQUIRED: "warn",
    PublicStatus.UNDER_REVIEW: "review",
    PublicStatus.NO_SIGNIFICANT_SIGNAL: "ok",
    PublicStatus.TEMPORARILY_UNAVAILABLE: "muted",
}
_PUBLIC_STATUS_NEXT_STEPS: dict[PublicStatus, str] = {
    PublicStatus.RESUBMIT_REQUIRED: "لطفاً تصویر واضح‌تری از کل سند بارگذاری کنید.",
    PublicStatus.UNDER_REVIEW: "نیازی به ارسال مجدد نیست؛ نتیجه پس از بررسی کارشناس اعلام می‌شود.",
    PublicStatus.NO_SIGNIFICANT_SIGNAL: "در بررسی اولیه نشانهٔ قابل توجهی مشاهده نشد.",
    PublicStatus.TEMPORARILY_UNAVAILABLE: "لطفاً چند دقیقهٔ دیگر دوباره تلاش کنید.",
}
_INTERNAL_VERDICT_LABELS: dict[InternalVerdict, str] = {
    InternalVerdict.NO_SIGNIFICANT_SIGNAL: "بدون نشانهٔ قابل توجه",
    InternalVerdict.SUSPICIOUS: "مشکوک",
    InternalVerdict.HIGH_SUSPICION: "مشکوک شدید",
    InternalVerdict.INCONCLUSIVE: "نامشخص",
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
_REVIEW_ASSESSMENT_LABELS: dict[ReviewAssessment, str] = {
    ReviewAssessment.NO_SIGNIFICANT_SIGNAL: "بدون نشانهٔ قابل توجه",
    ReviewAssessment.SUSPICIOUS: "مشکوک",
    ReviewAssessment.HIGH_SUSPICION: "مشکوک شدید",
    ReviewAssessment.INCONCLUSIVE: "نامشخص",
}
_CHECK_STATUS_LABELS: dict[CheckStatus, str] = {
    CheckStatus.PASSED: "بدون یافته",
    CheckStatus.FOUND: "یافته",
    CheckStatus.ERROR: "خطا",
    CheckStatus.SKIPPED: "ردشده",
    CheckStatus.NOT_APPLICABLE: "قابل اجرا نبود",
}
_DOCUMENT_TYPE_LABELS: dict[DocumentType, str] = {
    DocumentType.MEDICAL_PRESCRIPTION: "نسخه پزشکی",
    DocumentType.HOSPITAL_BILL: "صورتحساب بیمارستان",
    DocumentType.MEDICAL_CERTIFICATE: "گواهی پزشکی",
    DocumentType.AUTO_REPAIR: "فاکتور تعمیرگاه",
    DocumentType.POLICE_REPORT: "گزارش پلیس",
    DocumentType.GENERAL_INVOICE: "فاکتور عمومی",
    DocumentType.UNKNOWN: "نامشخص",
}
_SOURCE_LABELS: dict[str, str] = {
    "pixel_ela": "ELA (فشرده‌سازی)",
    "pixel_srm": "SRM (نویز باقی‌مانده)",
    "pixel_erasure": "پاک‌کن/وصلهٔ سفید",
    "pixel_residual_stats": "آمار باقی‌مانده",
    "pixel_color_channels": "رنگ جوهر",
    "pixel_copy_move": "کپی-جابه‌جایی",
    "pixel_resampling": "بازنمونه‌گیری",
    "pixel_doctamper": "DocTamper/DTD",
    "quality": "کیفیت تصویر",
    "metadata": "متادیتا",
    "typography": "تایپوگرافی نام",
    "digit_scripts": "خط ارقام",
    "vlm_visual": "یافتهٔ بصری VLM-A",
    "vlm_extraction": "استخراج VLM-A",
    "audit": "ممیزی ریاضی/تاریخ",
}
_DETECTOR_LABELS: dict[str, tuple[str, bool]] = {
    "ela": ("ELA (فشرده‌سازی)", False),
    "srm": ("SRM (نویز باقی‌مانده)", False),
    "erasure": ("پاک‌کن/وصلهٔ سفید", False),
    "residual_stats": ("آمار باقی‌مانده", True),
    "color_channels": ("رنگ جوهر", True),
    "copy_move": ("کپی-جابه‌جایی", True),
    "resampling": ("بازنمونه‌گیری", True),
    "doctamper": ("DocTamper/DTD", True),
}

_CSS_BODY = """
:root {
    --fg-bg: #070d18;
    --fg-bg-soft: #0b1424;
    --fg-surface: #101c31;
    --fg-surface-2: #14233d;
    --fg-border: rgba(148, 163, 184, 0.16);
    --fg-border-strong: rgba(148, 163, 184, 0.3);
    --fg-text: #e6edf7;
    --fg-muted: #9fb0c8;
    --fg-accent: #38bdf8;
    --fg-accent-2: #818cf8;
    --fg-ok: #34d399;
    --fg-warn: #fbbf24;
    --fg-bad: #f87171;
}

html, body, .stApp {
    direction: rtl;
    text-align: right;
    font-family: "Vazirmatn", Tahoma, sans-serif;
}

.stApp,
.stApp *:not([data-testid="stIconMaterial"]):not(.material-symbols-rounded) {
    font-family: "Vazirmatn", Tahoma, sans-serif;
}

[data-testid="stAppViewContainer"] {
    direction: rtl;
    text-align: right;
}

.stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stWidgetLabel"],
.stApp label, .stApp p, .stApp h1, .stApp h2, .stApp h3, .stApp li {
    text-align: right;
}

code, pre {
    direction: ltr;
    text-align: left;
    font-family: Consolas, "Courier New", monospace !important;
}

.stApp {
    background:
        radial-gradient(900px 420px at 92% -10%, rgba(56, 189, 248, 0.12), transparent 70%),
        var(--fg-bg);
    color: var(--fg-text);
}

[data-testid="stHeader"] {
    background: transparent;
}

.block-container {
    max-width: 1220px;
    padding-top: 0.8rem;
    padding-bottom: 2.2rem;
}

/* Header */
.fg-hero {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    border: 1px solid var(--fg-border);
    border-radius: 16px;
    padding: 0.85rem 1.25rem;
    margin-bottom: 0.55rem;
    background: linear-gradient(135deg, rgba(16, 31, 55, 0.95), rgba(10, 20, 38, 0.95));
    box-shadow: 0 10px 26px rgba(2, 6, 23, 0.26);
}

.fg-hero-main {
    max-width: 780px;
}

.fg-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.18rem 0.7rem;
    border-radius: 999px;
    border: 1px solid rgba(56, 189, 248, 0.35);
    background: rgba(56, 189, 248, 0.1);
    color: #7dd3fc;
    font-size: 0.76rem;
    font-weight: 700;
    margin-bottom: 0.55rem;
}

.fg-badge::before {
    content: "";
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--fg-accent);
}

.fg-hero h1 {
    font-size: clamp(1.2rem, 1.8vw, 1.5rem);
    line-height: 1.55;
    margin: 0 0 0.15rem 0;
    color: #f8fafc;
    font-weight: 800;
}

.fg-hero p {
    margin: 0;
    color: var(--fg-muted);
    font-size: 0.83rem;
    line-height: 1.75;
}

/* Mode notice */
.fg-mode-note {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    border: 1px solid var(--fg-border);
    border-radius: 12px;
    background: rgba(13, 24, 43, 0.65);
    color: var(--fg-muted);
    padding: 0.55rem 0.9rem;
    font-size: 0.82rem;
    line-height: 1.7;
    margin-bottom: 0.9rem;
}

.fg-mode-dot {
    width: 8px;
    height: 8px;
    flex: 0 0 auto;
    border-radius: 50%;
    background: var(--fg-ok);
}

.fg-mode-warn {
    border-color: rgba(251, 191, 36, 0.35);
    color: #fde68a;
}

.fg-mode-warn .fg-mode-dot {
    background: var(--fg-warn);
}

.fg-ltr {
    direction: ltr;
    unicode-bidi: embed;
    white-space: nowrap;
}

.fg-mode-note {
    flex-wrap: wrap;
}

/* Tabs */
.stTabs [data-baseweb="tab-list"] {
    direction: rtl;
    gap: 0.35rem;
    width: 100%;
    padding: 0 0 0.45rem 0;
    margin-bottom: 0.75rem;
    border-bottom: 1px solid var(--fg-border);
    background: transparent;
}

.stTabs [data-baseweb="tab"] {
    height: auto;
    padding: 0.55rem 1rem;
    border-radius: 10px;
    border: 1px solid transparent;
    color: var(--fg-muted);
    font-weight: 700;
    font-size: 0.92rem;
    background: transparent;
}

.stTabs [data-baseweb="tab"]:hover {
    color: var(--fg-text);
    background: rgba(148, 163, 184, 0.07);
}

.stTabs [aria-selected="true"] {
    color: #f8fafc !important;
    background: rgba(56, 189, 248, 0.12);
    border-color: rgba(56, 189, 248, 0.3);
}

.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {
    display: none;
}

/* Streamlit containers and inputs */
[data-testid="stVerticalBlockBorderWrapper"] {
    border: 1px solid var(--fg-border) !important;
    border-radius: 16px !important;
    background: var(--fg-surface) !important;
    box-shadow: 0 10px 28px rgba(2, 6, 23, 0.22);
    padding: 0.35rem 0.25rem;
}

[data-testid="stFileUploaderDropzone"] {
    border: 1px dashed rgba(56, 189, 248, 0.45);
    border-radius: 12px;
    background: rgba(8, 15, 30, 0.5);
    padding: 1rem;
}

[data-testid="stFileUploaderDropzone"] button {
    border-radius: 9px;
    border: 1px solid var(--fg-border-strong);
    background: rgba(148, 163, 184, 0.12);
    color: var(--fg-text);
}

[data-testid="stTextInput"] input, [data-testid="stSelectbox"] > div > div {
    direction: rtl;
    border-radius: 10px !important;
    border-color: var(--fg-border) !important;
    background: rgba(8, 15, 30, 0.55) !important;
    color: var(--fg-text) !important;
}

.stButton > button[kind="primary"],
.stButton > button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #0ea5e9, #4f7df3);
    border: none;
    border-radius: 11px;
    color: #ffffff;
    font-weight: 800;
    padding: 0.62rem 1.2rem;
    box-shadow: 0 10px 24px rgba(14, 165, 233, 0.24);
}

.stButton > button[kind="primary"]:hover,
.stButton > button[data-testid="stBaseButton-primary"]:hover {
    filter: brightness(1.06);
    transform: translateY(-1px);
}

.stButton > button:disabled {
    opacity: 0.45;
    box-shadow: none;
    transform: none;
}

[data-testid="stRadio"] [role="radiogroup"] {
    gap: 0.5rem;
    flex-wrap: wrap;
}

[data-testid="stRadio"] [role="radiogroup"] label {
    padding: 0.35rem 0.85rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(8, 15, 30, 0.45);
}

[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {
    border-color: rgba(56, 189, 248, 0.65);
    background: rgba(56, 189, 248, 0.13);
}

[data-testid="stExpander"] details {
    border: 1px solid var(--fg-border) !important;
    border-radius: 12px !important;
    background: rgba(13, 24, 43, 0.55) !important;
}

[data-testid="stExpander"] summary {
    font-weight: 700;
    color: var(--fg-text);
}

[data-testid="stImage"] img {
    border-radius: 12px;
    border: 1px solid var(--fg-border);
}

/* Typography and headings */
.fg-panel-title {
    font-size: 1.05rem;
    font-weight: 800;
    color: #f8fafc;
    margin-bottom: 0.15rem;
}

.fg-section-title {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.96rem;
    font-weight: 800;
    color: #f1f5f9;
    margin: 0.95rem 0 0.5rem 0;
}

.fg-section-title::before {
    content: "";
    width: 3px;
    height: 1rem;
    border-radius: 999px;
    background: var(--fg-accent);
}

.fg-subsection-title {
    font-size: 0.84rem;
    font-weight: 700;
    color: var(--fg-muted);
    margin: 0.8rem 0 0.4rem 0;
}

.fg-panel-lead {
    color: var(--fg-muted);
    font-size: 0.86rem;
    line-height: 1.8;
    margin: -0.2rem 0 0.8rem 0;
}

/* Result / decision card */
.fg-card {
    border: 1px solid var(--fg-border);
    border-radius: 16px;
    background: var(--fg-surface);
    padding: 1.15rem 1.25rem;
}

.fg-result-card {
    --fg-accent: var(--fg-accent);
    display: grid;
    grid-template-columns: minmax(0, 1fr) 195px;
    gap: 1rem;
    align-items: center;
    border-right: 4px solid var(--fg-accent);
    margin-bottom: 0.65rem;
    padding: 0.85rem 1.05rem;
}

.fg-decision-approve { --fg-accent: var(--fg-ok); }
.fg-decision-review { --fg-accent: var(--fg-warn); }
.fg-decision-reject { --fg-accent: var(--fg-bad); }
.fg-decision-inspect { --fg-accent: #fb923c; }

.fg-card-label {
    color: var(--fg-muted);
    font-size: 0.78rem;
    font-weight: 700;
    margin-bottom: 0.25rem;
}

.fg-decision {
    font-size: 1.45rem;
    font-weight: 800;
    line-height: 1.4;
    color: #f8fafc;
}

.fg-pill-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin-top: 0.65rem;
}

.fg-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    padding: 0.22rem 0.65rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(8, 15, 30, 0.45);
    color: #dbe7f5;
    font-size: 0.78rem;
}

.fg-risk-high, .fg-risk-critical {
    border-color: rgba(248, 113, 113, 0.35);
    color: #fecaca;
}

.fg-risk-medium {
    border-color: rgba(251, 191, 36, 0.35);
    color: #fde68a;
}

.fg-score-box {
    border: 1px solid var(--fg-border);
    border-radius: 12px;
    background: rgba(8, 15, 30, 0.45);
    padding: 0.6rem 0.75rem;
}

.fg-score-label {
    color: var(--fg-muted);
    font-size: 0.76rem;
    font-weight: 700;
}

.fg-score-value {
    font-size: 1.55rem;
    font-weight: 800;
    color: #f8fafc;
    margin: 0.15rem 0 0.45rem 0;
}

.fg-score-value span {
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--fg-muted);
}

.fg-score-track {
    height: 7px;
    border-radius: 999px;
    background: rgba(148, 163, 184, 0.18);
    overflow: hidden;
}

.fg-score-fill {
    height: 100%;
    border-radius: 999px;
    background: var(--fg-accent);
}

.fg-card-note {
    grid-column: 1 / -1;
    border-top: 1px solid var(--fg-border);
    padding-top: 0.45rem;
    color: var(--fg-muted);
    font-size: 0.72rem;
}

/* Result bar and stats */
.fg-result-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.2rem 0 0.9rem 0;
}

.fg-mini-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    padding: 0.25rem 0.65rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(13, 24, 43, 0.65);
    color: var(--fg-muted);
    font-size: 0.76rem;
}

.fg-mini-chip b {
    color: var(--fg-text);
}

.fg-mini-chip-accent {
    border-color: rgba(56, 189, 248, 0.35);
    color: #7dd3fc;
}

.fg-stats-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.75rem;
    margin-bottom: 0.9rem;
}

.fg-stat {
    border: 1px solid var(--fg-border);
    border-radius: 14px;
    background: var(--fg-surface);
    padding: 0.8rem 0.95rem;
}

.fg-stat-label {
    color: var(--fg-muted);
    font-size: 0.76rem;
    font-weight: 700;
}

.fg-stat-value {
    font-size: 1rem;
    font-weight: 800;
    color: #f8fafc;
    margin: 0.15rem 0;
}

.fg-stat-hint {
    color: var(--fg-muted);
    font-size: 0.72rem;
}

/* Findings */
.fg-finding {
    border: 1px solid var(--fg-border);
    border-right: 4px solid var(--fg-muted);
    border-radius: 12px;
    background: var(--fg-surface);
    padding: 0.65rem 0.8rem;
    margin-bottom: 0.5rem;
}

.fg-sev-info { border-right-color: #64748b; }
.fg-sev-low { border-right-color: #38bdf8; }
.fg-sev-medium { border-right-color: var(--fg-warn); }
.fg-sev-high { border-right-color: #fb923c; }
.fg-sev-critical { border-right-color: var(--fg-bad); }

.fg-finding-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.55rem;
    color: var(--fg-muted);
    font-size: 0.74rem;
    margin-bottom: 0.3rem;
}

.fg-finding-code {
    direction: ltr;
    unicode-bidi: embed;
    font-family: Consolas, "Courier New", monospace;
    font-size: 0.7rem;
    padding: 0.05rem 0.35rem;
    border-radius: 5px;
    background: rgba(148, 163, 184, 0.12);
}

.fg-finding-title {
    font-size: 0.9rem;
    font-weight: 800;
    color: #f1f5f9;
}

.fg-finding-detail {
    color: #cbd7e8;
    font-size: 0.79rem;
    line-height: 1.7;
    margin-top: 0.15rem;
}

.fg-finding-location {
    display: inline-block;
    margin-top: 0.45rem;
    padding: 0.15rem 0.55rem;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.08);
    border: 1px solid rgba(56, 189, 248, 0.18);
    color: #93c5fd;
    font-size: 0.75rem;
}

/* Report text */
.fg-report {
    white-space: pre-line;
    border: 1px solid var(--fg-border);
    border-radius: 13px;
    background: var(--fg-surface);
    padding: 0.8rem 0.95rem;
    color: #d7e2f1;
    font-size: 0.83rem;
    line-height: 1.8;
}

/* Tables */
.fg-table-wrap {
    overflow-x: auto;
    border: 1px solid var(--fg-border);
    border-radius: 13px;
    background: var(--fg-surface);
    margin-bottom: 0.7rem;
}

.fg-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.82rem;
}

.fg-table th {
    background: rgba(8, 15, 30, 0.55);
    color: var(--fg-muted);
    font-weight: 700;
    padding: 0.6rem 0.75rem;
    text-align: right;
    border-bottom: 1px solid var(--fg-border);
    white-space: nowrap;
}

.fg-table td {
    padding: 0.55rem 0.75rem;
    text-align: right;
    border-bottom: 1px solid rgba(148, 163, 184, 0.09);
    color: #d7e2f1;
    vertical-align: top;
}

.fg-table tr:last-child td {
    border-bottom: none;
}

.fg-empty-inline {
    border: 1px dashed var(--fg-border-strong);
    border-radius: 12px;
    padding: 0.75rem 0.9rem;
    color: var(--fg-muted);
    font-size: 0.82rem;
    background: rgba(13, 24, 43, 0.45);
}

.fg-empty-ok {
    border-color: rgba(52, 211, 153, 0.35);
    color: #a7f3d0;
}

/* Status chips and metadata */
.fg-status {
    display: inline-flex;
    padding: 0.12rem 0.55rem;
    border-radius: 999px;
    font-size: 0.73rem;
    font-weight: 700;
    border: 1px solid var(--fg-border);
}

.fg-status-ok {
    color: #a7f3d0;
    border-color: rgba(52, 211, 153, 0.3);
    background: rgba(52, 211, 153, 0.08);
}
.fg-status-warning {
    color: #fde68a;
    border-color: rgba(251, 191, 36, 0.3);
    background: rgba(251, 191, 36, 0.08);
}
.fg-status-error {
    color: #fecaca;
    border-color: rgba(248, 113, 113, 0.3);
    background: rgba(248, 113, 113, 0.08);
}
.fg-status-skipped { color: var(--fg-muted); }

.fg-chip-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin-bottom: 0.6rem;
}

.fg-chip {
    display: inline-flex;
    padding: 0.22rem 0.65rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(13, 24, 43, 0.55);
    color: #cbd7e8;
    font-size: 0.76rem;
}

.fg-chip-ok { border-color: rgba(52, 211, 153, 0.3); color: #a7f3d0; }
.fg-chip-warn { border-color: rgba(251, 191, 36, 0.3); color: #fde68a; }

/* Weights */
.fg-weights-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.55rem;
}

.fg-weight-card {
    display: flex;
    justify-content: space-between;
    align-items: center;
    border: 1px solid var(--fg-border);
    border-radius: 11px;
    background: var(--fg-surface);
    padding: 0.55rem 0.75rem;
    color: var(--fg-muted);
    font-size: 0.8rem;
}

.fg-weight-value {
    color: #f1f5f9;
    font-weight: 800;
}

/* Empty state */
.fg-empty {
    border: 1px dashed var(--fg-border-strong);
    border-radius: 16px;
    padding: 1.6rem 1.25rem;
    text-align: center;
    background: rgba(13, 24, 43, 0.45);
    margin-top: 0.4rem;
}

.fg-empty-icon {
    width: 44px;
    height: 44px;
    margin: 0 auto 0.6rem auto;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.35rem;
    border-radius: 13px;
    background: rgba(56, 189, 248, 0.1);
    border: 1px solid rgba(56, 189, 248, 0.22);
}

.fg-empty-title {
    font-size: 1rem;
    font-weight: 800;
    color: #f1f5f9;
    margin-bottom: 0.3rem;
}

.fg-empty-text {
    color: var(--fg-muted);
    font-size: 0.83rem;
    line-height: 1.85;
    max-width: 520px;
    margin: 0 auto;
}

/* Public (customer) result */
.fg-public-card {
    --fg-tone: var(--fg-accent);
    border: 1px solid var(--fg-border);
    border-top: 4px solid var(--fg-tone);
    border-radius: 16px;
    background: linear-gradient(180deg, rgba(17, 31, 54, 0.96), rgba(11, 21, 39, 0.96));
    padding: 1.15rem 1.25rem;
    margin-bottom: 0.8rem;
}

.fg-public-review { --fg-tone: var(--fg-accent); }
.fg-public-ok { --fg-tone: var(--fg-ok); }
.fg-public-warn { --fg-tone: var(--fg-warn); }
.fg-public-muted { --fg-tone: #94a3b8; }

.fg-public-kicker {
    color: var(--fg-muted);
    font-size: 0.78rem;
    font-weight: 700;
}

.fg-public-status {
    font-size: 1.5rem;
    font-weight: 800;
    color: #f8fafc;
    margin: 0.25rem 0 0.4rem 0;
}

.fg-public-message {
    color: #d7e2f1;
    font-size: 0.9rem;
    line-height: 1.9;
}

.fg-public-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
    margin-top: 0.85rem;
    padding-top: 0.7rem;
    border-top: 1px solid var(--fg-border);
    color: var(--fg-muted);
    font-size: 0.78rem;
}

.fg-public-code {
    direction: ltr;
    unicode-bidi: embed;
    font-family: Consolas, "Courier New", monospace;
    font-size: 0.74rem;
    padding: 0.12rem 0.45rem;
    border-radius: 6px;
    background: rgba(8, 15, 30, 0.55);
    color: #cbd5e1;
}

.fg-public-note {
    color: var(--fg-muted);
}

/* Internal result strip */
.fg-internal-strip {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.45rem;
    margin-bottom: 0.5rem;
}

.fg-internal-item {
    border: 1px solid var(--fg-border);
    border-radius: 11px;
    background: rgba(13, 24, 43, 0.7);
    padding: 0.45rem 0.65rem;
}

.fg-facts-grid {
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 0.5rem;
    margin-bottom: 0.55rem;
}

.fg-pipeline-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.65rem;
    margin-bottom: 0.9rem;
}

.fg-pipeline-card {
    border: 1px solid var(--fg-border);
    border-radius: 13px;
    background: var(--fg-surface);
    padding: 0.75rem 0.85rem;
}

.fg-pipeline-card.fg-pipeline-vlm {
    border-color: rgba(56, 189, 248, 0.28);
    background: linear-gradient(180deg, rgba(17, 31, 54, 0.95), rgba(12, 22, 40, 0.95));
}

.fg-pipeline-head {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
}

.fg-pipeline-title {
    font-weight: 800;
    color: #f1f5f9;
    font-size: 0.88rem;
}

.fg-pipeline-head .fg-status {
    margin-right: auto;
}

.fg-pipeline-desc {
    color: var(--fg-muted);
    font-size: 0.76rem;
    line-height: 1.75;
    margin-top: 0.35rem;
}

.fg-pipeline-meta {
    color: #cbd7e8;
    font-size: 0.75rem;
    line-height: 1.8;
    margin-top: 0.4rem;
    padding-top: 0.4rem;
    border-top: 1px solid var(--fg-border);
}

.fg-pipeline-meta .fg-chip {
    margin: 0.15rem 0.2rem 0 0;
    padding: 0.1rem 0.45rem;
    font-size: 0.68rem;
}

.fg-fact-item {
    border: 1px solid var(--fg-border);
    border-radius: 11px;
    background: var(--fg-surface);
    padding: 0.45rem 0.65rem;
}

.fg-concerns-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
    gap: 0.5rem;
    margin-bottom: 0.55rem;
}

.fg-concerns-grid .fg-vlm-box {
    margin-bottom: 0;
    padding: 0.65rem 0.75rem;
}

.fg-internal-label {
    color: var(--fg-muted);
    font-size: 0.69rem;
    font-weight: 700;
}

.fg-internal-value {
    color: #f1f5f9;
    font-size: 0.86rem;
    font-weight: 800;
    margin-top: 0.05rem;
}

/* Customer flow steps */
.fg-flow-steps {
    display: grid;
    gap: 0.55rem;
    margin-top: 0.2rem;
}

.fg-flow-step {
    display: flex;
    align-items: flex-start;
    gap: 0.65rem;
    border: 1px solid var(--fg-border);
    border-radius: 12px;
    background: rgba(13, 24, 43, 0.5);
    padding: 0.65rem 0.8rem;
    color: #cbd7e8;
    font-size: 0.83rem;
    line-height: 1.75;
}

.fg-step-num {
    flex: 0 0 auto;
    width: 24px;
    height: 24px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 8px;
    background: rgba(56, 189, 248, 0.12);
    border: 1px solid rgba(56, 189, 248, 0.25);
    color: #7dd3fc;
    font-size: 0.78rem;
    font-weight: 800;
}

/* VLM details */
.fg-vlm-box {
    border: 1px solid var(--fg-border);
    border-radius: 13px;
    background: var(--fg-surface);
    padding: 0.85rem 1rem;
    margin-bottom: 0.7rem;
}

.fg-plain-list {
    margin: 0.35rem 0 0 0;
    padding: 0 1.1rem 0 0;
    color: #cbd7e8;
    font-size: 0.83rem;
    line-height: 1.85;
}

.fg-plain-list li {
    margin-bottom: 0.2rem;
}

/* Detector scores */
.fg-detector-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
    gap: 0.55rem;
    margin-bottom: 0.8rem;
}

.fg-detector-card {
    border: 1px solid var(--fg-border);
    border-radius: 11px;
    background: var(--fg-surface);
    padding: 0.55rem 0.75rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
}

.fg-detector-name {
    color: #cbd7e8;
    font-size: 0.79rem;
}

.fg-detector-score {
    color: #f1f5f9;
    font-weight: 800;
    font-size: 0.86rem;
}

.fg-detector-tag {
    display: inline-block;
    margin-right: 0.3rem;
    color: var(--fg-muted);
    font-size: 0.68rem;
}

@media (max-width: 860px) {
    .fg-result-card,
    .fg-stats-grid,
    .fg-internal-strip,
    .fg-facts-grid,
    .fg-pipeline-grid {
        grid-template-columns: 1fr;
    }
    .fg-score-box {
        max-width: none;
    }
}

@media (min-width: 861px) and (max-width: 1120px) {
    .fg-pipeline-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .fg-facts-grid {
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
}
"""

GLOBAL_CSS = f'<style>\n@import url("{VAZIRMATN_CDN}");\n{_CSS_BODY}</style>'


def inject_global_styles() -> None:
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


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


def build_settings() -> Settings:
    """Build dashboard settings from ``.env`` and process env (process env wins)."""
    return Settings()


def log_file_path(settings: Settings) -> Path:
    return Path(settings.log_dir) / LOG_FILE_NAME


def render_mode_notice_html(settings: Settings) -> str:
    if settings.vlm_mock_mode:
        return (
            '<div class="fg-mode-note" dir="rtl">'
            '<span class="fg-mode-dot"></span>'
            "حالت شبیه‌سازی فعال است؛ تحلیل بدون تماس شبکه اجرا می‌شود."
            "</div>"
        )
    connection_a = settings.vlm_connection("a")
    connection_b = settings.vlm_connection("b")
    model_a = html.escape(connection_a.model or "تنظیم‌نشده")
    model_b = html.escape(connection_b.model or "تنظیم‌نشده")
    missing: list[str] = []
    for connection in (connection_a, connection_b):
        for name in missing_vlm_fields(
            base_url=connection.base_url,
            api_key=connection.api_key,
            model=connection.model,
        ):
            if name not in missing:
                missing.append(name)
    if missing:
        missing_text = html.escape("، ".join(missing))
        return (
            '<div class="fg-mode-note fg-mode-warn" dir="rtl">'
            '<span class="fg-mode-dot"></span>'
            f"پیکربندی VLM در فایل .env ناقص است؛ این متغیرها خالی‌اند: {missing_text}"
            "</div>"
        )
    return (
        '<div class="fg-mode-note" dir="rtl">'
        '<span class="fg-mode-dot"></span>'
        f"حالت واقعی فعال است؛ مدل VLM-A (استخراج/تایپوگرافی): "
        f'<span class="fg-ltr"><b>{model_a}</b></span> · '
        f"مدل VLM-B (تحلیل نهایی): "
        f'<span class="fg-ltr"><b>{model_b}</b></span>'
        "</div>"
    )


def parse_claim_total(value: str | None) -> Decimal | None:
    """Parse an optional user-claimed amount; blank means no claim."""
    if value is None or not value.strip():
        return None
    parsed = parse_money(value.strip())
    if parsed is None:
        raise ValueError("مبلغ ادعاشده معتبر نیست؛ لطفاً یک مبلغ عددی وارد کنید.")
    return parsed


def normalize_claim_date(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip()


def build_request(
    *,
    uploaded_bytes: bytes | None = None,
    sample_path: Path | None = None,
    declared_total: Decimal | None = None,
    declared_date: str | None = None,
) -> AnalysisRequest:
    if (uploaded_bytes is None) == (sample_path is None):
        raise ValueError("provide exactly one of uploaded_bytes or sample_path")
    claims: dict[str, object] = {
        "declared_total": declared_total,
        "declared_date": declared_date,
    }
    if uploaded_bytes is not None:
        return AnalysisRequest(file_bytes=uploaded_bytes, **claims)
    return AnalysisRequest(file_path=sample_path, **claims)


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


def verdict_label(decision: Decision) -> str:
    return _VERDICT_LABELS[decision]


def risk_label(risk_level: RiskLevel) -> str:
    return _RISK_LABELS[risk_level]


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


def format_number_fa(value: int | float | Decimal | str) -> str:
    if isinstance(value, (int, float, Decimal)):
        return format_money_fa(Decimal(str(value)), unit="")
    return to_persian_digits(value)


def format_datetime_fa(value: datetime) -> str:
    return to_persian_digits(value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"))


def resolve_artifact_path(
    report: AnalysisReport, recorded_path: str | None, artifacts_dir: Path
) -> Path | None:
    if not recorded_path:
        return None
    recorded = Path(recorded_path)
    candidates = (artifacts_dir / report.run_id / recorded.name, recorded)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def resolve_overlay_path(report: AnalysisReport, artifacts_dir: Path) -> Path | None:
    return resolve_artifact_path(report, report.layer2.overlay_path, artifacts_dir)


def clear_stored_report() -> None:
    st.session_state.pop(STATE_REPORT, None)


def _clear_on_input_change() -> None:
    clear_stored_report()


def render_decision_card_html(report: AnalysisReport) -> str:
    css = _DECISION_CLASSES[report.decision]
    verdict = html.escape(verdict_label(report.decision))
    decision = html.escape(decision_label(report.decision))
    risk = html.escape(risk_label(report.risk_level))
    score = html.escape(format_score(report.risk_score))
    width = html.escape(f"{report.risk_score:g}")
    model = html.escape(report.layer3.model)
    mode_label = "شبیه‌سازی" if report.layer3.mock else "واقعی"
    return (
        f'<div class="fg-card fg-result-card fg-decision-{css}" dir="rtl">'
        '<div class="fg-result-main">'
        '<div class="fg-card-label">نتیجه تحلیل</div>'
        f'<div class="fg-decision">{verdict}</div>'
        '<div class="fg-pill-row">'
        f'<span class="fg-pill">تصمیم پیشنهادی: <b>{decision}</b></span>'
        f'<span class="fg-pill fg-risk-{report.risk_level.value}">'
        f"سطح ریسک: <b>{risk}</b></span>"
        f'<span class="fg-pill">VLM: <b>{model}</b> ({mode_label})</span>'
        "</div>"
        "</div>"
        '<div class="fg-score-box">'
        '<div class="fg-score-label">امتیاز ریسک</div>'
        f'<div class="fg-score-value">{score}<span> از ۱۰۰</span></div>'
        '<div class="fg-score-track">'
        f'<div class="fg-score-fill" style="width: {width}%"></div>'
        "</div>"
        "</div>"
        '<div class="fg-card-note">'
        "این خروجی پیشنهاد ابزار کمک‌تصمیم است و تصمیم نهایی با بازبین انسانی است."
        "</div>"
        "</div>"
    )


def resolve_typography_artifact_paths(
    report: AnalysisReport, artifacts_dir: Path
) -> tuple[Path | None, Path | None]:
    """Return (pair.png, contact_sheet.png) when a typography mismatch was found."""
    if not any(finding.code == "L3_NAME_FONT_MISMATCH" for finding in report.findings):
        return None, None
    base = Path(artifacts_dir) / report.run_id / "typography"
    pair = base / "pair.png"
    contact_sheet = base / "contact_sheet.png"
    return (
        pair if pair.is_file() else None,
        contact_sheet if contact_sheet.is_file() else None,
    )


def render_finding_card_html(finding: Finding) -> str:
    severity = html.escape(severity_label(finding.severity))
    layer = html.escape(_LAYER_LABELS[finding.layer])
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


def render_result_bar_html(report: AnalysisReport) -> str:
    run_id = html.escape(report.run_id)
    model = html.escape(report.layer3.model)
    mode_label = "شبیه‌سازی" if report.layer3.mock else "واقعی"
    created = html.escape(format_datetime_fa(report.created_at))
    return (
        '<div class="fg-result-bar" dir="rtl">'
        '<span class="fg-mini-chip fg-mini-chip-accent">نتیجه آخرین تحلیل</span>'
        f'<span class="fg-mini-chip">شناسه اجرا: <b dir="ltr">{run_id}</b></span>'
        f'<span class="fg-mini-chip">VLM: <b>{model}</b> ({mode_label})</span>'
        f'<span class="fg-mini-chip">زمان ثبت: {created}</span>'
        "</div>"
    )


def render_stat_tiles_html(report: AnalysisReport) -> str:
    pixel_risk = html.escape(format_score(report.layer2.pixel_risk))
    metadata = html.escape(metadata_state_label(report.layer1))
    model = html.escape(report.layer3.model)
    mode_hint = "شبیه‌سازی (بدون شبکه)" if report.layer3.mock else "سرویس واقعی"
    return (
        '<div class="fg-stats-grid" dir="rtl">'
        '<div class="fg-stat">'
        '<div class="fg-stat-label">ریسک پیکسلی</div>'
        f'<div class="fg-stat-value">{pixel_risk} از ۱۰۰</div>'
        '<div class="fg-stat-hint">ترکیب ELA و SRM</div>'
        "</div>"
        '<div class="fg-stat">'
        '<div class="fg-stat-label">وضعیت متادیتا</div>'
        f'<div class="fg-stat-value">{metadata}</div>'
        '<div class="fg-stat-hint">EXIF، XMP و نشانه‌های ویرایش</div>'
        "</div>"
        '<div class="fg-stat">'
        '<div class="fg-stat-label">مدل VLM</div>'
        f'<div class="fg-stat-value">{model}</div>'
        f'<div class="fg-stat-hint">{mode_hint}</div>'
        "</div>"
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
    report: AnalysisReport,
) -> list[tuple[int, LayerStatus, int | None, str]]:
    statuses: list[tuple[int, LayerStatus]] = [
        (0, report.layer0.status),
        (1, report.layer1.status),
        (2, report.layer2.status),
        (3, report.layer3.status),
        (4, report.layer4.status),
    ]
    rows: list[tuple[int, LayerStatus, int | None, str]] = []
    for index, status in statuses:
        duration = report.durations_ms.get(f"layer{index}")
        note = ""
        if index == 3:
            mode = "شبیه‌سازی" if report.layer3.mock else "واقعی"
            note = (
                f"مدل {report.layer3.model} ({mode}) · "
                f"پاسخ VLM: {format_number_fa(report.layer3.latency_ms)} میلی‌ثانیه"
            )
        rows.append((index, status, duration, note))
    return rows


def _pipeline_meta(
    *,
    status: LayerStatus,
    duration_ms: int | None,
    model: str | None = None,
    mode: str | None = None,
    extra_html: str = "",
) -> str:
    parts: list[str] = []
    if duration_ms is not None:
        parts.append(f"زمان: {format_number_fa(duration_ms)} میلی‌ثانیه")
    if model:
        model_part = f"مدل: <span class=\"fg-ltr\">{html.escape(model)}</span>"
        if mode:
            model_part += f" ({html.escape(mode)})"
        parts.append(model_part)
    if extra_html:
        parts.append(extra_html)
    meta = " · ".join(parts) if parts else "—"
    return f'<div class="fg-pipeline-meta">{meta}</div>'


def render_pipeline_overview_html(report: AnalysisReport) -> str:
    """Render the full pipeline including VLM-A and VLM-B as ordered step cards."""
    layer3_mode = "شبیه‌سازی" if report.layer3.mock else "واقعی"
    subchecks: list[str] = []
    for key, status in report.layer3.subcheck_status.items():
        label = {"typography": "تایپوگرافی", "digit_scripts": "خط ارقام"}.get(
            key, humanize_identifiers_fa(key)
        )
        subchecks.append(
            f'<span class="fg-chip">{html.escape(label)}: '
            f"{html.escape(_CHECK_STATUS_LABELS.get(status, status.value))}</span>"
        )
    vlm_a_duration = report.durations_ms.get("layer3")
    if report.vlm_review is not None:
        vlm_b_status = LayerStatus.OK
        vlm_b_note = (
            "ارزیابی: "
            f"{html.escape(_REVIEW_ASSESSMENT_LABELS[report.vlm_review.assessment])}"
        )
    elif report.vlm_review_model:
        vlm_b_status = LayerStatus.ERROR
        vlm_b_note = "خروجی معتبر ثبت نشد؛ سیاست جایگزین اعمال شد"
    else:
        vlm_b_status = LayerStatus.SKIPPED
        vlm_b_note = "برای این اجرا فعال/ثبت نشده است"
    vlm_b_mode = (
        "شبیه‌سازی"
        if report.vlm_review_mock is True
        else "واقعی"
        if report.vlm_review_mock is False
        else None
    )
    steps: list[dict[str, object]] = [
        {
            "num": "۱",
            "title": "کیفیت تصویر",
            "desc": "کنترل تاری و جست‌وجوی سند تکراری در آرشیو",
            "status": report.layer0.status,
            "meta": _pipeline_meta(
                status=report.layer0.status,
                duration_ms=report.durations_ms.get("layer0"),
            ),
        },
        {
            "num": "۲",
            "title": "متادیتا",
            "desc": "بررسی EXIF/XMP، نشانه‌های ویرایش و ناهنجاری زمانی",
            "status": report.layer1.status,
            "meta": _pipeline_meta(
                status=report.layer1.status,
                duration_ms=report.durations_ms.get("layer1"),
            ),
        },
        {
            "num": "۳",
            "title": "تحلیل پیکسلی کلاسیک",
            "desc": "ELA، SRM، پاک‌کن سند، رنگ جوهر، Copy-Move و Resampling",
            "status": report.layer2.status,
            "meta": _pipeline_meta(
                status=report.layer2.status,
                duration_ms=report.durations_ms.get("layer2"),
            ),
        },
        {
            "num": "۴",
            "title": "VLM-A — استخراج و بازرسی",
            "desc": "خواندن اقلام و مبالغ، بازرسی بصری، تایپوگرافی نام و خط ارقام",
            "status": report.layer3.status,
            "vlm": True,
            "meta": _pipeline_meta(
                status=report.layer3.status,
                duration_ms=vlm_a_duration,
                model=report.layer3.model,
                mode=layer3_mode,
                extra_html="".join(subchecks),
            ),
        },
        {
            "num": "۵",
            "title": "ممیزی قطعی پایتون",
            "desc": "ممیزی عددی مبالغ، تاریخ و نقش‌های پرداخت با Decimal",
            "status": report.layer4.status,
            "meta": _pipeline_meta(
                status=report.layer4.status,
                duration_ms=report.durations_ms.get("layer4"),
            ),
        },
        {
            "num": "۶",
            "title": "VLM-B — تحلیل نهایی شواهد",
            "desc": "بررسی جامع شواهد، تضادها و پیشنهاد اولویت برای بازبین",
            "status": vlm_b_status,
            "vlm": True,
            "meta": _pipeline_meta(
                status=vlm_b_status,
                duration_ms=None,
                model=report.vlm_review_model,
                mode=vlm_b_mode,
                extra_html=f'<span class="fg-chip">{vlm_b_note}</span>',
            ),
        },
    ]
    cards: list[str] = []
    for step in steps:
        status = step["status"]
        if step.get("title") == "VLM-B — تحلیل نهایی شواهد" and status is LayerStatus.SKIPPED:
            status_label = "اجرا نشده"
        else:
            status_label = layer_status_label(status)  # type: ignore[arg-type]
        status_class = html.escape(status.value)  # type: ignore[union-attr]
        vlm_class = " fg-pipeline-vlm" if step.get("vlm") else ""
        cards.append(
            f'<div class="fg-pipeline-card{vlm_class}">'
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


def render_layers_table_html(report: AnalysisReport) -> str:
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


def render_weights_html(report: AnalysisReport) -> str:
    weights = report.layer4.weights_used
    if not weights:
        return (
            '<div class="fg-empty-inline" dir="rtl">'
            "وزنی اعمال نشد (هیچ لایه معتبری برای امتیازدهی وجود نداشت)."
            "</div>"
        )
    ordered_keys = [key for key in ("l1", "l2", "l3", "l4") if key in weights]
    ordered_keys += sorted(key for key in weights if key not in _WEIGHT_LABELS)
    cards: list[str] = []
    for key in ordered_keys:
        label = html.escape(_WEIGHT_LABELS.get(key, key))
        value = html.escape(format_number_fa(weights[key]))
        cards.append(
            '<div class="fg-weight-card">'
            f"<span>{label}</span>"
            f'<span class="fg-weight-value">{value}</span>'
            "</div>"
        )
    return f'<div class="fg-weights-grid" dir="rtl">{"".join(cards)}</div>'


def render_hotspots_table_html(report: AnalysisReport) -> str:
    rows: list[tuple[str, str, str]] = []
    for hotspot in report.layer2.hotspots:
        bbox_text = "(" + "، ".join(format_number_fa(value) for value in hotspot.bbox) + ")"
        rows.append((bbox_text, format_number_fa(hotspot.score), hotspot.method))
    return render_table_html(
        headers=("محدوده (x، y، w، h)", "امتیاز", "روش"),
        rows=rows,
        empty_text="ناحیه مشکوکی ثبت نشد.",
    )


def render_metadata_summary_html(report: AnalysisReport) -> str:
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
                f"نشانه ویرایش: {html.escape(marker)}</span>"
            )
    else:
        chips.append('<span class="fg-chip">نشانه ویرایش: ندارد</span>')
    if layer1.messenger_markers:
        for marker in layer1.messenger_markers:
            chips.append(
                f'<span class="fg-chip fg-chip-warn">'
                f"نشانه پیام‌رسان: {html.escape(marker)}</span>"
            )
    else:
        chips.append('<span class="fg-chip">نشانه پیام‌رسان: ندارد</span>')
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


def render_exif_table_html(report: AnalysisReport) -> str:
    rows = [(key, value) for key, value in sorted(report.layer1.exif.items())]
    return render_table_html(
        headers=("فیلد", "مقدار"),
        rows=rows,
        empty_text="هیچ فیلد EXIF استخراج نشد.",
    )


def render_xmp_table_html(report: AnalysisReport) -> str:
    rows = [(key, value) for key, value in sorted(report.layer1.xmp.items())]
    return render_table_html(
        headers=("فیلد", "مقدار"),
        rows=rows,
        empty_text="هیچ فیلد XMP استخراج نشد.",
    )


def render_timestamp_anomalies_html(report: AnalysisReport) -> str:
    anomalies = report.layer1.timestamp_anomalies
    if not anomalies:
        return ""
    rows = [(anomaly.field, anomaly.value, anomaly.reason_fa) for anomaly in anomalies]
    return render_table_html(
        headers=("فیلد زمان", "مقدار", "توضیح"),
        rows=rows,
    )


def render_duplicates_table_html(report: AnalysisReport) -> str:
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
    report: AnalysisReport, artifacts_dir: Path
) -> Path | None:
    base = Path(artifacts_dir) / report.run_id
    for name in ("document.jpg", "document.png"):
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def resolve_named_artifact(
    report: AnalysisReport, artifacts_dir: Path, filename: str
) -> Path | None:
    candidate = Path(artifacts_dir) / report.run_id / filename
    return candidate if candidate.is_file() else None


def _public_result_for_report(report: AnalysisReport) -> tuple[PublicStatus, str, str]:
    if report.public_result is not None:
        return (
            report.public_result.status,
            report.public_result.message_fa,
            report.public_result.analysis_id,
        )
    if report.decision is Decision.APPROVE:
        status = PublicStatus.NO_SIGNIFICANT_SIGNAL
    else:
        status = PublicStatus.UNDER_REVIEW
    return status, PUBLIC_MESSAGES_FA[status], report.run_id


def render_public_result_card_html(report: AnalysisReport) -> str:
    status, message, analysis_id = _public_result_for_report(report)
    tone = _PUBLIC_STATUS_TONES[status]
    label = html.escape(_PUBLIC_STATUS_LABELS[status])
    message_html = html.escape(message)
    analysis_html = html.escape(analysis_id)
    next_step = html.escape(_PUBLIC_STATUS_NEXT_STEPS[status])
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


def render_internal_result_strip_html(report: AnalysisReport) -> str:
    result = report.internal_result
    if result is None:
        return ""
    coverage = format_number_fa(round(result.evidence_coverage * 100)) + "٪"
    items = [
        ("نتیجهٔ داخلی", _INTERNAL_VERDICT_LABELS[result.verdict]),
        ("اولویت بررسی", _PRIORITY_LABELS[result.priority]),
        ("وضعیت تحلیل", _ANALYSIS_STATUS_LABELS[result.analysis_status]),
        ("پوشش شواهد", coverage),
    ]
    cards = "".join(
        '<div class="fg-internal-item">'
        f'<div class="fg-internal-label">{html.escape(label)}</div>'
        f'<div class="fg-internal-value">{html.escape(value)}</div>'
        "</div>"
        for label, value in items
    )
    footer_chips: list[str] = []
    if result.conflicts:
        footer_chips.append(
            '<span class="fg-chip fg-chip-warn">'
            f"تضاد ثبت‌شده: {format_number_fa(len(result.conflicts))}</span>"
        )
    if result.review_required:
        footer_chips.append('<span class="fg-chip">نیاز به بازبینی انسانی</span>')
    footer = (
        f'<div class="fg-chip-row" dir="rtl">{"".join(footer_chips)}</div>'
        if footer_chips
        else ""
    )
    return f'<div class="fg-internal-strip" dir="rtl">{cards}</div>{footer}'


def render_vlm_review_badges_html(report: AnalysisReport) -> str:
    review = report.vlm_review
    if review is None:
        return ""
    chips = [
        '<span class="fg-chip">ارزیابی VLM-B: '
        f"{html.escape(_REVIEW_ASSESSMENT_LABELS[review.assessment])}</span>"
    ]
    if report.vlm_review_model:
        chips.append(
            f'<span class="fg-chip">مدل VLM-B: {html.escape(report.vlm_review_model)}</span>'
        )
    public_suggestion = _PUBLIC_STATUS_LABELS.get(
        review.recommended_public_action, review.recommended_public_action.value
    )
    priority_suggestion = _PRIORITY_LABELS.get(
        review.recommended_internal_priority,
        review.recommended_internal_priority.value,
    )
    chips.append(
        '<span class="fg-chip">پیشنهاد وضعیت کاربر: '
        f"{html.escape(public_suggestion)}</span>"
    )
    chips.append(
        '<span class="fg-chip">پیشنهاد اولویت: '
        f"{html.escape(priority_suggestion)}</span>"
    )
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


def render_vlm_concerns_html(report: AnalysisReport) -> str:
    review = report.vlm_review
    if review is None:
        return ""
    blocks: list[str] = []
    conflict_items: list[str] = []
    for conflict in review.conflicts:
        if isinstance(conflict, dict):
            description = conflict.get("description_fa") or conflict.get("description") or ""
        else:
            description = str(conflict)
        if str(description).strip():
            conflict_items.append(
                f"<li>{html.escape(humanize_identifiers_fa(str(description)))}</li>"
            )
    if conflict_items:
        blocks.append(
            '<div class="fg-vlm-box" dir="rtl">'
            '<div class="fg-subsection-title">تضادهای ثبت‌شده</div>'
            f'<ul class="fg-plain-list">{"".join(conflict_items)}</ul>'
            "</div>"
        )
    missing_items = [
        f"<li>{html.escape(humanize_identifiers_fa(str(item)))}</li>"
        for item in review.missing_evidence
        if str(item).strip()
    ]
    if missing_items:
        blocks.append(
            '<div class="fg-vlm-box" dir="rtl">'
            '<div class="fg-subsection-title">شواهد ناقص یا نیازمند بررسی</div>'
            f'<ul class="fg-plain-list">{"".join(missing_items)}</ul>'
            "</div>"
        )
    if not blocks:
        return ""
    return f'<div class="fg-concerns-grid">{"".join(blocks)}</div>'


def render_detector_scores_html(report: AnalysisReport) -> str:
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
        label, auxiliary = _DETECTOR_LABELS.get(method, (humanize_identifiers_fa(method), False))
        evidence = evidence_by_source.get(f"pixel_{method}")
        not_applicable = evidence is not None and (
            evidence.status is CheckStatus.NOT_APPLICABLE or not evidence.applicable
        )
        tags: list[str] = []
        if auxiliary:
            tags.append("کمکی")
        if not_applicable:
            tags.append("قابل اجرا نبود")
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


def _source_label(source: str) -> str:
    if source in _SOURCE_LABELS:
        return _SOURCE_LABELS[source]
    if source.startswith("pixel_"):
        method = source.removeprefix("pixel_")
        if method in _DETECTOR_LABELS:
            return _DETECTOR_LABELS[method][0]
    return humanize_identifiers_fa(source)


def render_evidence_summary_html(package: EvidencePackage | None) -> str:
    if package is None:
        return ""
    chips = [
        '<span class="fg-chip">'
        f"پوشش تحلیل: {format_number_fa(round(package.analysis_coverage * 100))}٪</span>"
    ]
    if package.missing_checks:
        labels = "، ".join(
            html.escape(humanize_identifiers_fa(str(item)))
            for item in package.missing_checks
        )
        chips.append(f'<span class="fg-chip fg-chip-warn">بررسی‌های ناقص: {labels}</span>')
    if package.archive_matches:
        chips.append(
            '<span class="fg-chip fg-chip-warn">'
            f"سند مشابه در آرشیو: {format_number_fa(len(package.archive_matches))}</span>"
        )
    return f'<div class="fg-chip-row" dir="rtl">{"".join(chips)}</div>'


def render_evidence_table_html(package: EvidencePackage | None) -> str:
    if package is None or not package.classical_evidence:
        return (
            '<div class="fg-empty-inline" dir="rtl">'
            "شاهد ساخت‌یافته‌ای در بستهٔ شواهد ثبت نشده است."
            "</div>"
        )
    rows = [
        (
            _source_label(item.source),
            _CHECK_STATUS_LABELS.get(item.status, item.status.value),
            severity_label(item.severity),
            humanize_identifiers_fa(item.summary_fa),
        )
        for item in package.classical_evidence
    ]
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


def _format_money_value(value: Decimal | None) -> str:
    if value is None:
        return "—"
    return format_money_fa(value, unit="").strip()


def render_document_facts_html(report: AnalysisReport) -> str:
    extraction = report.layer3.extraction
    if extraction is None:
        return ""
    payable = extraction.payable_total or extraction.declared_total
    issue_date = (
        format_number_fa(extraction.issue_date_raw)
        if extraction.issue_date_raw
        else "—"
    )
    facts = [
        ("نوع سند", _DOCUMENT_TYPE_LABELS.get(extraction.document_type, "نامشخص")),
        ("تاریخ سند", issue_date),
        ("شمارهٔ فاکتور", extraction.invoice_number or "—"),
        ("مبلغ قابل پرداخت", _format_money_value(payable)),
        ("جمع اقلام", _format_money_value(extraction.subtotal)),
        ("تعداد اقلام", format_number_fa(len(extraction.items))),
    ]
    cards = "".join(
        '<div class="fg-fact-item">'
        f'<div class="fg-internal-label">{html.escape(label)}</div>'
        f'<div class="fg-internal-value">{html.escape(str(value))}</div>'
        "</div>"
        for label, value in facts
    )
    return f'<div class="fg-facts-grid" dir="rtl">{cards}</div>'


def render_items_table_html(report: AnalysisReport) -> str:
    extraction = report.layer3.extraction
    if extraction is None or not extraction.items:
        return render_table_html(
            headers=("شرح", "تعداد", "قیمت واحد", "جمع ردیف", "سهم بیمه‌گر", "سهم بیمار"),
            rows=[],
            empty_text="قلمی استخراج نشد.",
        )
    rows = [
        (
            humanize_identifiers_fa(item.description),
            format_number_fa(item.quantity) if item.quantity is not None else "—",

            _format_money_value(item.unit_price),
            _format_money_value(item.line_total),
            _format_money_value(item.insurance_share),
            _format_money_value(item.patient_share),
        )
        for item in extraction.items
    ]
    return render_table_html(
        headers=("شرح", "تعداد", "قیمت واحد", "جمع ردیف", "سهم بیمه‌گر", "سهم بیمار"),
        rows=rows,
    )


def render_audit_checks_table_html(report: AnalysisReport) -> str:
    checks = report.evidence_package.audit_checks if report.evidence_package else (
        report.layer4.audit_checks
    )
    rows = [
        (
            humanize_identifiers_fa(check.check_name),
            "قبول"
            if check.status is CheckStatus.PASSED
            else _CHECK_STATUS_LABELS.get(check.status, check.status.value),
            format_number_fa(check.actual_value) if check.actual_value is not None else "—",
            format_number_fa(check.expected_value) if check.expected_value is not None else "—",
            format_number_fa(check.difference) if check.difference is not None else "—",
            format_number_fa(check.tolerance) if check.tolerance is not None else "—",
        )
        for check in checks
    ]
    return render_table_html(
        headers=("بررسی", "نتیجه", "مقدار سند", "مقدار مورد انتظار", "اختلاف", "تحمل"),
        rows=rows,
        empty_text="ممیزی عددی ثبت نشد.",
    )


def _humanize_summary_text(report: AnalysisReport, text: str) -> str:
    rendered = humanize_identifiers_fa(text)
    for finding in sorted(report.findings, key=lambda item: len(item.code), reverse=True):
        rendered = rendered.replace(finding.code, finding.title_fa)
    return rendered


def _render_customer_result_preview(
    report: AnalysisReport,
    settings: Settings,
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
        "گزارش کارشناسی در تب «بررسی کارشناس» و جزئیات فنی در تب «جزئیات فنی و لاگ‌ها» ثبت شده است."
    )


def render_customer_tab(settings: Settings) -> None:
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
    claim_total_input = ""
    claim_date_input = ""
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

            with st.expander("اطلاعات ادعای بیمه‌گذار (اختیاری)", expanded=False):
                claim_total_input = st.text_input(
                    "مبلغ ادعاشده توسط بیمه‌گذار",
                    key="claim_total_input",
                    placeholder="مثلاً ۲۵۰٬۰۰۰ ریال",
                    on_change=_clear_on_input_change,
                )
                claim_date_input = st.text_input(
                    "تاریخ حادثه/ادعا",
                    key="claim_date_input",
                    placeholder="مثلاً ۱۴۰۵/۰۹/۲۶",
                    on_change=_clear_on_input_change,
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
                declared_total=parse_claim_total(claim_total_input),
                declared_date=normalize_claim_date(claim_date_input),
            )
            with st.spinner("در حال بررسی فاکتور..."):
                new_report = run_analysis(request, settings=settings)
        except (UnreadableImageError, FileNotFoundError, ValueError) as exc:
            clear_stored_report()
            logger.exception("analysis failed: %s", exc)
            st.error(f"تحلیل انجام نشد: {exc}")
            st.caption(f"جزئیات فنی در فایل لاگ ثبت شد: {log_file_path(settings)}")
        except Exception as exc:
            clear_stored_report()
            logger.exception("unexpected analysis error: %s", exc)
            st.error(f"خطای غیرمنتظره در تحلیل: {exc}")
            st.caption(f"جزئیات فنی در فایل لاگ ثبت شد: {log_file_path(settings)}")
        else:
            st.session_state[STATE_REPORT] = new_report

    stored = st.session_state.get(STATE_REPORT)
    with side_col:
        if isinstance(stored, AnalysisReport):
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
                "<span>دکمهٔ «بررسی فاکتور» را بزنید.</span></div>"
                '<div class="fg-flow-step"><span class="fg-step-num">۳</span>'
                "<span>وضعیت درخواست و کد پیگیری همین‌جا نمایش داده می‌شود.</span></div>"
                "</div>",
                unsafe_allow_html=True,
            )


def render_review_tab(settings: Settings) -> None:
    stored = st.session_state.get(STATE_REPORT)
    if not isinstance(stored, AnalysisReport):
        st.markdown(
            render_empty_state_html(
                icon="📋",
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
    internal_html = render_internal_result_strip_html(report)
    if internal_html:
        st.markdown(internal_html, unsafe_allow_html=True)
    badges_html = render_vlm_review_badges_html(report)
    if badges_html:
        st.markdown(badges_html, unsafe_allow_html=True)

    summary_col, visual_col = st.columns([1.65, 0.75], gap="large")
    with summary_col:
        st.markdown(
            '<div class="fg-section-title">خلاصهٔ تحلیل</div>',
            unsafe_allow_html=True,
        )
        raw_summary = (
            report.vlm_review.summary_fa
            if report.vlm_review is not None
            else report.plain_report_fa
        )
        summary_text = _humanize_summary_text(report, raw_summary)
        st.markdown(
            f'<div class="fg-report" dir="rtl">{html.escape(summary_text)}</div>',
            unsafe_allow_html=True,
        )
        concerns_html = render_vlm_concerns_html(report)
        if concerns_html:
            st.markdown(concerns_html, unsafe_allow_html=True)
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

    facts_html = render_document_facts_html(report)
    if facts_html:
        st.markdown(
            '<div class="fg-section-title">اطلاعات کلیدی سند</div>',
            unsafe_allow_html=True,
        )
        st.markdown(facts_html, unsafe_allow_html=True)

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
            '<div class="fg-empty-inline fg-empty-ok" dir="rtl">'
            "یافتهٔ مشکوکی ثبت نشد."
            "</div>",
            unsafe_allow_html=True,
        )

    pair_path, contact_sheet_path = resolve_typography_artifact_paths(
        report, settings.artifacts_dir
    )
    if pair_path is not None or contact_sheet_path is not None:
        with st.expander(
            "شواهد تایپوگرافی نام (نوار A = نام، نوارهای B/C = خطوط مرجع)",
            expanded=False,
        ):
            if pair_path is not None:
                st.image(
                    str(pair_path),
                    caption="نوار A: مقدار نام — نوارهای B/C: متن‌های مرجع همان سند",
                    width="stretch",
                )
            if contact_sheet_path is not None:
                st.image(
                    str(contact_sheet_path),
                    caption="کانتکت‌شیت خطوط شماره‌گذاری‌شده",
                    width="stretch",
                )


def render_log_expander(settings: Settings) -> None:
    path = log_file_path(settings)
    with st.expander("لاگ سیستم", expanded=False):
        st.caption(f"فایل لاگ: {path}")
        tail = read_log_tail(path)
        if tail:
            st.code(tail, language="text")
        else:
            st.caption("هنوز رویدادی در لاگ ثبت نشده است.")


def render_technical_tab(settings: Settings) -> None:
    stored = st.session_state.get(STATE_REPORT)
    if not isinstance(stored, AnalysisReport):
        st.markdown(render_mode_notice_html(settings), unsafe_allow_html=True)
        st.markdown(
            render_empty_state_html(
                icon="🔬",
                title="هنوز تحلیلی انجام نشده است",
                text=(
                    "پس از بررسی سند، جدول لایه‌ها، متادیتا، شواهد تحلیل‌گرها، "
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

    st.markdown(render_mode_notice_html(settings), unsafe_allow_html=True)
    st.markdown(
        '<div class="fg-section-title">خط لوله تحلیل (از کیفیت تصویر تا VLM-B)</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_pipeline_overview_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">امتیاز تحلیل‌گرهای پیکسلی</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_detector_scores_html(report), unsafe_allow_html=True)

    weights_col, heatmap_col = st.columns([1.0, 1.15], gap="large")
    with weights_col:
        st.markdown(
            '<div class="fg-section-title">وزن‌های استفاده‌شده</div>',
            unsafe_allow_html=True,
        )
        st.markdown(render_weights_html(report), unsafe_allow_html=True)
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

    with st.expander("فهرست شواهد تحلیل‌گرها", expanded=False):
        st.markdown(
            render_evidence_summary_html(report.evidence_package),
            unsafe_allow_html=True,
        )
        st.markdown(
            render_evidence_table_html(report.evidence_package),
            unsafe_allow_html=True,
        )
    if report.layer3.extraction is not None or report.layer4.audit_checks:
        with st.expander("جزئیات استخراج و ممیزی", expanded=False):
            st.markdown(
                '<div class="fg-subsection-title">اقلام استخراج‌شده</div>',
                unsafe_allow_html=True,
            )
            st.markdown(render_items_table_html(report), unsafe_allow_html=True)
            st.markdown(
                '<div class="fg-subsection-title">ممیزی‌های عددی</div>',
                unsafe_allow_html=True,
            )
            st.markdown(render_audit_checks_table_html(report), unsafe_allow_html=True)

    st.markdown(
        '<div class="fg-section-title">متادیتا (EXIF / XMP)</div>',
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

    mask_path = resolve_named_artifact(report, artifacts_dir, "doctamper_mask.png")
    if mask_path is not None:
        with st.expander("ماسک کاندید DocTamper/DTD", expanded=False):
            st.image(
                str(mask_path),
                caption="نواحی سفید: کاندید دست‌کاری از مدل کمکی DTD",
                width="stretch",
            )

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
    for api_key in settings.vlm_api_keys():
        register_secret(api_key)
    connection_a = settings.vlm_connection("a")
    connection_b = settings.vlm_connection("b")
    logger.info(
        "dashboard start mock=%s model_a=%s model_b=%s base_url_set=%s api_key_set=%s log_file=%s",
        settings.vlm_mock_mode,
        connection_a.model or "-",
        connection_b.model or "-",
        bool(connection_a.base_url.strip() or connection_b.base_url.strip()),
        bool(connection_a.api_key or connection_b.api_key),
        log_path,
    )
    inject_global_styles()
    render_header()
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
