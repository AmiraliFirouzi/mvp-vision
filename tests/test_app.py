from __future__ import annotations

import importlib.util
import io
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image, ImageDraw
from streamlit.testing.v1 import AppTest

from fraudguard.archive import PhashArchive
from fraudguard.report import ReportComposer
from fraudguard.schemas import (
    AnalysisReport,
    Decision,
    Finding,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    MetadataState,
    RiskLevel,
    Severity,
)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"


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
    layer2: Layer2Report | None = None,
) -> AnalysisReport:
    layer0 = Layer0Report(blur_score=300.0, is_blurry=False, phash_hex="a" * 16)
    layer1 = Layer1Report(metadata_state=MetadataState.STRIPPED_UNKNOWN)
    layer2_report = layer2 if layer2 is not None else Layer2Report()
    layer3 = Layer3Report(model="scripted-vlm", mock=False)
    layer4 = Layer4Report(
        math_ok=True,
        date_valid=True,
        weights_used={"l1": 0.06, "l2": 0.32, "l3": 0.26, "l4": 0.36},
        risk_score=risk_score,
        risk_level=risk_level,
        decision=decision,
        findings=list(findings or []),
    )
    collected = list(findings or [])
    plain_report = ReportComposer().compose(
        layer0=layer0,
        layer1=layer1,
        layer2=layer2_report,
        layer3=layer3,
        layer4=layer4,
        claim_id="CLM-UI",
    )
    return AnalysisReport(
        run_id=run_id,
        claim_id="CLM-UI",
        layer0=layer0,
        layer1=layer1,
        layer2=layer2_report,
        layer3=layer3,
        layer4=layer4,
        findings=collected,
        risk_score=risk_score,
        risk_level=risk_level,
        decision=decision,
        plain_report_fa=plain_report,
        durations_ms={"layer0": 1, "layer1": 1, "layer2": 1, "layer3": 1, "layer4": 1},
    )


def _run_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AppTest:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_MODE", "true")
    return AppTest.from_file(str(APP_PATH), default_timeout=30).run()


def test_parse_declared_total_handles_digits_units_and_blank() -> None:
    assert app.parse_declared_total("") is None
    assert app.parse_declared_total("   ") is None
    assert app.parse_declared_total("250000") == Decimal("250000")
    assert app.parse_declared_total("۱۲۵٬۰۰۰٫۵۰ ریال") == Decimal("125000.50")
    assert app.parse_declared_total("125000.50") == Decimal("125000.50")
    assert app.parse_declared_total("٢٥٠٠٠٠ تومان") == Decimal("250000")

    with pytest.raises(ValueError, match="نامعتبر"):
        app.parse_declared_total("بیست هزار")


def test_parse_declared_date_accepts_jalali_and_gregorian() -> None:
    assert app.parse_declared_date("") is None
    assert app.parse_declared_date("  ") is None
    assert app.parse_declared_date("۱۴۰۵/۰۹/۲۶") == "1405/09/26"
    assert app.parse_declared_date("2026-12-17") == "2026-12-17"
    assert app.parse_declared_date(" 2026/12/17 ") == "2026/12/17"

    with pytest.raises(ValueError, match="نامعتبر"):
        app.parse_declared_date("1405/13/40")
    with pytest.raises(ValueError, match="نامعتبر"):
        app.parse_declared_date("17-12-2026")


def test_normalize_claim_id() -> None:
    assert app.normalize_claim_id(None) is None
    assert app.normalize_claim_id("   ") is None
    assert app.normalize_claim_id("  CLM-100  ") == "CLM-100"


def test_build_request_maps_sources_and_claim_fields() -> None:
    uploaded = app.build_request(
        uploaded_bytes=b"image-bytes",
        declared_total=Decimal("250000"),
        declared_date="1405/09/26",
        claim_id="CLM-1",
    )
    assert uploaded.file_bytes == b"image-bytes"
    assert uploaded.file_path is None
    assert uploaded.declared_total == Decimal("250000")
    assert uploaded.declared_date == "1405/09/26"
    assert uploaded.claim_id == "CLM-1"

    sample = app.build_request(sample_path=Path("samples/a.jpg"))
    assert sample.file_path == Path("samples/a.jpg")
    assert sample.file_bytes is None
    assert sample.declared_total is None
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

        assert f'class="fg-card {css_class}"' in card
        assert f'<div class="fg-decision">{label}</div>' in card
        assert f"سطح ریسک: <b>{risk_fa}</b>" in card
        assert "امتیاز ریسک: <b>۸٫۴۴</b> از ۱۰۰" in card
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


def test_resolve_overlay_path_prefers_artifacts_dir_and_handles_missing(
    tmp_path: Path,
) -> None:
    artifacts = tmp_path / "artifacts"
    run_dir = artifacts / "run-1"
    run_dir.mkdir(parents=True)
    overlay = run_dir / "overlay.png"
    overlay.write_bytes(b"png")

    report = _make_report(
        run_id="run-1",
        layer2=Layer2Report(overlay_path="artifacts/run-1/overlay.png"),
    )
    assert app.resolve_overlay_path(report, artifacts) == overlay

    missing = _make_report(
        run_id="run-2",
        layer2=Layer2Report(overlay_path="artifacts/run-2/overlay.png"),
    )
    assert app.resolve_overlay_path(missing, artifacts) is None
    assert app.resolve_overlay_path(_make_report(), artifacts) is None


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
    )
    at.text_input(key="claim_id").set_value("CLM-UI-1")
    at.text_input(key="declared_total").set_value("۲۵۰٬۰۰۰ ریال")
    at.text_input(key="declared_date").set_value("۱۴۰۵/۰۹/۲۶")
    at.run()

    assert not at.exception
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    markdown = [item.value for item in at.markdown]
    joined = "\n".join(markdown)
    assert 'class="fg-card fg-decision-' in joined
    assert "تصمیم پیشنهادی" in joined
    assert "امتیاز ریسک:" in joined
    assert "از ۱۰۰" in joined
    assert "fg-report" in joined
    assert "نتیجه کلی" in joined
    assert "شناسه ادعا: CLM-UI-1" in joined

    finding_cards = [value for value in markdown if 'class="fg-finding ' in value]
    assert 1 <= len(finding_cards) <= 3
    assert len(at.image) == 1
    assert len(at.info) == 0
    assert len(list((tmp_path / "artifacts").glob("*/overlay.png"))) == 1

    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert len(entries) == 1
    assert entries[0].filename == "upload"
    assert entries[0].source == "ui"


def test_expert_sample_selection_runs_analysis(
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
    assert len(at.image) == 1
    assert any("fg-report" in item.value for item in at.markdown)
    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert [entry.filename for entry in entries] == ["demo_invoice.png"]


def test_expert_sample_mode_without_samples_shows_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.radio(key="source_mode").set_value(app.SOURCE_SAMPLE).run()

    assert not at.exception
    assert len(at.warning) == 1
    assert "پوشه samples پیدا نشد" in at.warning[0].value
    assert len(at.selectbox) == 0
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
    assert not (tmp_path / "data" / "archive.json").exists()
    assert not (tmp_path / "artifacts").exists()


def test_expert_invalid_declared_total_shows_input_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", _invoice_image(), "image/jpeg")
    )
    at.text_input(key="declared_total").set_value("بیست هزار")
    at.run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 1
    assert "ورودی نامعتبر است" in at.error[0].value
    assert "نامعتبر" in at.error[0].value
    assert not (tmp_path / "data" / "archive.json").exists()
    assert not (tmp_path / "artifacts").exists()
