"""Persian RTL theme for the standalone classical/VLM-free dashboard.

The stylesheet mirrors the main dashboard design (``assets/dashboard.css`` at the
repository root, with the offline-only banner/chip rules appended).
"""

from __future__ import annotations

from pathlib import Path

VAZIRMATN_CDN = (
    "https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css"
)
DASHBOARD_CSS_PATH = Path(__file__).resolve().parents[2] / "assets" / "dashboard.css"
GLOBAL_CSS = (
    f'<style>\n@import url("{VAZIRMATN_CDN}");\n'
    f'{DASHBOARD_CSS_PATH.read_text(encoding="utf-8")}\n</style>'
)
