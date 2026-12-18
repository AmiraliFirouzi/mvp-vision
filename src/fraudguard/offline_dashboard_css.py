"""Persian RTL theme for the standalone classical/VLM-free dashboard."""

from __future__ import annotations

VAZIRMATN_CDN = (
    "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
)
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

.fg-pipeline-card.fg-pipeline-offline {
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

.fg-concerns-grid .fg-info-box {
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

/* Info boxes */
.fg-info-box {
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

/* Offline edition additions */
.fg-offline-banner {
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 14px;
    background: linear-gradient(135deg, rgba(12, 32, 54, 0.92), rgba(10, 22, 40, 0.92));
    padding: 0.75rem 1rem;
    margin-bottom: 0.85rem;
    color: #d7e2f1;
    font-size: 0.84rem;
    line-height: 1.85;
}
.fg-offline-banner b { color: #7dd3fc; }
.fg-offline-banner .fg-offline-sub {
    color: var(--fg-muted);
    font-size: 0.79rem;
    margin-top: 0.25rem;
}
.fg-content-warning {
    border: 1px solid rgba(251, 191, 36, 0.4);
    border-radius: 12px;
    background: rgba(251, 191, 36, 0.08);
    color: #fde68a;
    padding: 0.6rem 0.85rem;
    margin-bottom: 0.7rem;
    font-size: 0.83rem;
    line-height: 1.8;
}
.fg-limitation-list {
    margin: 0.35rem 0 0 0;
    padding: 0 1.1rem 0 0;
    color: #cbd7e8;
    font-size: 0.8rem;
    line-height: 1.85;
}
.fg-limitation-list li { margin-bottom: 0.2rem; }
.fg-offline-chip {
    display: inline-flex;
    padding: 0.22rem 0.65rem;
    border-radius: 999px;
    border: 1px solid rgba(251, 191, 36, 0.35);
    background: rgba(251, 191, 36, 0.08);
    color: #fde68a;
    font-size: 0.76rem;
}
"""
GLOBAL_CSS = f'<style>\n@import url("{VAZIRMATN_CDN}");\n{_CSS_BODY}</style>'
