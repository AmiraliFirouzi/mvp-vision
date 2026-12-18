"""Streamlit dashboard entry point for the insurance invoice fraud MVP."""

from __future__ import annotations

import html
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import streamlit as st

from fraudguard.archive import ArchiveError, PhashArchive
from fraudguard.config import Settings, missing_vlm_fields
from fraudguard.imaging import UnreadableImageError
from fraudguard.logs import LOG_FILE_NAME, configure_logging, read_log_tail, register_secret
from fraudguard.persian import format_money_fa, parse_money, to_persian_digits
from fraudguard.pipeline import run_analysis
from fraudguard.report import finding_location_fa, humanize_identifiers_fa
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisRequest,
    ArchiveEntry,
    Decision,
    Finding,
    Layer1Report,
    LayerStatus,
    MetadataState,
    RiskLevel,
    Severity,
)

logger = logging.getLogger("fraudguard.app")

APP_TITLE = "سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه"
DECISION_SUPPORT_LABEL = "ابزار کمک‌تصمیم"
APP_TAGLINE = (
    "ترکیب شواهد قطعی، جرم‌شناسی تصویر و تحلیل معنایی؛ خروجی فقط پیشنهاد است "
    "و تصمیم نهایی با بازبین انسانی است."
)
VAZIRMATN_CDN = (
    "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
)
TAB_EXPERT = "کارشناس"
TAB_LAB = "آزمایشگاه"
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
    3: "استخراج VLM",
    4: "ممیزی ریاضی/تاریخ",
}
_WEIGHT_LABELS: dict[str, str] = {
    "l1": "متادیتا",
    "l2": "تحلیل پیکسلی",
    "l3": "استخراج VLM",
    "l4": "ممیزی ریاضی/تاریخ",
}
_STATUS_LABELS: dict[LayerStatus, str] = {
    LayerStatus.OK: "موفق",
    LayerStatus.WARNING: "هشدار",
    LayerStatus.ERROR: "خطا",
    LayerStatus.SKIPPED: "ردشده",
}

_CSS_BODY = """
:root {
    --fg-bg: #070d1a;
    --fg-surface: rgba(17, 28, 51, 0.86);
    --fg-border: rgba(148, 163, 184, 0.18);
    --fg-text: #e2e8f0;
    --fg-muted: #94a3b8;
    --fg-accent: #38bdf8;
    --fg-accent-2: #818cf8;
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
        radial-gradient(1100px 520px at 88% -12%, rgba(56, 189, 248, 0.16), transparent 62%),
        radial-gradient(900px 460px at 8% -4%, rgba(129, 140, 248, 0.14), transparent 58%),
        var(--fg-bg);
    color: var(--fg-text);
}

[data-testid="stHeader"] {
    background: transparent;
}

.block-container {
    max-width: 1280px;
    padding-top: 1.4rem;
    padding-bottom: 3rem;
}

.fg-hero {
    position: relative;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 1.25rem;
    border: 1px solid var(--fg-border);
    border-radius: 22px;
    padding: 1.5rem 1.75rem;
    margin-bottom: 1.1rem;
    background:
        radial-gradient(520px 220px at 88% 0%, rgba(56, 189, 248, 0.2), transparent 70%),
        linear-gradient(135deg, #101c37 0%, #0b1428 55%, #141b3d 100%);
    box-shadow: 0 22px 50px rgba(2, 6, 23, 0.45);
    overflow: hidden;
}

.fg-hero-main {
    max-width: 720px;
}

.fg-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.2rem 0.7rem;
    border-radius: 999px;
    border: 1px solid rgba(56, 189, 248, 0.55);
    background: rgba(56, 189, 248, 0.12);
    color: #7dd3fc;
    font-size: 0.78rem;
    font-weight: 700;
    margin-bottom: 0.65rem;
}

.fg-badge::before {
    content: "";
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #38bdf8;
    box-shadow: 0 0 12px #38bdf8;
}

.fg-hero h1 {
    font-size: clamp(1.35rem, 2.2vw, 1.8rem);
    line-height: 1.6;
    margin: 0 0 0.4rem 0;
    color: #f8fafc;
    font-weight: 800;
}

.fg-hero p {
    margin: 0;
    color: #cbd5e1;
    font-size: 0.93rem;
    line-height: 1.9;
}

.fg-hero-side {
    display: grid;
    gap: 0.5rem;
    min-width: 240px;
}

.fg-hero-chip {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    padding: 0.5rem 0.8rem;
    border-radius: 12px;
    border: 1px solid var(--fg-border);
    background: rgba(8, 15, 30, 0.55);
    color: #dbeafe;
    font-size: 0.8rem;
    line-height: 1.7;
}

.fg-chip-icon {
    width: 22px;
    height: 22px;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 8px;
    background: rgba(56, 189, 248, 0.16);
    color: #7dd3fc;
    font-weight: 700;
    font-size: 0.78rem;
}

.stTabs [data-baseweb="tab-list"] {
    direction: rtl;
    gap: 0.4rem;
    width: fit-content;
    padding: 0.35rem;
    border-radius: 14px;
    border: 1px solid var(--fg-border);
    background: rgba(11, 20, 38, 0.75);
    margin-bottom: 0.5rem;
}

.stTabs [data-baseweb="tab"] {
    height: auto;
    padding: 0.5rem 1.35rem;
    border-radius: 10px;
    color: var(--fg-muted);
    font-weight: 700;
    background: transparent;
}

.stTabs [aria-selected="true"] {
    color: #f8fafc !important;
    background: linear-gradient(135deg, rgba(56, 189, 248, 0.26), rgba(129, 140, 248, 0.26));
    box-shadow: inset 0 0 0 1px rgba(56, 189, 248, 0.35);
}

.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {
    display: none;
}

[data-testid="stVerticalBlockBorderWrapper"] {
    border: 1px solid var(--fg-border) !important;
    border-radius: 20px !important;
    background: linear-gradient(180deg, rgba(17, 28, 51, 0.9), rgba(10, 18, 35, 0.92)) !important;
    box-shadow: 0 18px 42px rgba(2, 6, 23, 0.3);
}

[data-testid="stFileUploaderDropzone"] {
    border: 1px dashed rgba(56, 189, 248, 0.4);
    border-radius: 14px;
    background: rgba(8, 15, 30, 0.55);
}

.stButton > button[kind="primary"],
.stButton > button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #0ea5e9, #6366f1);
    border: none;
    border-radius: 12px;
    color: #ffffff;
    font-weight: 800;
    padding: 0.55rem 1.2rem;
    box-shadow: 0 14px 30px rgba(14, 165, 233, 0.28);
}

.stButton > button[kind="primary"]:hover,
.stButton > button[data-testid="stBaseButton-primary"]:hover {
    filter: brightness(1.07);
    transform: translateY(-1px);
    box-shadow: 0 18px 36px rgba(99, 102, 241, 0.34);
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
    padding: 0.4rem 0.85rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(8, 15, 30, 0.45);
}

[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {
    border-color: rgba(56, 189, 248, 0.7);
    background: rgba(56, 189, 248, 0.14);
}

[data-testid="stImage"] img {
    border-radius: 14px;
    border: 1px solid var(--fg-border);
}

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
    font-size: 1.02rem;
    font-weight: 800;
    color: #f1f5f9;
    margin: 1.35rem 0 0.65rem 0;
}

.fg-section-title::before {
    content: "";
    width: 4px;
    height: 1.05rem;
    border-radius: 999px;
    background: linear-gradient(180deg, #38bdf8, #818cf8);
}

.fg-subsection-title {
    font-size: 0.85rem;
    font-weight: 700;
    color: var(--fg-muted);
    margin: 0.8rem 0 0.4rem 0;
}

.fg-empty {
    border: 1px dashed rgba(148, 163, 184, 0.3);
    border-radius: 20px;
    padding: 2rem 1.5rem;
    text-align: center;
    background: rgba(11, 20, 38, 0.5);
    margin-top: 1rem;
}

.fg-empty-icon {
    width: 52px;
    height: 52px;
    margin: 0 auto 0.75rem auto;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.6rem;
    border-radius: 16px;
    background: rgba(56, 189, 248, 0.12);
    border: 1px solid rgba(56, 189, 248, 0.3);
}

.fg-empty-title {
    font-weight: 800;
    color: #f8fafc;
    margin-bottom: 0.35rem;
}

.fg-empty-text {
    color: var(--fg-muted);
    font-size: 0.9rem;
    line-height: 1.9;
    max-width: 640px;
    margin: 0 auto;
}

.fg-empty-inline {
    border: 1px dashed rgba(148, 163, 184, 0.25);
    border-radius: 12px;
    padding: 0.85rem 1rem;
    color: var(--fg-muted);
    font-size: 0.88rem;
    background: rgba(11, 20, 38, 0.45);
}

.fg-empty-ok {
    border-color: rgba(34, 197, 94, 0.35);
    color: #86efac;
    background: rgba(34, 197, 94, 0.08);
}

.fg-result-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin: 0.85rem 0 0.7rem 0;
}

.fg-mini-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.28rem 0.7rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(15, 23, 42, 0.65);
    color: #cbd5e1;
    font-size: 0.78rem;
    max-width: 100%;
    overflow-wrap: anywhere;
}

.fg-mini-chip b {
    color: #f8fafc;
}

.fg-mini-chip-accent {
    border-color: rgba(56, 189, 248, 0.5);
    background: rgba(56, 189, 248, 0.12);
    color: #7dd3fc;
    font-weight: 700;
}

.fg-card {
    position: relative;
    border: 1px solid var(--fg-border);
    border-radius: 20px;
    padding: 1.3rem 1.5rem;
    margin: 0.6rem 0 0.9rem 0;
    background: linear-gradient(135deg, rgba(17, 28, 51, 0.95), rgba(10, 18, 35, 0.95));
    box-shadow: 0 20px 46px rgba(2, 6, 23, 0.38);
    overflow: hidden;
}

.fg-card::before {
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 4px;
    background: var(--fg-accent, #38bdf8);
}

.fg-result-card {
    display: grid;
    grid-template-columns: 1.45fr 1fr;
    gap: 1.4rem;
    align-items: center;
}

.fg-card-label {
    color: var(--fg-muted);
    font-size: 0.82rem;
    letter-spacing: 0.02em;
}

.fg-decision {
    font-size: clamp(1.55rem, 2.4vw, 2rem);
    font-weight: 900;
    line-height: 1.5;
    margin: 0.1rem 0 0.6rem 0;
    color: var(--fg-accent, #e2e8f0);
}

.fg-decision-approve { --fg-accent: #22c55e; --fg-accent-soft: rgba(34, 197, 94, 0.14); }
.fg-decision-review { --fg-accent: #f59e0b; --fg-accent-soft: rgba(245, 158, 11, 0.14); }
.fg-decision-reject { --fg-accent: #fb7185; --fg-accent-soft: rgba(251, 113, 133, 0.14); }
.fg-decision-inspect { --fg-accent: #c084fc; --fg-accent-soft: rgba(192, 132, 252, 0.14); }

.fg-pill-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
}

.fg-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.28rem 0.7rem;
    border-radius: 999px;
    border: 1px solid var(--fg-border);
    background: rgba(15, 23, 42, 0.6);
    color: #e2e8f0;
    font-size: 0.8rem;
}

.fg-risk-low { border-color: rgba(34, 197, 94, 0.45); color: #86efac; }
.fg-risk-medium { border-color: rgba(245, 158, 11, 0.45); color: #fcd34d; }
.fg-risk-high { border-color: rgba(251, 113, 133, 0.45); color: #fda4af; }
.fg-risk-critical { border-color: rgba(192, 132, 252, 0.5); color: #d8b4fe; }

.fg-score-box {
    border-radius: 16px;
    border: 1px solid var(--fg-border);
    background: var(--fg-accent-soft, rgba(56, 189, 248, 0.12));
    padding: 0.9rem 1.1rem;
    text-align: center;
}

.fg-score-label {
    color: var(--fg-muted);
    font-size: 0.78rem;
}

.fg-score-value {
    font-size: 2.2rem;
    font-weight: 900;
    color: #f8fafc;
    line-height: 1.35;
}

.fg-score-value span {
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--fg-muted);
}

.fg-score-track {
    height: 8px;
    border-radius: 999px;
    background: rgba(148, 163, 184, 0.18);
    overflow: hidden;
    margin-top: 0.35rem;
}

.fg-score-fill {
    height: 100%;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--fg-accent, #38bdf8), #38bdf8);
}

.fg-card-note {
    grid-column: 1 / -1;
    color: var(--fg-muted);
    font-size: 0.78rem;
    margin-top: 0.1rem;
}

.fg-stats-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.75rem;
    margin: 0.2rem 0 0.4rem 0;
}

.fg-stat {
    border: 1px solid var(--fg-border);
    border-radius: 14px;
    padding: 0.75rem 0.95rem;
    background: rgba(15, 23, 42, 0.55);
}

.fg-stat-label {
    color: var(--fg-muted);
    font-size: 0.75rem;
    margin-bottom: 0.2rem;
}

.fg-stat-value {
    font-size: 1.02rem;
    font-weight: 800;
    color: #f8fafc;
    line-height: 1.6;
    overflow-wrap: anywhere;
}

.fg-stat-hint {
    color: var(--fg-muted);
    font-size: 0.72rem;
    margin-top: 0.15rem;
}

.fg-report {
    background: rgba(8, 15, 30, 0.72);
    border: 1px solid var(--fg-border);
    border-right: 3px solid rgba(56, 189, 248, 0.6);
    border-radius: 14px;
    padding: 1rem 1.2rem;
    white-space: pre-wrap;
    line-height: 2.05;
    font-size: 0.92rem;
    color: #e2e8f0;
}

.fg-finding {
    border: 1px solid var(--fg-border);
    border-right: 5px solid #38bdf8;
    border-radius: 14px;
    padding: 0.75rem 1rem;
    margin-bottom: 0.6rem;
    background: rgba(15, 23, 42, 0.6);
}

.fg-sev-info { border-right-color: #38bdf8; }
.fg-sev-low { border-right-color: #22c55e; }
.fg-sev-medium { border-right-color: #f59e0b; }
.fg-sev-high { border-right-color: #fb7185; }
.fg-sev-critical { border-right-color: #ef4444; background: rgba(127, 29, 29, 0.28); }

.fg-finding-meta {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0.5rem;
    color: var(--fg-muted);
    font-size: 0.76rem;
    margin-bottom: 0.3rem;
}

.fg-finding-code {
    font-family: Consolas, "Courier New", monospace !important;
    direction: ltr;
    unicode-bidi: embed;
    color: #7dd3fc;
}

.fg-finding-title {
    font-weight: 800;
    color: #f8fafc;
    margin-bottom: 0.2rem;
    line-height: 1.8;
}

.fg-finding-detail {
    color: #cbd5e1;
    font-size: 0.87rem;
    line-height: 1.95;
}

.fg-finding-location {
    color: #94a3b8;
    font-size: 0.8rem;
    line-height: 1.8;
    margin-top: 0.25rem;
}

.fg-table-wrap {
    border: 1px solid var(--fg-border);
    border-radius: 14px;
    overflow-x: auto;
    background: rgba(8, 15, 30, 0.55);
    margin-bottom: 0.35rem;
}

.fg-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
}

.fg-table th {
    text-align: right;
    padding: 0.6rem 0.8rem;
    color: #cbd5e1;
    font-weight: 700;
    background: rgba(30, 41, 59, 0.55);
    border-bottom: 1px solid var(--fg-border);
    white-space: nowrap;
}

.fg-table td {
    padding: 0.55rem 0.8rem;
    color: #e2e8f0;
    border-bottom: 1px solid rgba(148, 163, 184, 0.1);
    vertical-align: top;
    overflow-wrap: anywhere;
}

.fg-table tr:last-child td {
    border-bottom: none;
}

.fg-status {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.15rem 0.55rem;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 700;
    border: 1px solid var(--fg-border);
}

.fg-status-ok {
    color: #86efac;
    border-color: rgba(34, 197, 94, 0.4);
    background: rgba(34, 197, 94, 0.1);
}

.fg-status-warning {
    color: #fcd34d;
    border-color: rgba(245, 158, 11, 0.4);
    background: rgba(245, 158, 11, 0.1);
}

.fg-status-error {
    color: #fda4af;
    border-color: rgba(244, 63, 94, 0.45);
    background: rgba(244, 63, 94, 0.12);
}

.fg-status-skipped {
    color: #cbd5e1;
    border-color: rgba(148, 163, 184, 0.35);
    background: rgba(148, 163, 184, 0.1);
}

.fg-weights-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem;
    margin-bottom: 0.4rem;
}

.fg-weight-card {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    padding: 0.6rem 0.8rem;
    border-radius: 12px;
    border: 1px solid var(--fg-border);
    background: rgba(15, 23, 42, 0.55);
    font-size: 0.82rem;
    color: #cbd5e1;
}

.fg-weight-value {
    font-weight: 800;
    color: #7dd3fc;
    font-size: 0.92rem;
}

.fg-chip-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin-bottom: 0.6rem;
}

.fg-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.25rem 0.65rem;
    border-radius: 10px;
    border: 1px solid var(--fg-border);
    background: rgba(15, 23, 42, 0.55);
    color: #cbd5e1;
    font-size: 0.78rem;
}

.fg-chip-warn {
    border-color: rgba(245, 158, 11, 0.45);
    color: #fcd34d;
    background: rgba(245, 158, 11, 0.08);
}

.fg-chip-ok {
    border-color: rgba(34, 197, 94, 0.4);
    color: #86efac;
    background: rgba(34, 197, 94, 0.08);
}

.fg-mode-note {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    padding: 0.55rem 0.85rem;
    margin-bottom: 0.85rem;
    border: 1px solid var(--fg-border);
    border-radius: 12px;
    background: rgba(8, 15, 30, 0.55);
    color: #cbd5e1;
    font-size: 0.82rem;
    line-height: 1.8;
}

.fg-mode-note b {
    color: #f8fafc;
}

.fg-mode-warn {
    border-color: rgba(245, 158, 11, 0.45);
    background: rgba(245, 158, 11, 0.08);
    color: #fcd34d;
}

.fg-mode-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex: 0 0 auto;
    background: #22c55e;
    box-shadow: 0 0 10px rgba(34, 197, 94, 0.7);
}

.fg-mode-warn .fg-mode-dot {
    background: #f59e0b;
    box-shadow: 0 0 10px rgba(245, 158, 11, 0.7);
}

@media (max-width: 900px) {
    .fg-result-card { grid-template-columns: 1fr; }
    .fg-stats-grid { grid-template-columns: 1fr; }
    .fg-weights-grid { grid-template-columns: 1fr; }
    .fg-hero-side { width: 100%; }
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
        '<div class="fg-hero-side">'
        '<div class="fg-hero-chip"><span class="fg-chip-icon">✦</span>'
        "پنج لایه شواهد: کیفیت، متادیتا، پیکسل، VLM و ممیزی</div>"
        '<div class="fg-hero-chip"><span class="fg-chip-icon">✓</span>'
        "محاسبات مالی و تاریخ فقط با پایتون و Decimal</div>"
        '<div class="fg-hero-chip"><span class="fg-chip-icon">⚖</span>'
        "خروجی پیشنهادی؛ تصمیم نهایی با بازبین انسانی</div>"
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
        f"حالت واقعی فعال است؛ مدل VLM-A (استخراج/تایپوگرافی): <b>{model_a}</b>، "
        f"مدل VLM-B (تحلیل نهایی): <b>{model_b}</b> "
        "(کلید API از .env خوانده می‌شود و نمایش داده نمی‌شود)."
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


def render_report(report: AnalysisReport, *, artifacts_dir: Path) -> None:
    st.markdown(render_result_bar_html(report), unsafe_allow_html=True)
    st.markdown(render_decision_card_html(report), unsafe_allow_html=True)
    st.markdown(render_stat_tiles_html(report), unsafe_allow_html=True)

    summary_col, visual_col = st.columns([1.3, 1.0], gap="large")
    with summary_col:
        st.markdown('<div class="fg-section-title">خلاصه فارسی</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="fg-report" dir="rtl">{html.escape(report.plain_report_fa)}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="fg-section-title">دلایل و یافته‌ها</div>', unsafe_allow_html=True
        )
        if report.findings:
            for finding in report.findings:
                st.markdown(render_finding_card_html(finding), unsafe_allow_html=True)
        else:
            st.markdown(
                '<div class="fg-empty-inline fg-empty-ok" dir="rtl">'
                "یافته مشکوکی ثبت نشد."
                "</div>",
                unsafe_allow_html=True,
            )
    with visual_col:
        st.markdown(
            '<div class="fg-section-title">نواحی مشکوک (overlay)</div>',
            unsafe_allow_html=True,
        )
        overlay_path = resolve_overlay_path(report, artifacts_dir)
        if overlay_path is not None:
            st.image(
                str(overlay_path),
                caption="کادر قرمز: نواحی مشکوک به دست‌کاری پیکسلی",
                width="stretch",
            )
        else:
            st.info("تصویر overlay در دسترس نیست (تحلیل پیکسلی انجام نشد).")

    pair_path, contact_sheet_path = resolve_typography_artifact_paths(
        report, artifacts_dir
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
                    caption="کانتکت‌شیت خطوط شماره‌گذاری‌شده (L1، L2، ...)",
                    width="stretch",
                )


def render_expert_tab(settings: Settings) -> None:
    with st.container(border=True):
        st.markdown(
            '<div class="fg-panel-title">تحلیل فاکتور جدید</div>', unsafe_allow_html=True
        )
        connection_a = settings.vlm_connection("a")
        connection_b = settings.vlm_connection("b")
        mode_caption = (
            "تحلیل با VLM شبیه‌سازی‌شده (بدون شبکه) اجرا می‌شود."
            if settings.vlm_mock_mode
            else (
                "تحلیل با VLM واقعی اجرا می‌شود "
                f"(VLM-A: {connection_a.model or 'تنظیم‌نشده'}، "
                f"VLM-B: {connection_b.model or 'تنظیم‌نشده'})."
            )
        )
        st.caption(
            "فایل JPEG یا PNG بارگذاری کنید یا یک نمونه دمو انتخاب کنید. " + mode_caption
        )
        source = st.radio(
            "منبع فاکتور",
            (SOURCE_UPLOAD, SOURCE_SAMPLE),
            horizontal=True,
            key="source_mode",
            on_change=_clear_on_input_change,
        )

        uploaded_bytes: bytes | None = None
        sample_path: Path | None = None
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

        with st.expander("تطبیق با ادعای ثبت‌شده کاربر (اختیاری)", expanded=False):
            st.caption(
                "اگر خالی بماند فقط خود سند تحلیل می‌شود؛ در صورت پر شدن، مغایرت مبلغ "
                "و تاریخ ادعا با سند در لایه ۴ بررسی می‌شود."
            )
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
            "تحلیل فاکتور",
            type="primary",
            key="analyze_button",
            disabled=not has_source,
            width="stretch",
        )
        if not has_source:
            st.caption(
                "برای فعال شدن دکمه تحلیل، ابتدا فایل را بارگذاری کنید یا نمونه را انتخاب کنید."
            )

    if analyze_clicked and has_source:
        try:
            request = build_request(
                uploaded_bytes=uploaded_bytes,
                sample_path=sample_path,
                declared_total=parse_claim_total(claim_total_input),
                declared_date=normalize_claim_date(claim_date_input),
            )
            with st.spinner("در حال تحلیل فاکتور..."):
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
    if isinstance(stored, AnalysisReport):
        render_report(stored, artifacts_dir=settings.artifacts_dir)
    else:
        st.markdown(
            render_empty_state_html(
                icon="🧾",
                title="آماده تحلیل فاکتور",
                text=(
                    "فاکتور را بارگذاری کنید یا از نمونه‌های دمو انتخاب کنید؛ نتیجه شامل "
                    "تصمیم پیشنهادی، امتیاز ریسک، خلاصه فارسی، یافته‌های اصلی و نقشه "
                    "نواحی مشکوک است."
                ),
            ),
            unsafe_allow_html=True,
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


def render_lab_tab(settings: Settings) -> None:
    stored = st.session_state.get(STATE_REPORT)
    if not isinstance(stored, AnalysisReport):
        st.markdown(
            render_empty_state_html(
                icon="🔬",
                title="هنوز تحلیلی انجام نشده است",
                text=(
                    "برای مشاهده JSON خام، جدول EXIF، نقشه حرارتی، hotspotها، وزن‌ها و "
                    "سوابق آرشیو، ابتدا از تب «کارشناس» یک فاکتور را تحلیل کنید."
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
        '<div class="fg-section-title">خط لوله تحلیل و زمان لایه‌ها</div>',
        unsafe_allow_html=True,
    )
    st.markdown(render_layers_table_html(report), unsafe_allow_html=True)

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
            st.info("تصویر heatmap در دسترس نیست (تحلیل پیکسلی انجام نشد).")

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
    st.markdown(render_mode_notice_html(settings), unsafe_allow_html=True)
    expert_tab, lab_tab = st.tabs([TAB_EXPERT, TAB_LAB])
    with expert_tab:
        render_expert_tab(settings)
    with lab_tab:
        render_lab_tab(settings)


if __name__ == "__main__":
    main()
