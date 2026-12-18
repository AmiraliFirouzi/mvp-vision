"""Regression guards for the no-VLM dashboard design system and markup."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from fraudguard.offline_dashboard_css import DASHBOARD_CSS_PATH, VAZIRMATN_CDN
from fraudguard.offline_schemas import (
    OfflineAnalysisStatus,
    OfflinePriority,
    OfflineVerdict,
)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app_no_vlm.py"


def _load_app() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fraudguard_no_vlm_design_app", APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app = _load_app()


def _is_emoji(char: str) -> bool:
    codepoint = ord(char)
    return 0x1F000 <= codepoint <= 0x1FAFF or 0x2600 <= codepoint <= 0x27BF


def test_no_vlm_stylesheet_matches_main_design_tokens() -> None:
    css = DASHBOARD_CSS_PATH.read_text(encoding="utf-8")

    assert DASHBOARD_CSS_PATH == ROOT / "assets" / "dashboard.css"
    assert css.count("{") == css.count("}")
    assert "--fg-bg: #F4F1EA" in css
    assert "#1A4CAC" in css
    assert "#0C2D6D" in css
    assert "direction: rtl" in css
    assert 'font-family: "Vazirmatn", Tahoma, sans-serif' in css
    assert ":focus-visible" in css
    assert "@media (max-width: 720px)" in css
    assert '[data-testid="stTabsScrollRight"]' in css
    assert '[data-testid="stExpanderDetails"]' in css
    assert "max-height: 440px" in css
    assert "overflow-y: auto" in css
    assert "white-space: pre-wrap" in css
    assert ".fg-offline-banner" in css
    assert ".fg-offline-chip" in css
    assert "vlm" not in css.lower()

    for slop in (
        "linear-gradient(",
        "radial-gradient(",
        "transition-all",
        "font-weight: 800",
        "#38bdf8",
        "#818cf8",
        "animate-pulse",
    ):
        assert slop not in css

    # Injected CSS is part of the offline page text guarded by test_app_no_vlm.
    for forbidden in ("VLM", "Mock", "mock", "Provider", "api_key"):
        assert forbidden not in css

    assert VAZIRMATN_CDN in app.GLOBAL_CSS
    assert "direction: rtl" in app.GLOBAL_CSS


def test_initial_no_vlm_dashboard_shows_brand_mark_and_no_emoji(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("FRAUDGUARD_"):
            monkeypatch.delenv(name, raising=False)

    at = AppTest.from_file(str(APP_PATH), default_timeout=20).run()

    assert not at.exception
    markdown = "\n".join(item.value for item in at.markdown)
    header = next(item.value for item in at.markdown if 'class="fg-hero"' in item.value)
    assert 'class="fg-brand-mark"' in header
    assert '<span class="fg-brand-name">بیمه</span>' in header
    assert "تجارت نو" not in markdown
    assert "ابزار کمک‌تصمیم" in header
    assert 'class="fg-weave-rule"' in header
    assert 'class="fg-offline-banner"' in markdown
    assert 'class="fg-empty-icon"' in markdown
    assert '<svg class="fg-icon"' in markdown
    assert not any(_is_emoji(char) for char in markdown)


@pytest.mark.parametrize(
    ("verdict", "label"),
    [
        (OfflineVerdict.CLASSICAL_SUSPICION, "مشکوک بر پایهٔ شواهد کلاسیک"),
        (
            OfflineVerdict.CLASSICAL_HIGH_SUSPICION,
            "مشکوک شدید بر پایهٔ شواهد کلاسیک",
        ),
        (OfflineVerdict.CONTENT_REVIEW_REQUIRED, "نیازمند بررسی محتوایی/انسانی"),
        (OfflineVerdict.IMAGE_QUALITY_INSUFFICIENT, "کیفیت تصویر ناکافی"),
        (OfflineVerdict.ANALYSIS_FAILED, "تحلیل ناموفق"),
    ],
)
def test_offline_decision_card_renders_tone_seal_for_every_verdict(
    verdict: OfflineVerdict, label: str
) -> None:
    report = SimpleNamespace(
        internal_result=SimpleNamespace(
            verdict=verdict,
            priority=OfflinePriority.MEDIUM,
            analysis_status=OfflineAnalysisStatus.CLASSICAL_COMPLETE,
            classical_coverage=0.875,
        )
    )

    card = app.render_decision_card_html(report)

    assert '<div class="fg-seal" aria-hidden="true"><svg' in card
    assert 'stroke-width="1.5"' in card
    assert f'<div class="fg-decision">{label}</div>' in card
    assert '<span class="fg-offline-chip">محتوا بررسی نشده</span>' in card
    assert not any(_is_emoji(char) for char in card)


def test_icon_set_and_empty_state_markup_are_consistent() -> None:
    for name in app._ICON_PATHS:
        svg = app._icon_svg(name, size=18)
        assert 'class="fg-icon"' in svg
        assert 'width="18"' in svg
        assert 'height="18"' in svg
        assert 'viewBox="0 0 24 24"' in svg
        assert 'stroke="currentColor"' in svg
        assert 'stroke-width="1.5"' in svg

    html_out = app.render_empty_state_html(
        icon=app._icon_svg("scan-line", size=20),
        title="<عنوان>",
        text="متن & نمونه",
    )
    assert '<div class="fg-empty-icon"><svg' in html_out
    assert "&lt;عنوان&gt;" in html_out
    assert "متن &amp; نمونه" in html_out
    assert not any(_is_emoji(char) for char in html_out)


def test_table_cells_are_bidi_isolated_and_escaped() -> None:
    html_out = app.render_table_html(
        headers=("نام فایل",),
        rows=(("01_pharmacy_clean.jpg",), ("<script>alert(1)</script>",)),
    )

    assert "<td><bdi>01_pharmacy_clean.jpg</bdi></td>" in html_out
    assert "<td><bdi>&lt;script&gt;alert(1)&lt;/script&gt;</bdi></td>" in html_out
    assert "<script>" not in html_out
