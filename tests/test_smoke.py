import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import fraudguard

ROOT = Path(__file__).resolve().parents[1]


def test_package_exposes_version() -> None:
    assert fraudguard.__version__ == "0.1.0"


def test_streamlit_app_renders_rtl_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("FRAUDGUARD_"):
            monkeypatch.delenv(name, raising=False)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()

    assert not at.exception
    markdown = "\n".join(item.value for item in at.markdown)
    assert "direction: rtl" in markdown
    assert 'font-family: "Vazirmatn", Tahoma, sans-serif' in markdown
    assert (
        "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
        in markdown
    )

    header = next(item.value for item in at.markdown if 'class="fg-hero"' in item.value)
    assert 'dir="rtl"' in header
    assert "ابزار کمک‌تصمیم" in header
    assert "سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه" in header
