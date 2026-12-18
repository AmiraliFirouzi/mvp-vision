"""Streamlit AppTest coverage for the standalone classical dashboard (ADR-098)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
from decimal import Decimal  # noqa: F401 - kept for parity with app tests
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from streamlit.testing.v1 import AppTest

from fraudguard.archive import PhashArchive
from fraudguard.logs import LOG_FILE_NAME
from fraudguard.schemas import Layer1Report, LayerStatus, MetadataState

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app_no_vlm.py"
_TEXTS = [
    "Hospital Invoice",
    "Patient Name: Sara Mohammadi",
    "National ID: 1234567890",
    "Doctor: Ali Rezaei",
    "Service: Visit",
    "Date: 1405/09/26",
    "Total: 250000",
    "Insurance: 200000",
]


def _load_app() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fraudguard_offline_dashboard", APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app = _load_app()


def _font(size: int = 28) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _doc_image(*, tamper: bool = False, photoshop: bool = False) -> bytes:
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    for index, text in enumerate(_TEXTS):
        if tamper and index == 1:
            rng = np.random.default_rng(1)
            patch = np.full((56, 700, 3), 255, dtype=np.float64)
            patch = np.clip(patch + rng.normal(0, 9, size=patch.shape), 0, 255)
            image.paste(Image.fromarray(patch.astype(np.uint8)), (35, y - 8))
            draw = ImageDraw.Draw(image)
            draw.text((45, y), text, font=_font(42), fill=(10, 40, 150))
        else:
            draw.text((45, y), text, font=_font(28), fill=(20, 20, 20))
        y += 68
    buffer = io.BytesIO()
    if photoshop:
        exif = Image.Exif()
        exif[305] = "Adobe Photoshop 2024"
        image.save(buffer, format="JPEG", quality=95, exif=exif)
    else:
        image.save(buffer, format="PNG")
    return buffer.getvalue()


def _run_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> AppTest:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("FRAUDGUARD_"):
            monkeypatch.delenv(name, raising=False)
    return AppTest.from_file(str(APP_PATH), default_timeout=30).run()


def _markdown(at: AppTest) -> str:
    return "\n".join(item.value for item in at.markdown)


def _page_text(at: AppTest) -> str:
    parts = [item.value for item in at.markdown]
    parts += [item.value for item in at.caption]
    parts += [item.value for item in at.error]
    parts += [item.value for item in at.warning]
    parts += [item.value for item in at.code]
    return "\n".join(parts)


def _json_code(at: AppTest) -> tuple[str, dict[str, object]]:
    for block in at.code:
        text = block.value
        if text.lstrip().startswith("{"):
            return text, json.loads(text)
    raise AssertionError("offline JSON report code block not found")


def _assert_no_forbidden_ui_text(text: str) -> None:
    sanitized = text
    for forbidden in (
        "VLM",
        "Mock",
        "mock",
        "شبیه‌سازی",
        "مدل",
        "Provider",
        "api_key",
        "API key",
        "تایپوگرافی",
        "ممیزی عددی",
        "ممیزی قطعی",
        "ممیزی محتوایی",
        "بدون نشانه تقلب",
        "تأیید سالم",
        "سند سالم",
    ):
        assert forbidden not in sanitized, forbidden


def _log_text(tmp_path: Path) -> str:
    path = tmp_path / "logs" / LOG_FILE_NAME
    assert path.is_file()
    return path.read_text(encoding="utf-8")


def test_build_request_and_sample_files_helpers(tmp_path: Path) -> None:
    uploaded = app.build_request(uploaded_bytes=b"image-bytes", claim_id=" CLM-1 ")
    assert uploaded.file_bytes == b"image-bytes"
    assert uploaded.file_path is None
    assert uploaded.claim_id == "CLM-1"
    assert not hasattr(uploaded, "declared_total")

    sample = app.build_request(sample_path=Path("samples/a.png"))
    assert sample.file_path == Path("samples/a.png")
    assert sample.claim_id is None
    with pytest.raises(ValueError, match="exactly one"):
        app.build_request()
    with pytest.raises(ValueError, match="exactly one"):
        app.build_request(uploaded_bytes=b"x", sample_path=Path("a.png"))

    assert app.list_sample_files(tmp_path / "missing") == []
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "b.JPG").write_bytes(b"x")
    (samples / "a.png").write_bytes(b"x")
    (samples / "notes.txt").write_text("x", encoding="utf-8")
    assert [path.name for path in app.list_sample_files(samples)] == ["a.png", "b.JPG"]


def test_metadata_label_does_not_claim_healthy() -> None:
    label = app.metadata_state_label(
        Layer1Report(metadata_state=MetadataState.INTACT)
    )
    assert label == "دارای متادیتای دوربین"
    assert "سالم" not in label
    error_label = app.metadata_state_label(
        Layer1Report(status=LayerStatus.ERROR, metadata_state=MetadataState.INTACT)
    )
    assert "خطا" in error_label


def test_file_structure_and_metadata_counters_render(tmp_path: Path) -> None:
    from fraudguard.offline_config import OfflineSettings
    from fraudguard.offline_pipeline import run_offline_analysis
    from fraudguard.offline_schemas import OfflineAnalysisRequest

    settings = OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_image()),
        settings=settings,
        run_id="dash-structure",
    )

    metadata_html = app.render_metadata_summary_html(report)
    assert "فیلدهای EXIF" in metadata_html
    assert "فیلدهای XMP" in metadata_html
    structure_html = app.render_file_structure_html(report)
    assert "PNG" in structure_html
    assert "IEND" in structure_html
    assert "IDAT" in structure_html
    assert "دادهٔ پس از پایان تصویر" in structure_html
    _assert_no_forbidden_ui_text(metadata_html + structure_html)


def test_line_candidate_table_renders_metric_values(tmp_path: Path) -> None:
    from fraudguard.offline_config import OfflineSettings
    from fraudguard.offline_pipeline import run_offline_analysis
    from fraudguard.offline_schemas import OfflineAnalysisRequest

    settings = OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_image(tamper=True)),
        settings=settings,
        run_id="dash-line-table",
    )

    table_html = app.render_line_candidates_html(report)
    assert "در برابر" in table_html
    assert "قاعدهٔ کاندید" in table_html
    assert "کالیبره‌نشده" in app._OVERLAY_CAPTION
    assert "کادر نارنجی" in app._OVERLAY_CAPTION
    _assert_no_forbidden_ui_text(table_html + app._OVERLAY_CAPTION)


def test_initial_layout_is_clean_offline_without_vlm_or_claim_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)

    assert not at.exception
    assert not (tmp_path / ".env").exists()
    assert [tab.label for tab in at.tabs] == [
        app.TAB_UPLOAD,
        app.TAB_REVIEW,
        app.TAB_TECHNICAL,
    ]
    assert len(at.toggle) == 0
    assert len(at.slider) == 0
    assert len(at.selectbox) == 0
    assert len(at.text_input) == 0
    assert [expander.label for expander in at.expander] == ["لاگ سیستم"]
    assert at.button(key="analyze_button").disabled is True
    assert at.button(key="analyze_button").label == "بررسی فاکتور"
    assert len(at.image) == 0

    joined = _markdown(at)
    assert app.OFFLINE_BADGE_LABEL in joined
    assert "بدون خواندن محتوای سند" in joined
    assert "به‌تنهایی سند را سالم اعلام نمی‌کند" in joined
    assert "هنوز تحلیلی انجام نشده است" in joined
    assert "هنوز نتیجه‌ای برای بررسی ثبت نشده است" in joined
    _assert_no_forbidden_ui_text(_page_text(at))
    log_text = _log_text(tmp_path)
    assert "offline dashboard start mode=classical_offline" in log_text
    assert "mock" not in log_text.lower()


def test_upload_analyzes_and_renders_offline_cards_evidence_and_tabs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    raw = _doc_image()
    at.file_uploader(key="invoice_upload").set_value(
        ("factor.png", raw, "image/png")
    ).run()
    assert not at.exception
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()
    assert not at.exception
    assert len(at.error) == 0

    joined = _markdown(at)
    raw_json, data = _json_code(at)
    assert 'class="fg-card fg-result-card fg-decision-' in joined
    assert "نتیجهٔ سیاست غربالگری کلاسیک" in joined
    assert "نیازمند بررسی محتوایی/انسانی" in joined
    assert "محتوا بررسی نشده" in joined
    assert "fg-public-card" in joined
    assert "fg-public-review" in joined
    assert "وضعیت درخواست شما" in joined
    assert "در حال بررسی" in joined
    assert "fg-internal-strip" in joined
    assert "خلاصهٔ تحلیل" in joined
    assert "دلایل و یافته‌ها" in joined
    assert "خط لوله تحلیل (کلاسیک و آفلاین)" in joined
    assert "امتیاز تحلیل‌گرهای پیکسلی" in joined
    assert "نقشه حرارتی تلفیقی" in joined
    assert "متادیتا (EXIF / XMP)" in joined
    assert "ساختار فایل (JPEG / PNG)" in joined
    assert "فیلدهای EXIF" in joined
    assert "فیلدهای XMP" in joined
    assert data["metadata_summary"]["file_structure"]["format"] == "PNG"
    assert "سوابق تکراری و آرشیو" in joined
    assert "آرشیو pHash" in joined
    assert "L1_METADATA_MISSING" in joined
    assert "محدودیت‌های این نسخه" not in joined
    assert "جدول شواهد و محدودیت‌ها" not in joined
    assert "شاخص‌های ناهمسان" not in joined
    assert "بستهٔ شواهد کلاسیک (EvidencePackage)" not in joined
    expander_labels = [expander.label for expander in at.expander]
    assert "فهرست شواهد تحلیل‌گرها" in expander_labels
    assert "JSON خام گزارش" in expander_labels
    assert "لاگ سیستم" in expander_labels

    assert set(data) >= {
        "analysis_id",
        "layer0",
        "layer1",
        "layer2",
        "findings",
        "evidence_package",
        "public_result",
        "internal_result",
        "limitations_fa",
        "content_checked",
        "durations_ms",
        "policy_version",
    }
    assert data["content_checked"] is False
    assert data["public_result"]["status"] == "CONTENT_REVIEW_REQUIRED"
    assert data["internal_result"]["verdict"] == "CONTENT_REVIEW_REQUIRED"
    assert "layer3" not in data and "layer4" not in data
    assert not any("vlm" in key.lower() for key in data)
    assert data["policy_version"] == "offline-policy-v1"
    assert raw_json.count('"analysis_id"') >= 1

    assert len(at.image) >= 3
    assert len(list((tmp_path / "artifacts").glob("*/overlay.png"))) == 1
    assert len(list((tmp_path / "artifacts").glob("*/heatmap.png"))) == 1
    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert len(entries) == 1
    assert entries[0].filename == "upload"
    assert entries[0].source == "offline"

    _assert_no_forbidden_ui_text(_page_text(at))
    log_text = _log_text(tmp_path)
    assert f"offline analysis done run_id={data['analysis_id']}" in log_text
    assert not (tmp_path / ".env").exists()


def test_sample_selection_persists_result_and_clears_on_input_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "demo_invoice.png").write_bytes(_doc_image())

    at = _run_app(monkeypatch, tmp_path)
    at.radio(key="source_mode").set_value(app.SOURCE_SAMPLE).run()
    assert not at.exception
    assert at.selectbox(key="sample_choice").options == ["demo_invoice.png"]
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()
    assert not at.exception
    assert len(at.error) == 0
    assert any('class="fg-card fg-result-card' in item.value for item in at.markdown)
    assert "fg-public-card" in _markdown(at)
    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert [entry.filename for entry in entries] == ["demo_invoice.png"]

    at.run()
    assert not at.exception
    assert any('class="fg-card fg-result-card' in item.value for item in at.markdown)
    _, data = _json_code(at)
    assert data["layer0"]["phash_hex"] == entries[0].phash_hex

    at.radio(key="source_mode").set_value(app.SOURCE_UPLOAD).run()
    assert not at.exception
    assert app.STATE_REPORT not in at.session_state
    assert not any('class="fg-card fg-result-card' in item.value for item in at.markdown)
    assert any("هنوز تحلیلی انجام نشده است" in item.value for item in at.markdown)


def test_sample_mode_without_samples_shows_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.radio(key="source_mode").set_value(app.SOURCE_SAMPLE).run()
    assert not at.exception
    assert len(at.warning) == 1
    assert "پوشه samples پیدا نشد" in at.warning[0].value
    assert not any(widget.key == "sample_choice" for widget in at.selectbox)
    assert at.button(key="analyze_button").disabled is True


def test_xmp_history_table_appears_in_technical_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xmp_history = (
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description rdf:about="" xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" '
        b'xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#">'
        b"<xmpMM:History><rdf:Seq><rdf:li rdf:parseType=\"Resource\">"
        b"<stEvt:action>saved</stEvt:action>"
        b"<stEvt:softwareAgent>AcmeDoc Retouch 1.0</stEvt:softwareAgent>"
        b"<stEvt:when>2025-01-02T10:00:00Z</stEvt:when>"
        b"<stEvt:instanceID>xmp.iid:test</stEvt:instanceID>"
        b"</rdf:li></rdf:Seq></xmpMM:History>"
        b"</rdf:Description></rdf:RDF></x:xmpmeta>"
    )
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), "white").save(
        buffer, format="JPEG", quality=90, exif=exif, xmp=xmp_history
    )

    at = _run_app(monkeypatch, tmp_path)
    at.file_uploader(key="invoice_upload").set_value(
        ("history.jpg", buffer.getvalue(), "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    joined = _markdown(at)
    assert "تاریخچهٔ ویرایش XMP" in joined
    assert "AcmeDoc Retouch 1.0" in joined
    assert "saved" in joined
    assert "xmp.iid:test" in joined
    _assert_no_forbidden_ui_text(_page_text(at))


def test_file_structure_renders_jpeg_compression_profile(tmp_path: Path) -> None:
    from fraudguard.offline_config import OfflineSettings
    from fraudguard.offline_pipeline import run_offline_analysis
    from fraudguard.offline_schemas import OfflineAnalysisRequest

    settings = OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=_doc_image(photoshop=True)),
        settings=settings,
        run_id="dash-jpeg-profile",
    )

    structure_html = app.render_file_structure_html(report)
    assert "نوع فشرده‌سازی JPEG" in structure_html
    assert "Baseline" in structure_html
    assert "تخمین کیفیت جدول IJG" in structure_html
    assert "زیرنمونه‌برداری رنگ (Chroma)" in structure_html
    assert "4:2:0" in structure_html
    _assert_no_forbidden_ui_text(structure_html)


def test_metadata_conflict_chip_renders(tmp_path: Path) -> None:
    from fraudguard.offline_config import OfflineSettings
    from fraudguard.offline_pipeline import run_offline_analysis
    from fraudguard.offline_schemas import OfflineAnalysisRequest

    xmp = (
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description rdf:about="" '
        b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        b'xmp:CreatorTool="Retouch Studio 2.5"/>'
        b"</rdf:RDF></x:xmpmeta>"
    )
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    exif[305] = "Camera Firmware 1.0"
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), "white").save(
        buffer, format="JPEG", quality=90, exif=exif, xmp=xmp
    )
    settings = OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=buffer.getvalue()),
        settings=settings,
        run_id="dash-meta-conflict",
    )

    metadata_html = app.render_metadata_summary_html(report)
    assert "ناهم‌خوانی EXIF/XMP" in metadata_html
    _assert_no_forbidden_ui_text(metadata_html)


def test_evidence_table_marks_auxiliary_found_as_uncalibrated() -> None:
    from fraudguard.offline_schemas import OfflineEvidencePackage
    from fraudguard.schemas import (
        CheckStatus,
        EvidenceItem,
        EvidenceKind,
        Severity,
        VerificationStatus,
    )

    item = EvidenceItem(
        evidence_id="ev-pixel-resampling",
        source="pixel_resampling",
        code="L2_DETECTOR_RESAMPLING",
        status=CheckStatus.FOUND,
        severity=Severity.MEDIUM,
        summary_fa="کاندید تناوبی بازنمونه‌گیری",
        raw_metrics={"auxiliary": True},
        evidence_kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage_id="pixel:resampling",
        independence_group="pixel:resampling",
        verification_status=VerificationStatus.NOT_REQUIRED,
    )
    package = OfflineEvidencePackage(
        analysis_id="off-aux",
        classical_evidence=[item],
        check_statuses={"layer2_pixel": CheckStatus.FOUND},
        classical_coverage=1.0,
    )

    summary_html = app.render_evidence_summary_html(package)
    table_html = app.render_evidence_table_html(package)

    assert "کاندید کمکی/کالیبره‌نشده" in summary_html
    assert "کمکی/کالیبره‌نشده" in table_html
    _assert_no_forbidden_ui_text(summary_html + table_html)


def test_tampered_document_shows_line_candidate_and_limitations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    raw = _doc_image(tamper=True)
    at.file_uploader(key="invoice_upload").set_value(
        ("tampered.png", raw, "image/png")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    _, data = _json_code(at)
    assert data["line_consistency_candidates"]
    joined = _markdown(at)
    assert "L2_LINE_CONSISTENCY" in joined
    assert "کالیبره‌نشده" in joined
    assert "ناهمگونی خطوط سند" in joined
    assert "کاندیدهای ناهمگونی خطوط (کمکی و کالیبره‌نشده)" in joined
    assert "در برابر" in joined
    _assert_no_forbidden_ui_text(_page_text(at))


def test_editor_marker_document_shows_classical_suspicion_without_healthy_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    raw = _doc_image(photoshop=True)
    at.file_uploader(key="invoice_upload").set_value(
        ("editor.jpg", raw, "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    _, data = _json_code(at)
    assert data["public_result"]["status"] == "CLASSICAL_REVIEW_SUGGESTED"
    assert data["internal_result"]["verdict"] == "CLASSICAL_SUSPICION"
    assert data["content_checked"] is False
    joined = _markdown(at)
    assert "مشکوک بر پایهٔ شواهد کلاسیک" in joined
    assert "L1_EDITOR_MARKERS" in joined
    assert "در حال بررسی" in joined
    assert "محتوای سند" in joined and "بررسی نشده" in joined
    _assert_no_forbidden_ui_text(_page_text(at))


def test_invalid_image_shows_error_logs_traceback_without_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.file_uploader(key="invoice_upload").set_value(
        ("bad.jpg", b"not-an-image", "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 1
    assert "تحلیل انجام نشد" in at.error[0].value
    assert not any('class="fg-card' in item.value for item in at.markdown)
    assert app.STATE_REPORT not in at.session_state
    assert not (tmp_path / "data" / "archive.json").exists()
    assert not (tmp_path / "artifacts").exists()

    captions = "\n".join(item.value for item in at.caption)
    assert "logs" in captions and LOG_FILE_NAME in captions
    log_text = _log_text(tmp_path)
    assert "image load failed" in log_text
    assert "Traceback" in log_text
    assert "UnreadableImageError" in log_text
