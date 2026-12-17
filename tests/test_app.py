from __future__ import annotations

import importlib.util
import io
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image, ImageDraw
from streamlit.testing.v1 import AppTest

from fraudguard.archive import ARCHIVE_VERSION, PhashArchive
from fraudguard.config import Settings
from fraudguard.report import ReportComposer
from fraudguard.schemas import (
    AnalysisReport,
    ArchiveEntry,
    Decision,
    DuplicateCandidate,
    Finding,
    Hotspot,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    MetadataState,
    RiskLevel,
    Severity,
    TimestampAnomaly,
)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
CREATED_AT = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)


def _load_app() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fraudguard_dashboard_app", APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app = _load_app()


def _invoice_image(fmt: str = "JPEG") -> bytes:
    img = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(6):
        y = 50 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
        draw.rectangle([30, y - 14, 120, y - 4], fill="black")
    buffer = io.BytesIO()
    if fmt == "JPEG":
        img.save(buffer, format="JPEG", quality=95)
    else:
        img.save(buffer, format=fmt)
    return buffer.getvalue()


def _finding(
    code: str,
    severity: Severity,
    *,
    layer: int = 1,
    title: str = "عنوان یافته",
    detail: str = "جزئیات یافته",
) -> Finding:
    return Finding(
        code=code,
        severity=severity,
        title_fa=title,
        detail_fa=detail,
        layer=layer,
    )


def _make_report(
    *,
    run_id: str = "run-ui-test",
    decision: Decision = Decision.APPROVE,
    risk_level: RiskLevel = RiskLevel.LOW,
    risk_score: float = 8.44,
    findings: list[Finding] | None = None,
    layer0: Layer0Report | None = None,
    layer1: Layer1Report | None = None,
    layer2: Layer2Report | None = None,
    layer3: Layer3Report | None = None,
    weights_used: dict[str, float] | None = None,
    durations_ms: dict[str, int] | None = None,
) -> AnalysisReport:
    layer0_report = layer0 or Layer0Report(
        blur_score=300.0, is_blurry=False, phash_hex="a" * 16
    )
    layer1_report = layer1 or Layer1Report(metadata_state=MetadataState.STRIPPED_UNKNOWN)
    layer2_report = layer2 if layer2 is not None else Layer2Report()
    layer3_report = layer3 or Layer3Report(model="scripted-vlm", mock=False)
    weights = (
        weights_used
        if weights_used is not None
        else {"l1": 0.06, "l2": 0.32, "l3": 0.26, "l4": 0.36}
    )
    layer4 = Layer4Report(
        math_ok=True,
        date_valid=True,
        weights_used=dict(weights),
        risk_score=risk_score,
        risk_level=risk_level,
        decision=decision,
        findings=list(findings or []),
    )
    plain_report = ReportComposer().compose(
        layer0=layer0_report,
        layer1=layer1_report,
        layer2=layer2_report,
        layer3=layer3_report,
        layer4=layer4,
    )
    return AnalysisReport(
        run_id=run_id,
        layer0=layer0_report,
        layer1=layer1_report,
        layer2=layer2_report,
        layer3=layer3_report,
        layer4=layer4,
        findings=list(findings or []),
        risk_score=risk_score,
        risk_level=risk_level,
        decision=decision,
        plain_report_fa=plain_report,
        durations_ms=durations_ms
        or {"layer0": 1, "layer1": 1, "layer2": 1, "layer3": 1, "layer4": 1},
    )


def _run_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AppTest:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("FRAUDGUARD_"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_MODE", "true")
    return AppTest.from_file(str(APP_PATH), default_timeout=30).run()


def test_build_request_maps_sources_without_claim_fields() -> None:
    uploaded = app.build_request(uploaded_bytes=b"image-bytes")
    assert uploaded.file_bytes == b"image-bytes"
    assert uploaded.file_path is None
    assert uploaded.declared_total is None
    assert uploaded.declared_date is None
    assert uploaded.claim_id is None

    sample = app.build_request(sample_path=Path("samples/a.jpg"))
    assert sample.file_path == Path("samples/a.jpg")
    assert sample.file_bytes is None
    assert sample.claim_id is None

    with pytest.raises(ValueError, match="exactly one"):
        app.build_request()
    with pytest.raises(ValueError, match="exactly one"):
        app.build_request(uploaded_bytes=b"x", sample_path=Path("a.jpg"))


def test_list_sample_files_filters_images_and_sorts(tmp_path: Path) -> None:
    assert app.list_sample_files(tmp_path / "missing") == []

    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "b.JPG").write_bytes(b"x")
    (samples / "a.png").write_bytes(b"x")
    (samples / "c.jpeg").write_bytes(b"x")
    (samples / "notes.txt").write_text("x", encoding="utf-8")
    (samples / "folder.jpg").mkdir()

    assert [path.name for path in app.list_sample_files(samples)] == [
        "a.png",
        "b.JPG",
        "c.jpeg",
    ]


def test_build_settings_uses_mock_and_ignores_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("FRAUDGUARD_VLM_MOCK_MODE=false\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FRAUDGUARD_VLM_MOCK_MODE", raising=False)

    assert app.build_settings().vlm_mock_mode is True

    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_MODE", "false")
    assert app.build_settings().vlm_mock_mode is False


def test_initial_provider_and_preset_fields() -> None:
    gemini = app.PROVIDER_PRESETS[app.PROVIDER_GEMINI]
    groq = app.PROVIDER_PRESETS[app.PROVIDER_GROQ]

    assert app.initial_provider("", "") == app.PROVIDER_GEMINI
    assert app.initial_provider(groq["base_url"], "") == app.PROVIDER_GROQ
    assert app.initial_provider("", gemini["model"]) == app.PROVIDER_GEMINI
    assert app.initial_provider("", "unknown-model") == app.PROVIDER_CUSTOM
    assert app.initial_provider("https://example.invalid/v1", "") == app.PROVIDER_CUSTOM

    assert app.provider_preset_fields(app.PROVIDER_GEMINI) == (
        gemini["base_url"],
        gemini["model"],
    )
    assert app.provider_preset_fields("unknown") == ("", "")


def test_build_session_settings_applies_sidebar_overrides() -> None:
    base = Settings(_env_file=None, vlm_api_key="env-secret", vlm_mock_mode=True)

    settings = app.build_session_settings(
        base,
        mock_mode=False,
        provider=app.PROVIDER_GROQ,
        base_url="",
        model="",
        api_key="sk-session-secret",
        blur_threshold=120.0,
        phash_distance=5,
        risk_medium=20.0,
        risk_high=45.0,
        risk_critical=70.0,
        duplicate_penalty=15.0,
        max_invoice_age_days=365,
    )
    assert settings.vlm_mock_mode is False
    assert settings.vlm_base_url == app.PROVIDER_PRESETS[app.PROVIDER_GROQ]["base_url"]
    assert settings.vlm_model == app.PROVIDER_PRESETS[app.PROVIDER_GROQ]["model"]
    assert settings.vlm_api_key == "sk-session-secret"
    assert settings.blur_threshold == 120.0
    assert settings.phash_duplicate_distance == 5
    assert settings.risk_threshold_medium == 20.0
    assert settings.risk_threshold_high == 45.0
    assert settings.risk_threshold_critical == 70.0
    assert settings.duplicate_penalty == 15.0
    assert settings.max_invoice_age_days == 365

    fallback = app.build_session_settings(
        base,
        mock_mode=True,
        provider=app.PROVIDER_CUSTOM,
        base_url="  ",
        model=" custom-model ",
        api_key="  ",
        blur_threshold=100.0,
        phash_distance=8,
        risk_medium=25.0,
        risk_high=50.0,
        risk_critical=75.0,
        duplicate_penalty=12.0,
        max_invoice_age_days=730,
    )
    assert fallback.vlm_mock_mode is True
    assert fallback.vlm_base_url == ""
    assert fallback.vlm_model == "custom-model"
    assert fallback.vlm_api_key == "env-secret"


def test_render_sidebar_status_hides_api_key() -> None:
    real = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_model="model<&>",
        vlm_api_key="sk-never-print-this",
    )
    real_html = app.render_sidebar_status_html(real)
    assert "sk-never-print-this" not in real_html
    assert "model&lt;&amp;&gt;" in real_html
    assert "VLM واقعی فعال است" in real_html
    assert "کلید API در حافظه همین نشست ثبت شده است." in real_html
    assert "fg-side-dot-real" in real_html

    mock = Settings(_env_file=None, vlm_mock_mode=True, vlm_api_key=None)
    mock_html = app.render_sidebar_status_html(mock)
    assert 'class="fg-side-dot"' in mock_html
    assert "VLM شبیه‌سازی‌شده فعال است" in mock_html
    assert "کلید API ثبت نشده است." in mock_html


def test_decision_card_maps_all_decisions_and_persian_score() -> None:
    cases = [
        (Decision.APPROVE, RiskLevel.LOW, "fg-decision-approve", "تأیید", "کم"),
        (Decision.MANUAL_REVIEW, RiskLevel.MEDIUM, "fg-decision-review", "بررسی دستی", "متوسط"),
        (Decision.REJECT, RiskLevel.HIGH, "fg-decision-reject", "رد", "بالا"),
        (
            Decision.REFER_INSPECTION,
            RiskLevel.CRITICAL,
            "fg-decision-inspect",
            "ارجاع به بازرسی",
            "بحرانی",
        ),
    ]
    for decision, risk_level, css_class, label, risk_fa in cases:
        report = _make_report(
            decision=decision, risk_level=risk_level, risk_score=8.44
        )
        card = app.render_decision_card_html(report)

        assert f'class="fg-card fg-result-card {css_class}"' in card
        assert f'<div class="fg-decision">{label}</div>' in card
        assert f"سطح ریسک: <b>{risk_fa}</b>" in card
        assert '<div class="fg-score-value">۸٫۴۴<span> از ۱۰۰</span></div>' in card
        assert '<div class="fg-score-fill" style="width: 8.44%"></div>' in card
        assert "تصمیم نهایی با بازبین انسانی" in card


def test_top_findings_limits_to_three_and_card_escapes_text() -> None:
    severities = [Severity.HIGH, Severity.MEDIUM, Severity.HIGH, Severity.LOW, Severity.INFO]
    findings = [
        _finding(f"F{index}", severity, layer=index)
        for index, severity in enumerate(severities)
    ]

    assert app.top_findings(findings) == findings[:3]
    assert app.top_findings(findings, limit=2) == findings[:2]
    assert app.top_findings(findings, limit=0) == []

    card = app.render_finding_card_html(
        _finding(
            "L2_TEST",
            Severity.CRITICAL,
            layer=2,
            title="<b>عنوان</b>",
            detail="جزئیات & بیشتر",
        )
    )
    assert 'class="fg-finding fg-sev-critical"' in card
    assert "شدت: بحرانی" in card
    assert "لایه ۲ — تحلیل پیکسلی" in card
    assert "&lt;b&gt;عنوان&lt;/b&gt;" in card
    assert "<b>عنوان</b>" not in card
    assert "جزئیات &amp; بیشتر" in card


def test_resolve_artifact_path_prefers_artifacts_dir_and_handles_missing(
    tmp_path: Path,
) -> None:
    artifacts = tmp_path / "artifacts"
    run_dir = artifacts / "run-1"
    run_dir.mkdir(parents=True)
    overlay = run_dir / "overlay.png"
    overlay.write_bytes(b"png")
    heatmap = run_dir / "heatmap.png"
    heatmap.write_bytes(b"png")

    report = _make_report(
        run_id="run-1",
        layer2=Layer2Report(
            overlay_path="artifacts/run-1/overlay.png",
            heatmap_path="artifacts/run-1/heatmap.png",
        ),
    )
    assert app.resolve_overlay_path(report, artifacts) == overlay
    assert app.resolve_artifact_path(report, report.layer2.heatmap_path, artifacts) == heatmap
    assert app.resolve_artifact_path(report, None, artifacts) is None

    missing = _make_report(
        run_id="run-2",
        layer2=Layer2Report(overlay_path="artifacts/run-2/overlay.png"),
    )
    assert app.resolve_overlay_path(missing, artifacts) is None
    assert app.resolve_overlay_path(_make_report(), artifacts) is None


def test_layer_overview_rows_and_table_include_model_status_and_durations() -> None:
    report = _make_report(
        layer3=Layer3Report(model="scripted-vlm", mock=True, latency_ms=180),
        durations_ms={"layer0": 12, "layer1": 3, "layer2": 45, "layer3": 250, "layer4": 1},
    )
    rows = app.layer_overview_rows(report)
    assert rows[0] == (0, app.LayerStatus.OK, 12, "")
    assert rows[3] == (
        3,
        app.LayerStatus.OK,
        250,
        "مدل scripted-vlm (شبیه‌سازی) · پاسخ VLM: ۱۸۰ میلی‌ثانیه",
    )
    assert [row[2] for row in rows] == [12, 3, 45, 250, 1]

    html = app.render_layers_table_html(report)
    assert "لایه ۳ — استخراج VLM" in html
    assert "مدل scripted-vlm (شبیه‌سازی) · پاسخ VLM: ۱۸۰ میلی‌ثانیه" in html
    assert "۲۵۰ میلی‌ثانیه" in html
    assert "fg-status-ok" in html

    failed = _make_report(
        layer2=Layer2Report(status=app.LayerStatus.ERROR),
        durations_ms={"layer0": 12, "layer1": 3, "layer2": 0, "layer3": 250, "layer4": 1},
    )
    failed_html = app.render_layers_table_html(failed)
    assert "fg-status-error" in failed_html
    assert "خطا" in failed_html


def test_weights_and_hotspots_helpers() -> None:
    report = _make_report()
    weights_html = app.render_weights_html(report)
    for label, value in (
        ("متادیتا", "۰٫۰۶"),
        ("تحلیل پیکسلی", "۰٫۳۲"),
        ("استخراج VLM", "۰٫۲۶"),
        ("ممیزی ریاضی/تاریخ", "۰٫۳۶"),
    ):
        assert label in weights_html
        assert f'<span class="fg-weight-value">{value}</span>' in weights_html

    empty_weights = app.render_weights_html(_make_report(weights_used={}))
    assert "وزنی اعمال نشد" in empty_weights

    with_hotspots = _make_report(
        layer2=Layer2Report(
            hotspots=[Hotspot(bbox=(1, 20, 300, 40), score=42.5, method="ela")],
            pixel_risk=42.5,
        )
    )
    hotspots_html = app.render_hotspots_table_html(with_hotspots)
    assert "(۱، ۲۰، ۳۰۰، ۴۰)" in hotspots_html
    assert "۴۲٫۵" in hotspots_html
    assert "ela" in hotspots_html

    empty_html = app.render_hotspots_table_html(_make_report())
    assert "ناحیه مشکوکی ثبت نشد." in empty_html


def test_metadata_and_duplicate_table_helpers_escape_and_format() -> None:
    duplicate = DuplicateCandidate(
        doc_id="doc-1",
        filename="<f>.jpg",
        hamming_distance=3,
        created_at=CREATED_AT,
    )
    report = _make_report(
        layer0=Layer0Report(
            blur_score=300.0,
            is_blurry=False,
            phash_hex="a" * 16,
            duplicate_candidates=[duplicate],
        ),
        layer1=Layer1Report(
            metadata_state=MetadataState.EDITED,
            exif={"Make": "Canon <X>", "Software": "Editor & Co"},
            xmp={"Creator": "Editor & Co"},
            editor_markers=["<b>Photoshop</b>"],
            timestamp_anomalies=[
                TimestampAnomaly(
                    field="DateTimeOriginal",
                    value="2019:01:01 00:00:00",
                    reason_fa="قدیمی‌تر از حد مجاز",
                )
            ],
        ),
    )

    summary = app.render_metadata_summary_html(report)
    assert "وضعیت متادیتا: ویرایش‌شده" in summary
    assert "نشانه ویرایش: &lt;b&gt;Photoshop&lt;/b&gt;" in summary
    assert "نشانه پیام‌رسان: ندارد" in summary

    exif_html = app.render_exif_table_html(report)
    assert "Make" in exif_html
    assert "Canon &lt;X&gt;" in exif_html
    assert "Editor &amp; Co" in exif_html

    xmp_html = app.render_xmp_table_html(report)
    assert "Creator" in xmp_html
    assert "Editor &amp; Co" in xmp_html

    anomalies_html = app.render_timestamp_anomalies_html(report)
    assert "DateTimeOriginal" in anomalies_html
    assert "2019:01:01 00:00:00" in anomalies_html
    assert "قدیمی‌تر از حد مجاز" in anomalies_html
    assert app.render_timestamp_anomalies_html(_make_report()) == ""

    duplicates_html = app.render_duplicates_table_html(report)
    assert "doc-1" in duplicates_html
    assert "&lt;f&gt;.jpg" in duplicates_html
    assert "۳" in duplicates_html
    assert "۲۰۲۶-۰۱-۰۲ ۰۳:۰۴ UTC" in duplicates_html
    assert "سند مشابهی در آرشیو پیدا نشد." in app.render_duplicates_table_html(_make_report())

    entry = ArchiveEntry(
        doc_id="doc-1",
        phash_hex="a" * 16,
        filename="f.jpg",
        created_at=CREATED_AT,
        source="ui",
    )
    archive_html = app.render_archive_table_html([entry])
    assert "doc-1" in archive_html
    assert "f.jpg" in archive_html
    assert "ui" in archive_html
    assert "آرشیو هنوز خالی است." in app.render_archive_table_html([])


def test_load_archive_entries_missing_valid_and_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "archive.json"
    assert app.load_archive_entries(path) == ([], None)

    path.write_text("{broken", encoding="utf-8")
    entries, error = app.load_archive_entries(path)
    assert entries == []
    assert error is not None
    assert "خواندن آرشیو ناموفق بود" in error

    entry = ArchiveEntry(
        doc_id="doc-1",
        phash_hex="a" * 16,
        filename="f.jpg",
        created_at=CREATED_AT,
        source="ui",
    )
    path.write_text(
        json.dumps(
            {"version": ARCHIVE_VERSION, "entries": [entry.model_dump(mode="json")]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    entries, error = app.load_archive_entries(path)
    assert error is None
    assert entries == [entry]


def test_app_initial_tabs_sidebar_and_no_optional_claim_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)

    assert not at.exception
    assert [tab.label for tab in at.tabs] == [app.TAB_EXPERT, app.TAB_LAB]

    text_keys = {widget.key for widget in at.text_input}
    assert text_keys == {"cfg_base_url", "cfg_model", "cfg_api_key"}
    assert {widget.key for widget in at.toggle} == {"cfg_mock_mode"}
    assert at.toggle(key="cfg_mock_mode").value is True
    assert at.selectbox(key="cfg_provider").disabled is True
    assert {widget.key for widget in at.slider} == {
        "cfg_blur_threshold",
        "cfg_phash_distance",
        "cfg_risk_medium",
        "cfg_risk_high",
        "cfg_risk_critical",
        "cfg_duplicate_penalty",
        "cfg_max_invoice_age_days",
    }
    assert [expander.label for expander in at.expander] == ["آستانه‌های تشخیص"]
    assert all("اطلاعات ادعا" not in expander.label for expander in at.expander)

    joined = "\n".join(item.value for item in at.markdown)
    assert "آماده تحلیل فاکتور" in joined
    assert "هنوز تحلیلی انجام نشده است" in joined
    assert len(at.code) == 0
    assert len(at.image) == 0
    assert at.button(key="analyze_button").disabled is True


def test_expert_upload_analyzes_invoice_and_renders_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)

    assert not at.exception
    button = at.button(key="analyze_button")
    assert button.label == "تحلیل فاکتور"
    assert button.disabled is True

    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", _invoice_image(), "image/jpeg")
    ).run()

    assert not at.exception
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    markdown = [item.value for item in at.markdown]
    joined = "\n".join(markdown)
    assert 'class="fg-card fg-result-card fg-decision-' in joined
    assert "تصمیم پیشنهادی" in joined
    assert "امتیاز ریسک" in joined
    assert "از ۱۰۰" in joined
    assert "fg-report" in joined
    assert "نتیجه کلی" in joined
    assert "شناسه ادعا" not in joined

    for section in (
        "خط لوله تحلیل و زمان لایه‌ها",
        "وزن‌های استفاده‌شده",
        "نواحی مشکوک (hotspots)",
        "نقشه حرارتی تلفیقی",
        "متادیتا (EXIF / XMP)",
        "سوابق تکراری و آرشیو",
        "آرشیو pHash",
    ):
        assert section in joined
    assert "JSON خام گزارش" in [expander.label for expander in at.expander]

    finding_cards = [value for value in markdown if 'class="fg-finding ' in value]
    assert 1 <= len(finding_cards) <= 3
    assert len(at.image) == 2
    assert len(at.info) == 0
    assert len(list((tmp_path / "artifacts").glob("*/overlay.png"))) == 1
    assert len(list((tmp_path / "artifacts").glob("*/heatmap.png"))) == 1

    assert len(at.code) == 1
    raw_json = at.code[0].value
    data = json.loads(raw_json)
    assert data["claim_id"] is None
    assert set(data["durations_ms"]) == {
        "layer0",
        "layer1",
        "layer2",
        "layer3",
        "layer4",
    }
    assert set(data["layer4"]["weights_used"]) <= {"l1", "l2", "l3", "l4"}
    assert data["layer3"]["mock"] is True
    assert "api_key" not in raw_json
    assert "api_key" not in joined

    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert len(entries) == 1
    assert entries[0].filename == "upload"
    assert entries[0].source == "ui"


def test_expert_sample_selection_runs_analysis_and_clears_on_input_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    samples = tmp_path / "samples"
    samples.mkdir()
    (samples / "demo_invoice.png").write_bytes(_invoice_image("PNG"))

    at = _run_app(monkeypatch, tmp_path)
    at.radio(key="source_mode").set_value(app.SOURCE_SAMPLE).run()

    assert not at.exception
    assert at.selectbox(key="sample_choice").options == ["demo_invoice.png"]
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    assert len(at.image) == 2
    assert any("fg-report" in item.value for item in at.markdown)
    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert [entry.filename for entry in entries] == ["demo_invoice.png"]

    at.run()
    assert not at.exception
    assert any('class="fg-card fg-result-card' in item.value for item in at.markdown)
    assert len(at.code) == 1

    at.radio(key="source_mode").set_value(app.SOURCE_UPLOAD).run()
    assert not at.exception
    assert app.STATE_REPORT not in at.session_state
    assert not any('class="fg-card fg-result-card' in item.value for item in at.markdown)
    assert any("هنوز تحلیلی انجام نشده است" in item.value for item in at.markdown)
    assert len(at.code) == 0


def test_expert_sample_mode_without_samples_shows_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.radio(key="source_mode").set_value(app.SOURCE_SAMPLE).run()

    assert not at.exception
    assert len(at.warning) == 1
    assert "پوشه samples پیدا نشد" in at.warning[0].value
    assert not any(widget.key == "sample_choice" for widget in at.selectbox)
    assert at.button(key="analyze_button").disabled is True


def test_expert_invalid_image_shows_error_without_side_effects(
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


def test_expert_real_mode_without_api_key_fails_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.toggle(key="cfg_mock_mode").set_value(False).run()
    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", _invoice_image(), "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 1
    assert "تحلیل انجام نشد" in at.error[0].value
    assert app.STATE_REPORT not in at.session_state
    assert len(at.code) == 0
    assert not (tmp_path / "data" / "archive.json").exists()
    assert not (tmp_path / "artifacts").exists()


def test_sidebar_controls_update_session_and_never_leak_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    gemini = app.PROVIDER_PRESETS[app.PROVIDER_GEMINI]
    groq = app.PROVIDER_PRESETS[app.PROVIDER_GROQ]

    at.toggle(key="cfg_mock_mode").set_value(False).run()
    assert not at.exception
    assert at.selectbox(key="cfg_provider").disabled is False
    assert at.session_state["cfg_base_url"] == gemini["base_url"]
    assert at.session_state["cfg_model"] == gemini["model"]

    at.selectbox(key="cfg_provider").set_value(app.PROVIDER_GROQ).run()
    assert not at.exception
    assert at.session_state["cfg_base_url"] == groq["base_url"]
    assert at.session_state["cfg_model"] == groq["model"]
    assert at.text_input(key="cfg_base_url").value == groq["base_url"]

    secret = "sk-test-secret-123"
    at.text_input(key="cfg_api_key").set_value(secret).run()
    assert not at.exception
    assert at.session_state["cfg_api_key"] == secret
    joined = "\n".join(item.value for item in at.markdown)
    assert secret not in joined
    assert "VLM واقعی فعال است" in joined
    assert "کلید API در حافظه همین نشست ثبت شده است." in joined

    at.slider(key="cfg_blur_threshold").set_value(120.0)
    at.slider(key="cfg_phash_distance").set_value(5)
    at.slider(key="cfg_risk_medium").set_value(20.0)
    at.slider(key="cfg_risk_high").set_value(45.0)
    at.slider(key="cfg_risk_critical").set_value(70.0)
    at.slider(key="cfg_duplicate_penalty").set_value(15.0)
    at.slider(key="cfg_max_invoice_age_days").set_value(365)
    at.run()
    assert not at.exception
    assert at.session_state["cfg_blur_threshold"] == 120.0
    assert at.session_state["cfg_phash_distance"] == 5
    assert at.session_state["cfg_risk_medium"] == 20.0
    assert at.session_state["cfg_risk_high"] == 45.0
    assert at.session_state["cfg_risk_critical"] == 70.0
    assert at.session_state["cfg_duplicate_penalty"] == 15.0
    assert at.session_state["cfg_max_invoice_age_days"] == 365

    at.toggle(key="cfg_mock_mode").set_value(True).run()
    assert not at.exception
    assert at.selectbox(key="cfg_provider").disabled is True
    assert "VLM شبیه‌سازی‌شده فعال است" in "\n".join(
        item.value for item in at.markdown
    )

    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", _invoice_image(), "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()
    assert not at.exception
    assert len(at.error) == 0
    assert len(at.code) == 1
    assert secret not in at.code[0].value
    assert "api_key" not in at.code[0].value
    assert secret not in "\n".join(item.value for item in at.markdown)


def test_lab_tab_renders_injected_report_details_and_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    run_dir = tmp_path / "artifacts" / "run-lab"
    run_dir.mkdir(parents=True)
    (run_dir / "heatmap.png").write_bytes(_invoice_image("PNG"))
    (run_dir / "overlay.png").write_bytes(_invoice_image("PNG"))

    report = _make_report(
        run_id="run-lab",
        layer0=Layer0Report(
            blur_score=250.0,
            is_blurry=True,
            phash_hex="b" * 16,
            duplicate_candidates=[
                DuplicateCandidate(
                    doc_id="doc-old",
                    filename="old.jpg",
                    hamming_distance=3,
                    created_at=CREATED_AT,
                )
            ],
        ),
        layer1=Layer1Report(
            metadata_state=MetadataState.EDITED,
            exif={"Make": "Canon <X>"},
            xmp={"Creator": "Editor & Co"},
            editor_markers=["Photoshop"],
            messenger_markers=["WhatsApp"],
            timestamp_anomalies=[
                TimestampAnomaly(
                    field="DateTimeOriginal",
                    value="2019:01:01 00:00:00",
                    reason_fa="قدیمی‌تر از حد مجاز",
                )
            ],
        ),
        layer2=Layer2Report(
            heatmap_path="artifacts/run-lab/heatmap.png",
            overlay_path="artifacts/run-lab/overlay.png",
            hotspots=[Hotspot(bbox=(1, 20, 300, 40), score=42.5, method="ela")],
            pixel_risk=42.5,
        ),
        layer3=Layer3Report(model="scripted-vlm", mock=True, latency_ms=180),
        durations_ms={"layer0": 12, "layer1": 3, "layer2": 45, "layer3": 250, "layer4": 1},
        findings=[
            _finding(
                "L1_EDITOR_MARKER",
                Severity.HIGH,
                layer=1,
                title="نشانه ویرایش",
                detail="جزئیات",
            )
        ],
    )
    at.session_state[app.STATE_REPORT] = report
    at.session_state[app.STATE_ARTIFACTS_DIR] = str(tmp_path / "artifacts")
    at.run()

    assert not at.exception
    assert len(at.error) == 0
    joined = "\n".join(item.value for item in at.markdown)
    for expected in (
        "خط لوله تحلیل و زمان لایه‌ها",
        "لایه ۳ — استخراج VLM",
        "مدل scripted-vlm (شبیه‌سازی) · پاسخ VLM: ۱۸۰ میلی‌ثانیه",
        "۲۵۰ میلی‌ثانیه",
        "وزن‌های استفاده‌شده",
        "۰٫۳۶",
        "نواحی مشکوک (hotspots)",
        "(۱، ۲۰، ۳۰۰، ۴۰)",
        "۴۲٫۵",
        "ela",
        "نقشه حرارتی تلفیقی",
        "نشانه ویرایش: Photoshop",
        "نشانه پیام‌رسان: WhatsApp",
        "ناهنجاری‌های زمانی",
        "قدیمی‌تر از حد مجاز",
        "Canon &lt;X&gt;",
        "Editor &amp; Co",
        "doc-old",
        "old.jpg",
        "آرشیو هنوز خالی است.",
    ):
        assert expected in joined

    assert len(at.image) == 2
    assert len(at.code) == 1
    raw = at.code[0].value
    data = json.loads(raw)
    assert data["run_id"] == "run-lab"
    assert data["layer2"]["hotspots"][0]["method"] == "ela"
    assert data["layer4"]["weights_used"]["l4"] == 0.36
    assert "api_key" not in raw
    assert "JSON خام گزارش" in [expander.label for expander in at.expander]


def test_lab_tab_warns_when_archive_is_corrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "archive.json").write_text("{broken", encoding="utf-8")
    at.session_state[app.STATE_REPORT] = _make_report()
    at.run()

    assert not at.exception
    assert len(at.warning) == 1
    assert "خواندن آرشیو ناموفق بود" in at.warning[0].value
