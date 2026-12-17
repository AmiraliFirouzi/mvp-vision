"""Streamlit dashboard entry point for the insurance invoice fraud MVP."""

from __future__ import annotations

import streamlit as st

APP_TITLE = "سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه"
DECISION_SUPPORT_LABEL = "ابزار کمک‌تصمیم"
APP_TAGLINE = (
    "ترکیب شواهد قطعی، جرم‌شناسی تصویر و تحلیل معنایی؛ خروجی فقط پیشنهاد است "
    "و تصمیم نهایی با بازبین انسانی است."
)
VAZIRMATN_CDN = (
    "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
)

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


def main() -> None:
    st.set_page_config(
        page_title=APP_TITLE,
        page_icon="🧾",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_styles()
    render_header()
    st.info("اسکلت داشبورد آماده است؛ اتصال به خط لوله تحلیل در گام بعدی اضافه می‌شود.")


if __name__ == "__main__":
    main()
