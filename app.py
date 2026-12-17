"""Streamlit dashboard entry point for the insurance invoice fraud MVP."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import streamlit as st

from fraudguard.archive import ArchiveError, PhashArchive
from fraudguard.config import Settings
from fraudguard.imaging import UnreadableImageError
from fraudguard.persian import format_money_fa, to_persian_digits
from fraudguard.pipeline import run_analysis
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
STATE_ARTIFACTS_DIR = "fg_artifacts_dir"
PROVIDER_GEMINI = "Gemini"
PROVIDER_GROQ = "Groq"
PROVIDER_CUSTOM = "سفارشی"
PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    PROVIDER_GEMINI: {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-4-hydrogen",
    },
    PROVIDER_GROQ: {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "qwen/qwen3.8-27b",
    },
    PROVIDER_CUSTOM: {"base_url": "", "model": ""},
}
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

[data-testid="stAppViewContainer"], [data-testid="stSidebar"] {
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

[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0b1426 0%, #081020 100%);
    border-left: 1px solid var(--fg-border);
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

[data-testid="stSidebar"] [data-testid="stExpander"] {
    border: 1px solid var(--fg-border);
    border-radius: 12px;
    background: rgba(8, 15, 30, 0.45);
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

.fg-side-head {
    border: 1px solid var(--fg-border);
    border-radius: 16px;
    padding: 0.95rem 1rem;
    margin-bottom: 0.9rem;
    background:
        radial-gradient(220px 120px at 90% 0%, rgba(56, 189, 248, 0.18), transparent 70%),
        rgba(15, 23, 42, 0.65);
}

.fg-side-kicker {
    color: #7dd3fc;
    font-size: 0.72rem;
    font-weight: 700;
    margin-bottom: 0.15rem;
}

.fg-side-title {
    color: #f8fafc;
    font-size: 1.05rem;
    font-weight: 800;
    margin-bottom: 0.2rem;
}

.fg-side-sub {
    color: var(--fg-muted);
    font-size: 0.76rem;
    line-height: 1.8;
}

.fg-side-label {
    color: var(--fg-muted);
    font-size: 0.75rem;
    font-weight: 700;
    margin: 0.75rem 0 0.2rem 0;
}

.fg-side-status {
    display: flex;
    align-items: flex-start;
    gap: 0.55rem;
    border: 1px solid var(--fg-border);
    border-radius: 12px;
    padding: 0.65rem 0.75rem;
    margin-top: 0.8rem;
    background: rgba(8, 15, 30, 0.6);
    color: #cbd5e1;
    font-size: 0.78rem;
    line-height: 1.8;
}

.fg-side-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    margin-top: 0.45rem;
    flex: 0 0 auto;
    background: #22c55e;
    box-shadow: 0 0 10px rgba(34, 197, 94, 0.7);
}

.fg-side-dot-real {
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


def initial_provider(base_url: str, base_model: str = "") -> str:
    """Pick the sidebar provider preset matching the current base URL/model."""
    if base_url:
        for name, preset in PROVIDER_PRESETS.items():
            if name != PROVIDER_CUSTOM and preset["base_url"] == base_url:
                return name
        return PROVIDER_CUSTOM
    if base_model:
        for name, preset in PROVIDER_PRESETS.items():
            if name != PROVIDER_CUSTOM and preset["model"] == base_model:
                return name
        return PROVIDER_CUSTOM
    return PROVIDER_GEMINI


def provider_preset_fields(provider: str) -> tuple[str, str]:
    preset = PROVIDER_PRESETS.get(provider, PROVIDER_PRESETS[PROVIDER_CUSTOM])
    return preset["base_url"], preset["model"]


def build_settings(overrides: Mapping[str, Any] | None = None) -> Settings:
    """Build dashboard settings from process env only (mock VLM by default)."""
    if not overrides:
        return Settings(_env_file=None)
    return Settings(_env_file=None, **overrides)


def build_session_settings(
    base: Settings,
    *,
    mock_mode: bool,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    blur_threshold: float,
    phash_distance: int,
    risk_medium: float,
    risk_high: float,
    risk_critical: float,
    duplicate_penalty: float,
    max_invoice_age_days: int,
) -> Settings:
    preset = PROVIDER_PRESETS.get(provider, PROVIDER_PRESETS[PROVIDER_CUSTOM])
    resolved_base_url = base_url.strip() or preset["base_url"]
    resolved_model = model.strip() or preset["model"]
    overrides: dict[str, Any] = {
        "vlm_mock_mode": mock_mode,
        "vlm_base_url": resolved_base_url,
        "vlm_model": resolved_model,
        "vlm_api_key": api_key.strip() or base.vlm_api_key,
        "blur_threshold": float(blur_threshold),
        "phash_duplicate_distance": int(phash_distance),
        "risk_threshold_medium": float(risk_medium),
        "risk_threshold_high": float(risk_high),
        "risk_threshold_critical": float(risk_critical),
        "duplicate_penalty": float(duplicate_penalty),
        "max_invoice_age_days": int(max_invoice_age_days),
    }
    return build_settings(overrides)


def _sync_provider_fields() -> None:
    provider = str(st.session_state.get("cfg_provider", PROVIDER_CUSTOM))
    base_url, model = provider_preset_fields(provider)
    st.session_state["cfg_base_url"] = base_url
    st.session_state["cfg_model"] = model


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


def render_sidebar_status_html(settings: Settings) -> str:
    if settings.vlm_mock_mode:
        dot = "fg-side-dot"
        text = "VLM شبیه‌سازی‌شده فعال است؛ تحلیل بدون تماس شبکه اجرا می‌شود."
    else:
        dot = "fg-side-dot fg-side-dot-real"
        model = html.escape(settings.vlm_model or "تنظیم‌نشده")
        text = f"VLM واقعی فعال است؛ مدل: <b>{model}</b>."
    key_note = (
        "کلید API در حافظه همین نشست ثبت شده است."
        if settings.vlm_api_key
        else "کلید API ثبت نشده است."
    )
    return (
        '<div class="fg-side-status" dir="rtl">'
        f'<span class="{dot}"></span>'
        f"<span>{text} {key_note}</span>"
        "</div>"
    )


def render_sidebar(base: Settings) -> Settings:
    with st.sidebar:
        st.markdown(
            '<div class="fg-side-head" dir="rtl">'
            '<div class="fg-side-kicker">پنل کنترل</div>'
            '<div class="fg-side-title">تنظیمات تحلیل</div>'
            '<div class="fg-side-sub">'
            "تغییرات فقط در حافظه همین نشست مرورگر نگه داشته می‌شوند و ذخیره نمی‌شوند."
            "</div></div>",
            unsafe_allow_html=True,
        )
        st.markdown('<div class="fg-side-label">موتور VLM</div>', unsafe_allow_html=True)
        mock_mode = st.toggle(
            "حالت شبیه‌سازی VLM (بدون شبکه)",
            value=base.vlm_mock_mode,
            key="cfg_mock_mode",
        )
        if "cfg_provider" not in st.session_state:
            st.session_state["cfg_provider"] = initial_provider(
                base.vlm_base_url, base.vlm_model
            )
        if "cfg_base_url" not in st.session_state:
            default_url, _ = provider_preset_fields(st.session_state["cfg_provider"])
            st.session_state["cfg_base_url"] = base.vlm_base_url or default_url
        if "cfg_model" not in st.session_state:
            _, default_model = provider_preset_fields(st.session_state["cfg_provider"])
            st.session_state["cfg_model"] = base.vlm_model or default_model

        provider = st.selectbox(
            "ارائه‌دهنده VLM",
            options=list(PROVIDER_PRESETS),
            key="cfg_provider",
            on_change=_sync_provider_fields,
            disabled=mock_mode,
        )
        base_url = st.text_input(
            "آدرس سرویس (Base URL)",
            key="cfg_base_url",
            disabled=mock_mode,
        )
        model = st.text_input(
            "نام مدل",
            key="cfg_model",
            disabled=mock_mode,
        )
        api_key = st.text_input(
            "کلید API",
            type="password",
            key="cfg_api_key",
            disabled=mock_mode,
            placeholder="فقط در حافظه نشست",
        )
        if mock_mode:
            st.caption("برای اتصال به سرویس واقعی، حالت شبیه‌سازی را خاموش کنید.")

        with st.expander("آستانه‌های تشخیص", expanded=False):
            blur_threshold = st.slider(
                "آستانه تاری تصویر",
                min_value=0.0,
                max_value=500.0,
                value=_clamp(float(base.blur_threshold), 0.0, 500.0),
                step=5.0,
                key="cfg_blur_threshold",
            )
            phash_distance = st.slider(
                "فاصله همینگ تکراری",
                min_value=0,
                max_value=64,
                value=int(_clamp(float(base.phash_duplicate_distance), 0.0, 64.0)),
                step=1,
                key="cfg_phash_distance",
            )
            risk_medium = st.slider(
                "مرز ریسک متوسط",
                min_value=0.0,
                max_value=100.0,
                value=_clamp(float(base.risk_threshold_medium), 0.0, 100.0),
                step=1.0,
                key="cfg_risk_medium",
            )
            risk_high = st.slider(
                "مرز ریسک بالا",
                min_value=0.0,
                max_value=100.0,
                value=_clamp(float(base.risk_threshold_high), 0.0, 100.0),
                step=1.0,
                key="cfg_risk_high",
            )
            risk_critical = st.slider(
                "مرز ریسک بحرانی",
                min_value=0.0,
                max_value=100.0,
                value=_clamp(float(base.risk_threshold_critical), 0.0, 100.0),
                step=1.0,
                key="cfg_risk_critical",
            )
            duplicate_penalty = st.slider(
                "جریمه سند تکراری",
                min_value=0.0,
                max_value=50.0,
                value=_clamp(float(base.duplicate_penalty), 0.0, 50.0),
                step=1.0,
                key="cfg_duplicate_penalty",
            )
            max_invoice_age_days = st.slider(
                "حداکثر عمر مجاز فاکتور (روز)",
                min_value=0,
                max_value=3650,
                value=int(_clamp(float(base.max_invoice_age_days), 0.0, 3650.0)),
                step=10,
                key="cfg_max_invoice_age_days",
            )

        settings = build_session_settings(
            base,
            mock_mode=mock_mode,
            provider=provider,
            base_url=base_url or "",
            model=model or "",
            api_key=api_key or "",
            blur_threshold=float(blur_threshold),
            phash_distance=int(phash_distance),
            risk_medium=float(risk_medium),
            risk_high=float(risk_high),
            risk_critical=float(risk_critical),
            duplicate_penalty=float(duplicate_penalty),
            max_invoice_age_days=int(max_invoice_age_days),
        )
        st.markdown(render_sidebar_status_html(settings), unsafe_allow_html=True)
    return settings


def build_request(
    *,
    uploaded_bytes: bytes | None = None,
    sample_path: Path | None = None,
) -> AnalysisRequest:
    if (uploaded_bytes is None) == (sample_path is None):
        raise ValueError("provide exactly one of uploaded_bytes or sample_path")
    if uploaded_bytes is not None:
        return AnalysisRequest(file_bytes=uploaded_bytes)
    return AnalysisRequest(file_path=sample_path)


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


def top_findings(findings: Sequence[Finding], limit: int = 3) -> list[Finding]:
    return list(findings[: max(0, limit)])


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


def resolve_artifacts_dir(settings: Settings) -> Path:
    stored = st.session_state.get(STATE_ARTIFACTS_DIR)
    if isinstance(stored, str) and stored:
        return Path(stored)
    return settings.artifacts_dir


def clear_stored_report() -> None:
    st.session_state.pop(STATE_REPORT, None)
    st.session_state.pop(STATE_ARTIFACTS_DIR, None)


def _clear_on_input_change() -> None:
    clear_stored_report()


def render_decision_card_html(report: AnalysisReport) -> str:
    css = _DECISION_CLASSES[report.decision]
    decision = html.escape(decision_label(report.decision))
    risk = html.escape(risk_label(report.risk_level))
    score = html.escape(format_score(report.risk_score))
    width = html.escape(f"{report.risk_score:g}")
    model = html.escape(report.layer3.model)
    mode_label = "شبیه‌سازی" if report.layer3.mock else "واقعی"
    return (
        f'<div class="fg-card fg-result-card fg-decision-{css}" dir="rtl">'
        '<div class="fg-result-main">'
        '<div class="fg-card-label">تصمیم پیشنهادی</div>'
        f'<div class="fg-decision">{decision}</div>'
        '<div class="fg-pill-row">'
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


def render_finding_card_html(finding: Finding) -> str:
    severity = html.escape(severity_label(finding.severity))
    layer = html.escape(_LAYER_LABELS[finding.layer])
    title = html.escape(finding.title_fa)
    detail = html.escape(finding.detail_fa)
    code = html.escape(finding.code)
    return (
        f'<div class="fg-finding fg-sev-{finding.severity.value}" dir="rtl">'
        '<div class="fg-finding-meta">'
        f"<span>شدت: {severity}</span>"
        f'<span><span class="fg-finding-code">{code}</span>'
        f" · لایه {to_persian_digits(str(finding.layer))} — {layer}</span>"
        "</div>"
        f'<div class="fg-finding-title">{title}</div>'
        f'<div class="fg-finding-detail">{detail}</div>'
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
            '<div class="fg-section-title">یافته‌های کلیدی</div>', unsafe_allow_html=True
        )
        findings = top_findings(report.findings, limit=3)
        if findings:
            for finding in findings:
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


def render_expert_tab(settings: Settings) -> None:
    with st.container(border=True):
        st.markdown(
            '<div class="fg-panel-title">تحلیل فاکتور جدید</div>', unsafe_allow_html=True
        )
        mode_caption = (
            "تحلیل با VLM شبیه‌سازی‌شده (بدون شبکه) اجرا می‌شود."
            if settings.vlm_mock_mode
            else f"تحلیل با VLM واقعی ({settings.vlm_model}) اجرا می‌شود."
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
            request = build_request(uploaded_bytes=uploaded_bytes, sample_path=sample_path)
            with st.spinner("در حال تحلیل فاکتور..."):
                new_report = run_analysis(request, settings=settings)
        except (UnreadableImageError, FileNotFoundError, ValueError) as exc:
            clear_stored_report()
            st.error(f"تحلیل انجام نشد: {exc}")
        except Exception as exc:
            clear_stored_report()
            st.error(f"خطای غیرمنتظره در تحلیل: {exc}")
        else:
            st.session_state[STATE_REPORT] = new_report
            st.session_state[STATE_ARTIFACTS_DIR] = str(settings.artifacts_dir)

    stored = st.session_state.get(STATE_REPORT)
    if isinstance(stored, AnalysisReport):
        render_report(stored, artifacts_dir=resolve_artifacts_dir(settings))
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
        return

    report = stored
    artifacts_dir = resolve_artifacts_dir(settings)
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


def main() -> None:
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon="🧾",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_styles()
    render_header()
    base_settings = build_settings()
    settings = render_sidebar(base_settings)
    expert_tab, lab_tab = st.tabs([TAB_EXPERT, TAB_LAB])
    with expert_tab:
        render_expert_tab(settings)
    with lab_tab:
        render_lab_tab(settings)


if __name__ == "__main__":
    main()
