from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import tempfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image, ImageDraw
from streamlit.testing.v1 import AppTest

from fraudguard.archive import ARCHIVE_VERSION, PhashArchive
from fraudguard.config import Settings
from fraudguard.logs import LOG_FILE_NAME
from fraudguard.report import ReportComposer
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisStatus,
    ArchiveEntry,
    AuditCheck,
    CheckStatus,
    DocumentType,
    DuplicateCandidate,
    EvidenceItem,
    EvidenceKind,
    EvidencePackage,
    Finding,
    Hotspot,
    InternalPriority,
    InternalResult,
    InternalVerdict,
    InvoiceExtraction,
    InvoiceItem,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    Layer3Report,
    Layer4Report,
    MetadataState,
    PublicResult,
    PublicStatus,
    ReviewAssessment,
    Severity,
    TimestampAnomaly,
    VerificationStatus,
    VLMReviewResult,
)
from fraudguard.vlm import factory as vlm_factory_module
from fraudguard.vlm.base import VLMClient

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


def _invoice_image(fmt: str = "JPEG", *, photoshop: bool = False) -> bytes:
    img = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(6):
        y = 50 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
        draw.rectangle([30, y - 14, 120, y - 4], fill="black")
    buffer = io.BytesIO()
    if fmt == "JPEG":
        kwargs: dict[str, object] = {"quality": 95}
        if photoshop:
            exif = Image.Exif()
            exif[305] = "Adobe Photoshop 2024"
            kwargs["exif"] = exif
        img.save(buffer, format="JPEG", **kwargs)
    else:
        img.save(buffer, format=fmt)
    return buffer.getvalue()


def _fake_payload() -> str:
    return json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "A-123",
                "issue_date_raw": date.today().isoformat(),
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "2",
                        "unit_price": "100000",
                        "line_total": "250000",
                    }
                ],
                "declared_total": "250000",
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
            "field_metadata": {
                "payable_total": {
                    "value_raw": "250000",
                    "value_normalized": "250000",
                    "bbox_normalized": [0.2, 0.8, 0.5, 0.08],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            },
        },
        ensure_ascii=False,
    )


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
    public_status: PublicStatus = PublicStatus.UNDER_REVIEW,
    internal_verdict: InternalVerdict = InternalVerdict.SUSPICIOUS,
    internal_priority: InternalPriority = InternalPriority.MEDIUM,
    analysis_status: AnalysisStatus = AnalysisStatus.COMPLETE,
    evidence_coverage: float = 0.9,
    findings: list[Finding] | None = None,
    layer0: Layer0Report | None = None,
    layer1: Layer1Report | None = None,
    layer2: Layer2Report | None = None,
    layer3: Layer3Report | None = None,
    durations_ms: dict[str, int] | None = None,
) -> AnalysisReport:
    layer0_report = layer0 or Layer0Report(
        blur_score=300.0, is_blurry=False, phash_hex="a" * 16
    )
    layer1_report = layer1 or Layer1Report(metadata_state=MetadataState.STRIPPED_UNKNOWN)
    layer2_report = layer2 if layer2 is not None else Layer2Report()
    layer3_report = layer3 or Layer3Report(model="scripted-vlm", mock=False)
    layer4 = Layer4Report(
        math_ok=True,
        date_valid=True,
        findings=list(findings or []),
    )
    public_result = PublicResult(
        status=public_status,
        message_fa="پیام امن.",
        analysis_id=run_id,
    )
    internal_result = InternalResult(
        verdict=internal_verdict,
        priority=internal_priority,
        review_required=internal_verdict is not InternalVerdict.NO_SIGNIFICANT_SIGNAL,
        analysis_status=analysis_status,
        evidence_coverage=evidence_coverage,
        conflicts=[{"type": "sample"}] if internal_verdict is InternalVerdict.SUSPICIOUS else [],
    )
    plain_report = ReportComposer().compose(
        layer0=layer0_report,
        layer1=layer1_report,
        layer2=layer2_report,
        layer3=layer3_report,
        layer4=layer4,
        public_result=public_result,
        internal_result=internal_result,
    )
    return AnalysisReport(
        run_id=run_id,
        layer0=layer0_report,
        layer1=layer1_report,
        layer2=layer2_report,
        layer3=layer3_report,
        layer4=layer4,
        findings=list(findings or []),
        plain_report_fa=plain_report,
        durations_ms=durations_ms
        or {"layer0": 1, "layer1": 1, "layer2": 1, "layer3": 1, "layer4": 1},
        public_result=public_result,
        internal_result=internal_result,
    )


def _run_app(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    dotenv: str | None = None,
    real_client_response: str | None = None,
    real_client_capture: dict[str, object] | None = None,
) -> AppTest:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("FRAUDGUARD_"):
            monkeypatch.delenv(name, raising=False)
    if dotenv is not None:
        (tmp_path / ".env").write_text(dotenv, encoding="utf-8")
    if real_client_response is not None:

        class _ScriptedRealClient(VLMClient):
            is_mock = False

            def __init__(
                self,
                *,
                base_url: str,
                api_key: str,
                model: str,
                timeout: float = 60.0,
                max_retries: int = 1,
                max_tokens: int = 2048,
                client: object | None = None,
            ) -> None:
                if real_client_capture is not None:
                    real_client_capture.update(
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                        timeout=timeout,
                        max_retries=max_retries,
                        max_tokens=max_tokens,
                    )
                self.model = model

            def complete(
                self,
                *,
                image_bytes: bytes,
                mime_type: str,
                system_prompt: str,
                user_prompt: str,
            ) -> str:
                return real_client_response

        monkeypatch.setattr(
            vlm_factory_module, "OpenAICompatibleVLMClient", _ScriptedRealClient
        )
    return AppTest.from_file(str(APP_PATH), default_timeout=30).run()


def _write_mock_sidecar(
    directory: Path,
    image_bytes: bytes,
    payload: str | None = None,
    *,
    review: dict[str, object] | None = None,
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(image_bytes).hexdigest()
    (directory / f"{digest}.vlm-a.mock.json").write_text(
        payload or _fake_payload(), encoding="utf-8"
    )
    from fraudguard.pipeline import run_analysis
    from fraudguard.policy import _strong_evidence_groups
    from fraudguard.schemas import AnalysisRequest as _AnalysisRequest
    from fraudguard.vlm.review_input import stable_review_key

    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            _env_file=None,
            vlm_mock_mode=True,
            vlm_mock_sidecar_dir=directory,
            vlm_review_enabled=False,
            artifacts_dir=Path(tmp) / "artifacts",
            archive_path=Path(tmp) / "archive.json",
        )
        seed = run_analysis(
            _AnalysisRequest(file_bytes=image_bytes),
            settings=settings,
            run_id="seed-ui-sidecar",
        )
        package = seed.evidence_package
        assert package is not None
        key = stable_review_key(package)
        if review is None:
            groups = _strong_evidence_groups(package)
            if groups:
                review = {
                    "assessment": "SUSPICIOUS",
                    "summary_fa": "شواهد مالی یا متادیتای سند مشکوک است و نیاز به بررسی دارد.",
                    "key_evidence_ids": [ids[0] for ids in groups.values()],
                    "conflicts": [],
                    "missing_evidence": [],
                    "recommended_public_action": "UNDER_REVIEW",
                    "recommended_internal_priority": "MEDIUM",
                }
            else:
                review = {
                    "assessment": "NO_SIGNIFICANT_SIGNAL",
                    "summary_fa": "در بررسی شواهد و سند نشانهٔ قابل توجهی مشاهده نشد.",
                    "key_evidence_ids": [],
                    "conflicts": [],
                    "missing_evidence": [],
                    "recommended_public_action": "NO_SIGNIFICANT_SIGNAL",
                    "recommended_internal_priority": "LOW",
                }
    (directory / f"{key}.vlm-b.mock.json").write_text(
        json.dumps(review, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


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
    raise AssertionError("JSON report code block not found")


def _log_text(tmp_path: Path) -> str:
    path = tmp_path / "logs" / LOG_FILE_NAME
    assert path.is_file()
    return path.read_text(encoding="utf-8")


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


def test_claim_input_parsing_and_build_request_with_claims() -> None:
    assert app.parse_claim_total(None) is None
    assert app.parse_claim_total("   ") is None
    assert app.parse_claim_total("۲۵۰٬۰۰۰ ریال") == Decimal("250000")
    with pytest.raises(ValueError, match="مبلغ ادعاشده"):
        app.parse_claim_total("نامشخص")
    assert app.normalize_claim_date(None) is None
    assert app.normalize_claim_date("   ") is None
    assert app.normalize_claim_date(" 1405/09/26 ") == "1405/09/26"

    request = app.build_request(
        uploaded_bytes=b"image-bytes",
        declared_total=Decimal("250000"),
        declared_date="1405/09/26",
    )
    assert request.declared_total == Decimal("250000")
    assert request.declared_date == "1405/09/26"
    sample = app.build_request(
        sample_path=Path("samples/a.jpg"),
        declared_total=Decimal("100"),
    )
    assert sample.declared_total == Decimal("100")
    assert sample.declared_date is None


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


def test_build_settings_loads_dotenv_and_env_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith("FRAUDGUARD_"):
            monkeypatch.delenv(name, raising=False)

    defaults = app.build_settings()
    assert defaults.vlm_mock_mode is True
    assert defaults.vlm_api_key is None

    (tmp_path / ".env").write_text(
        "FRAUDGUARD_VLM_MOCK_MODE=false\n"
        "FRAUDGUARD_VLM_BASE_URL=https://example.invalid/v1\n"
        "FRAUDGUARD_VLM_API_KEY=dotenv-secret-key\n"
        "FRAUDGUARD_VLM_MODEL=gemini-from-dotenv\n",
        encoding="utf-8",
    )
    loaded = app.build_settings()
    assert loaded.vlm_mock_mode is False
    assert loaded.vlm_base_url == "https://example.invalid/v1"
    assert loaded.vlm_api_key == "dotenv-secret-key"
    assert loaded.vlm_model == "gemini-from-dotenv"

    monkeypatch.setenv("FRAUDGUARD_VLM_MODEL", "model-from-env")
    assert app.build_settings().vlm_model == "model-from-env"


def test_render_mode_notice_for_mock_real_missing_and_no_key_leak() -> None:
    mock = Settings(_env_file=None, vlm_mock_mode=True, vlm_api_key="sk-secret-value")
    mock_html = app.render_mode_notice_html(mock)
    assert "حالت شبیه‌سازی فعال است" in mock_html
    assert "sk-secret-value" not in mock_html

    real = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_model="model<&>",
        vlm_api_key="sk-never-print-this",
    )
    real_html = app.render_mode_notice_html(real)
    assert "fg-mode-note" in real_html
    assert "fg-mode-warn" not in real_html
    assert "حالت واقعی فعال است" in real_html
    assert "model&lt;&amp;&gt;" in real_html
    assert "sk-never-print-this" not in real_html

    missing = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="",
        vlm_model="gemini-test",
        vlm_api_key=None,
    )
    missing_html = app.render_mode_notice_html(missing)
    assert "fg-mode-warn" in missing_html
    assert "FRAUDGUARD_VLM_BASE_URL" in missing_html
    assert "FRAUDGUARD_VLM_API_KEY" in missing_html
    assert "FRAUDGUARD_VLM_MODEL" not in missing_html

    role_scoped = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_model="base-model",
        vlm_api_key="sk-never-print-this",
        vlm_a_model="strong<&>",
        vlm_b_model="cheap-model",
    )
    role_html = app.render_mode_notice_html(role_scoped)
    assert "fg-mode-warn" not in role_html
    assert "مدل VLM-A" in role_html
    assert "مدل VLM-B" in role_html
    assert "strong&lt;&amp;&gt;" in role_html
    assert "cheap-model" in role_html
    assert "sk-never-print-this" not in role_html


def test_policy_card_maps_all_internal_verdicts_and_persian_coverage() -> None:
    cases = [
        (
            InternalVerdict.NO_SIGNIFICANT_SIGNAL,
            "fg-decision-approve",
            "بدون نشانهٔ قابل توجه",
        ),
        (InternalVerdict.SUSPICIOUS, "fg-decision-review", "مشکوک"),
        (
            InternalVerdict.HIGH_SUSPICION,
            "fg-decision-reject",
            "مشکوک شدید",
        ),
        (InternalVerdict.INCONCLUSIVE, "fg-decision-inspect", "نامشخص"),
        (InternalVerdict.ANALYSIS_FAILED, "fg-decision-inspect", "تحلیل ناموفق"),
    ]
    for verdict, css_class, label in cases:
        report = _make_report(
            internal_verdict=verdict,
            evidence_coverage=0.875,
        )
        card = app.render_decision_card_html(report)

        assert f'class="fg-card fg-result-card {css_class}"' in card
        assert f'<div class="fg-decision">{label}</div>' in card
        assert "اولویت بررسی:" in card
        assert "وضعیت تحلیل:" in card
        assert '<div class="fg-score-value">۸۸<span>٪</span></div>' in card
        assert '<div class="fg-score-fill" style="width: 88%"></div>' in card
        assert "تصمیم نهایی با بازبین انسانی" in card
        assert "تصمیم پیشنهادی" not in card
        assert "امتیاز ریسک" not in card
        assert "fg-risk-" not in card


def test_finding_card_escapes_text_and_marks_severity() -> None:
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


def test_finding_card_shows_humanized_labels_and_location() -> None:
    card = app.render_finding_card_html(
        Finding(
            code="L4_PAYMENT_ROLE_SWAP_SUSPECTED",
            severity=Severity.MEDIUM,
            title_fa="احتمال جابه‌جایی",
            detail_fa="مقادیر insurance_share و patient_copay بررسی شود.",
            evidence={},
            layer=4,
        )
    )
    assert "سهم بیمه‌گر" in card
    assert "سهم بیمار" in card
    assert "insurance_share" not in card
    assert "محل تقریبی: سهم بیمه‌گر و سهم بیمار در بخش جمع‌بندی سند" in card

    escaped = app.render_finding_card_html(
        Finding(
            code="L3_NAME_FONT_MISMATCH",
            severity=Severity.HIGH,
            title_fa="ناهمگونی فونت",
            detail_fa="فونت نام متفاوت است.",
            evidence={"location_hint": "<b>خط 7</b>"},
            layer=3,
        )
    )
    assert "&lt;b&gt;خط 7&lt;/b&gt;" in escaped
    assert "<b>خط 7</b>" not in escaped


def test_resolve_typography_artifact_paths(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    typography_dir = artifacts / "run-typography" / "typography"
    typography_dir.mkdir(parents=True)
    pair = typography_dir / "pair.png"
    contact = typography_dir / "contact_sheet.png"
    pair.write_bytes(b"png")
    contact.write_bytes(b"png")
    finding = Finding(
        code="L3_NAME_FONT_MISMATCH",
        severity=Severity.HIGH,
        title_fa="ناهمگونی فونت",
        detail_fa="فونت نام متفاوت است.",
        layer=3,
    )
    report = _make_report(run_id="run-typography", findings=[finding])

    assert app.resolve_typography_artifact_paths(report, artifacts) == (pair, contact)
    assert app.resolve_typography_artifact_paths(
        _make_report(run_id="run-typography", findings=[]), artifacts
    ) == (None, None)
    assert app.resolve_typography_artifact_paths(
        _make_report(run_id="missing-run", findings=[finding]), artifacts
    ) == (None, None)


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
    assert "لایه ۳ — VLM-A (استخراج)" in html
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


def test_hotspots_helper() -> None:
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


def test_app_initial_layout_has_no_settings_controls_and_shows_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)

    assert not at.exception
    assert [tab.label for tab in at.tabs] == [
        app.TAB_UPLOAD,
        app.TAB_REVIEW,
        app.TAB_TECHNICAL,
    ]
    assert len(at.toggle) == 0
    assert len(at.slider) == 0
    assert len(at.selectbox) == 0
    assert {
        item.label: item.value for item in at.text_input
    } == {
        "مبلغ ادعاشده توسط بیمه‌گذار": "",
        "تاریخ حادثه/ادعا": "",
    }

    expander_labels = [expander.label for expander in at.expander]
    assert "لاگ سیستم" in expander_labels
    assert "اطلاعات ادعای بیمه‌گذار (اختیاری)" in expander_labels
    assert all("آستانه" not in label for label in expander_labels)

    joined = _markdown(at)
    assert "حالت شبیه‌سازی فعال است" in joined
    assert "مراحل بررسی" in joined
    assert "هنوز تحلیلی انجام نشده است" in joined
    assert "هنوز نتیجه‌ای برای بررسی ثبت نشده است" in joined
    assert at.button(key="analyze_button").disabled is True
    assert len(at.image) == 0
    assert len(at.code) == 1
    assert "dashboard start mock=True" in at.code[0].value

    log_text = _log_text(tmp_path)
    assert "dashboard start mock=True" in log_text
    assert "api_key_set=False" in log_text


def test_upload_mock_analyzes_and_renders_verdict_all_reasons_and_lab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    image_bytes = _invoice_image()
    _write_mock_sidecar(tmp_path / "samples", image_bytes)

    button = at.button(key="analyze_button")
    assert button.label == "بررسی فاکتور"
    assert button.disabled is True

    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", image_bytes, "image/jpeg")
    ).run()

    assert not at.exception
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    joined = _markdown(at)
    raw_json, data = _json_code(at)

    assert 'class="fg-card fg-result-card fg-decision-' in joined
    assert "نتیجهٔ سیاست واحد تحلیل" in joined
    assert "مشکوک" in joined
    assert "امتیاز ریسک" not in joined
    assert "تصمیم پیشنهادی" not in joined
    assert "fg-report" in joined
    assert "شواهد مالی یا متادیتای سند مشکوک است" in joined
    assert "شناسه ادعا" not in joined
    assert "دلایل و یافته‌ها" in joined

    for section in (
        "خط لوله تحلیل (از کیفیت تصویر تا VLM-B)",
        "VLM-A — استخراج",
        "ممیزی قطعی پایتون",
        "VLM-B — تحلیل نهایی شواهد",
        "نواحی مشکوک (hotspots)",
        "نقشه حرارتی تلفیقی",
        "متادیتا (EXIF / XMP)",
        "سوابق تکراری و آرشیو",
        "آرشیو pHash",
    ):
        assert section in joined
    assert "وزن‌های استفاده‌شده" not in joined
    expander_labels = [expander.label for expander in at.expander]
    assert "JSON خام گزارش" in expander_labels
    assert "لاگ سیستم" in expander_labels

    finding_cards = [item.value for item in at.markdown if 'class="fg-finding ' in item.value]
    assert len(finding_cards) == len(data["findings"])
    assert len(finding_cards) >= 1

    assert "وضعیت درخواست شما" in joined
    assert "کد پیگیری" in joined
    assert "fg-public-card" in joined
    assert "fg-internal-strip" in joined
    assert "امتیاز تحلیل‌گرهای پیکسلی" in joined
    assert "فهرست شواهد تحلیل‌گرها" in expander_labels
    assert len(at.image) == 3
    assert len(at.info) == 0
    assert len(list((tmp_path / "artifacts").glob("*/overlay.png"))) == 1
    assert len(list((tmp_path / "artifacts").glob("*/heatmap.png"))) == 1

    assert data["claim_id"] is None
    assert set(data["durations_ms"]) == {
        "layer0",
        "layer1",
        "layer2",
        "layer3",
        "layer4",
    }
    assert not any(
        key in data for key in ("decision", "risk_score", "risk_level")
    )
    assert "weights_used" not in data["layer4"]
    assert data["public_result"]["status"] == "UNDER_REVIEW"
    assert data["internal_result"]["verdict"] == "SUSPICIOUS"
    assert data["policy_version"] == "policy-v2"
    assert data["vlm_review"] is not None
    assert data["vlm_review"]["assessment"] == "SUSPICIOUS"
    assert data["vlm_review_model"] == "mock-vlm"
    assert data["vlm_review_mock"] is True
    assert data["layer3"]["mock"] is True
    assert "api_key" not in raw_json
    assert "api_key" not in joined

    entries = PhashArchive(tmp_path / "data" / "archive.json").entries()
    assert len(entries) == 1
    assert entries[0].filename == "upload"
    assert entries[0].source == "ui"

    log_text = _log_text(tmp_path)
    assert f"analysis done run_id={data['run_id']}" in log_text
    assert "api_key_set=False" in log_text
    assert at.code[-1].value in log_text


def test_claim_amount_mismatch_in_ui_yields_policy_suspicion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-claim-secret-123456"
    dotenv = (
        "FRAUDGUARD_VLM_MOCK_MODE=false\n"
        "FRAUDGUARD_VLM_BASE_URL=https://example.invalid/v1\n"
        f"FRAUDGUARD_VLM_API_KEY={secret}\n"
        "FRAUDGUARD_VLM_MODEL=gemini-test-model\n"
    )
    payload = json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "A-123",
                "issue_date_raw": date.today().isoformat(),
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "1",
                        "unit_price": "250000",
                        "line_total": "250000",
                    }
                ],
                "declared_total": "250000",
                "stamps": [],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )
    at = _run_app(
        monkeypatch, tmp_path, dotenv=dotenv, real_client_response=payload
    )
    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", _invoice_image(), "image/jpeg")
    ).run()
    assert at.text_input(key="claim_total_input").value == ""
    assert at.text_input(key="claim_date_input").value == ""

    at.text_input(key="claim_total_input").set_value("300,000").run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    raw_json, data = _json_code(at)
    codes = {finding["code"] for finding in data["findings"]}
    assert "L4_CLAIM_TOTAL_MISMATCH" in codes
    assert data["public_result"]["status"] == "UNDER_REVIEW"
    assert data["internal_result"]["verdict"] == "SUSPICIOUS"
    assert "decision" not in data
    joined = _markdown(at)
    assert "مشکوک" in joined
    assert "مشکوک به تقلب" not in joined
    assert "L4_CLAIM_TOTAL_MISMATCH" in joined
    assert secret not in raw_json
    assert secret not in joined


def test_sample_selection_persists_result_and_clears_on_input_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    samples = tmp_path / "samples"
    samples.mkdir()
    sample_bytes = _invoice_image("PNG")
    (samples / "demo_invoice.png").write_bytes(sample_bytes)
    _write_mock_sidecar(samples, sample_bytes)

    at = _run_app(monkeypatch, tmp_path)
    at.radio(key="source_mode").set_value(app.SOURCE_SAMPLE).run()

    assert not at.exception
    assert at.selectbox(key="sample_choice").options == ["demo_invoice.png"]
    assert at.button(key="analyze_button").disabled is False

    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    assert len(at.image) == 3
    assert any("fg-report" in item.value for item in at.markdown)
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
    assert len(at.code) == 1
    assert "dashboard start" in at.code[0].value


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


def test_real_mode_missing_key_shows_actionable_env_var_and_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dotenv = (
        "FRAUDGUARD_VLM_MOCK_MODE=false\n"
        "FRAUDGUARD_VLM_BASE_URL=https://example.invalid/v1\n"
        "FRAUDGUARD_VLM_MODEL=gemini-test-model\n"
    )
    at = _run_app(monkeypatch, tmp_path, dotenv=dotenv)

    assert not at.exception
    assert len(at.toggle) == 0
    markdown = _markdown(at)
    assert "پیکربندی VLM در فایل .env ناقص است" in markdown
    assert "FRAUDGUARD_VLM_API_KEY" in markdown

    at.file_uploader(key="invoice_upload").set_value(
        ("factor.jpg", _invoice_image(), "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 1
    assert "تحلیل انجام نشد" in at.error[0].value
    assert "FRAUDGUARD_VLM_API_KEY" in at.error[0].value
    assert "FRAUDGUARD_VLM_BASE_URL" not in at.error[0].value
    assert app.STATE_REPORT not in at.session_state
    assert len(at.image) == 0
    assert not (tmp_path / "data" / "archive.json").exists()
    assert not (tmp_path / "artifacts").exists()

    log_text = _log_text(tmp_path)
    assert "VLM client setup failed" in log_text
    assert "VLM configuration incomplete" in log_text
    assert "FRAUDGUARD_VLM_API_KEY" in log_text
    assert "Traceback" in log_text


def test_real_dotenv_scripted_client_reports_reasons_duplicate_and_hides_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-dotenv-secret-1234567890"
    dotenv = (
        "FRAUDGUARD_VLM_MOCK_MODE=false\n"
        "FRAUDGUARD_VLM_BASE_URL=https://example.invalid/v1\n"
        f"FRAUDGUARD_VLM_API_KEY={secret}\n"
        "FRAUDGUARD_VLM_MODEL=gemini-test-model\n"
    )
    capture: dict[str, object] = {}
    at = _run_app(
        monkeypatch,
        tmp_path,
        dotenv=dotenv,
        real_client_response=_fake_payload(),
        real_client_capture=capture,
    )
    image_bytes = _invoice_image(photoshop=True)

    assert not at.exception
    assert "حالت واقعی فعال است" in _markdown(at)
    assert "gemini-test-model" in _markdown(at)

    at.file_uploader(key="invoice_upload").set_value(
        ("fake.jpg", image_bytes, "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    assert capture == {
        "base_url": "https://example.invalid/v1",
        "api_key": secret,
        "model": "gemini-test-model",
        "timeout": 60.0,
        "max_retries": 1,
        "max_tokens": 2048,
    }
    raw_json, data = _json_code(at)
    joined = _markdown(at)
    assert data["layer3"]["mock"] is False
    assert data["layer3"]["model"] == "gemini-test-model"
    assert data["layer1"]["metadata_state"] == "edited"
    assert "Adobe Photoshop" in data["layer1"]["editor_markers"]
    assert data["layer4"]["math_ok"] is False
    codes = {finding["code"] for finding in data["findings"]}
    assert {"L1_EDITOR_MARKERS", "L4_LINE_TOTAL_MISMATCH"} <= codes
    assert data["public_result"]["status"] == "UNDER_REVIEW"
    assert data["internal_result"]["verdict"] == "HIGH_SUSPICION"
    assert "decision" not in data
    assert "احتمال بالای تقلب" in joined

    finding_cards = [item.value for item in at.markdown if 'class="fg-finding ' in item.value]
    assert len(finding_cards) == len(data["findings"])
    assert "L1_EDITOR_MARKERS" in joined
    assert "L4_LINE_TOTAL_MISMATCH" in joined
    assert "ناسازگاری جمع ردیف" in joined
    assert "نشانه نرم‌افزار ویرایش در فایل" in joined
    assert "api_key" not in raw_json
    for text in (joined, raw_json, _page_text(at), _log_text(tmp_path)):
        assert secret not in text

    assert "analysis done" in _log_text(tmp_path)
    assert "model_a=gemini-test-model" in _log_text(tmp_path)

    at.file_uploader(key="invoice_upload").set_value(
        ("copy.jpg", image_bytes, "image/jpeg")
    ).run()
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert len(at.error) == 0
    _, second = _json_code(at)
    second_joined = _markdown(at)
    second_codes = {finding["code"] for finding in second["findings"]}
    assert "L0_DUPLICATE_CANDIDATE" in second_codes
    assert "L1_EDITOR_MARKERS" in second_codes
    assert "L4_LINE_TOTAL_MISMATCH" in second_codes
    assert second["public_result"]["status"] == "UNDER_REVIEW"
    assert second["internal_result"]["verdict"] == "HIGH_SUSPICION"
    assert "decision" not in second
    assert "احتمال بالای تقلب" in second_joined
    assert "فاکتور مشابه در آرشیو پیدا شد" in second_joined
    assert len(PhashArchive(tmp_path / "data" / "archive.json").entries()) == 1
    for text in (second_joined, json.dumps(second, ensure_ascii=False), _page_text(at)):
        assert secret not in text
    assert secret not in _log_text(tmp_path)


def test_lab_tab_renders_injected_report_details_images_and_log(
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
    at.run()

    assert not at.exception
    assert len(at.error) == 0
    joined = _markdown(at)
    for expected in (
        "خط لوله تحلیل (از کیفیت تصویر تا VLM-B)",
        "VLM-A — استخراج",
        "VLM-B — تحلیل نهایی شواهد",
        "مدل: <span class=\"fg-ltr\">scripted-vlm</span> (شبیه‌سازی)",
        "۲۵۰ میلی‌ثانیه",
        "اجرا نشده",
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
    raw, data = _json_code(at)
    assert data["run_id"] == "run-lab"
    assert data["layer2"]["hotspots"][0]["method"] == "ela"
    assert "weights_used" not in data["layer4"]
    assert "وزن‌های استفاده‌شده" not in joined
    assert "api_key" not in raw
    assert "JSON خام گزارش" in [expander.label for expander in at.expander]
    assert "لاگ سیستم" in [expander.label for expander in at.expander]
    assert "dashboard start" in _log_text(tmp_path)


def test_review_and_technical_tabs_render_rich_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _run_app(monkeypatch, tmp_path)
    at.session_state[app.STATE_REPORT] = _rich_report()
    at.run()

    assert not at.exception
    joined = _markdown(at)
    for expected in (
        "وضعیت درخواست شما",
        "پیام عمومی نمونه",
        "fg-internal-strip",
        "مشکوک شدید",
        "بحرانی",
        "خلاصهٔ نهایی تحلیل",
        "تضاد نمونه",
        "ویژگی تایپوگرافی",
        "دلایل و یافته‌ها",
        "امتیاز تحلیل‌گرهای پیکسلی",
        "پوشش تحلیل: ۹۰٪",
        "DocTamper/DTD",
        "شاهد کمکی نمونه",
    ):
        assert expected in joined
    assert "fg-public-card" in joined
    assert "fg-vlm-box" in joined
    expander_labels = [expander.label for expander in at.expander]
    assert "فهرست شواهد تحلیل‌گرها" in expander_labels
    assert "اطلاعات ادعای بیمه‌گذار (اختیاری)" in expander_labels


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
    _, data = _json_code(at)
    assert data["run_id"] == "run-ui-test"


def _rich_report() -> AnalysisReport:
    evidence = EvidenceItem(
        evidence_id="ev-1",
        source="pixel_doctamper",
        code="L2_DETECTOR_DOCTAMPER",
        status=CheckStatus.FOUND,
        severity=Severity.MEDIUM,
        summary_fa="شاهد کمکی نمونه",
        evidence_kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage_id="pixel:doctamper",
        independence_group="pixel:doctamper",
        verification_status=VerificationStatus.NOT_REQUIRED,
    )
    package = EvidencePackage(
        analysis_id="run-ui-test",
        classical_evidence=[evidence],
        missing_checks=["typography"],
        analysis_coverage=0.9,
    )
    review = VLMReviewResult(
        assessment=ReviewAssessment.HIGH_SUSPICION,
        summary_fa="خلاصهٔ نهایی تحلیل",
        key_evidence_ids=["ev-1"],
        conflicts=[{"evidence_ids": ["ev-1"], "description_fa": "تضاد نمونه"}],
        missing_evidence=["ویژگی تایپوگرافی"],
        recommended_public_action=PublicStatus.UNDER_REVIEW,
        recommended_internal_priority=InternalPriority.HIGH,
    )
    return _make_report(
        public_status=PublicStatus.UNDER_REVIEW,
        internal_verdict=InternalVerdict.HIGH_SUSPICION,
        internal_priority=InternalPriority.CRITICAL,
        layer2=Layer2Report(
            detector_scores={"ela": 42.5, "resampling": 0.0},
            pixel_risk=10.0,
        ),
        findings=[_finding("L3_NAME_FONT_MISMATCH", Severity.HIGH, layer=3)],
    ).model_copy(
        update={
            "public_result": PublicResult(
                status=PublicStatus.UNDER_REVIEW,
                message_fa="پیام عمومی نمونه",
                analysis_id="run-ui-test",
            ),
            "internal_result": InternalResult(
                verdict=InternalVerdict.HIGH_SUSPICION,
                priority=InternalPriority.CRITICAL,
                review_required=True,
                analysis_status=AnalysisStatus.COMPLETE,
                evidence_coverage=1.0,
                conflicts=[{"type": "sample"}],
                vlm_review=review,
            ),
            "vlm_review": review,
            "vlm_review_model": "gemini-x",
            "evidence_package": package,
        }
    )


def test_public_internal_vlm_and_evidence_helpers() -> None:
    report = _rich_report()

    public_html = app.render_public_result_card_html(report)
    assert "در حال بررسی" in public_html
    assert "پیام عمومی نمونه" in public_html
    assert "run-ui-test" in public_html
    for internal_only in ("HIGH_SUSPICION", "CRITICAL", "بحرانی", "خلاصهٔ نهایی تحلیل"):
        assert internal_only not in public_html
    assert "بدون نشانهٔ قابل توجه" in app.render_public_result_card_html(
        _make_report(public_status=PublicStatus.NO_SIGNIFICANT_SIGNAL)
    )

    internal_html = app.render_internal_result_strip_html(report)
    assert "مشکوک شدید" in internal_html
    assert "بحرانی" in internal_html
    assert "کامل" in internal_html
    assert "۱۰۰٪" in internal_html
    assert "تضاد ثبت‌شده" in internal_html
    assert "مشکوک" in app.render_internal_result_strip_html(_make_report())

    badges = app.render_vlm_review_badges_html(report)
    assert "ارزیابی VLM-B" in badges
    assert "gemini-x" in badges
    assert "پیشنهاد وضعیت کاربر" in badges
    concerns = app.render_vlm_concerns_html(report)
    assert "تضاد نمونه" in concerns
    assert "ویژگی تایپوگرافی" in concerns
    assert "fg-concerns-grid" in concerns
    assert app.render_vlm_concerns_html(_make_report()) == ""

    scores_html = app.render_detector_scores_html(report)
    assert "ELA" in scores_html
    assert "۴۲٫۵" in scores_html
    assert "کمکی" in scores_html
    assert "resampling" not in scores_html

    unavailable = _make_report(
        layer2=Layer2Report(
            detector_scores={"erasure": 0.0, "ela": 42.5},
            detector_evidence=[
                EvidenceItem(
                    evidence_id="ev-pixel-erasure",
                    source="pixel_erasure",
                    code="L2_DETECTOR_ERASURE",
                    status=CheckStatus.NOT_APPLICABLE,
                    severity=Severity.INFO,
                    summary_fa="قابل اجرا نبود",
                    applicable=False,
                    applicability_reason_fa="سند دیجیتال",
                    evidence_kind=EvidenceKind.CLASSICAL_IMAGE,
                    lineage_id="pixel:erasure",
                    independence_group="pixel:erasure",
                    verification_status=VerificationStatus.NOT_REQUIRED,
                )
            ],
        )
    )
    unavailable_html = app.render_detector_scores_html(unavailable)
    assert "قابل اجرا نبود" in unavailable_html
    assert "—" in unavailable_html

    package = report.evidence_package
    assert package is not None
    summary_html = app.render_evidence_summary_html(package)
    assert "پوشش تحلیل: ۹۰٪" in summary_html
    assert "بررسی‌های ناقص: typography" in summary_html
    evidence_html = app.render_evidence_table_html(package)
    assert "DocTamper/DTD" in evidence_html
    assert "شاهد کمکی نمونه" in evidence_html
    assert "قابل اجرا نبود" not in evidence_html


def test_image_thumbnail_bytes_resizes_without_changing_aspect(tmp_path: Path) -> None:
    path = tmp_path / "large.png"
    Image.new("RGB", (800, 1200), "white").save(path, format="PNG")

    thumbnail = app._image_thumbnail_bytes(str(path), max_width=300, max_height=300)
    assert thumbnail is not None
    with Image.open(io.BytesIO(thumbnail)) as image:
        assert max(image.size) <= 300
        assert image.width < image.height
    assert (
        app._image_thumbnail_bytes(b"not-an-image", max_width=100, max_height=100) is None
    )


def test_document_facts_items_and_audit_checks_helpers() -> None:
    extraction = InvoiceExtraction(
        document_type=DocumentType.MEDICAL_PRESCRIPTION,
        invoice_number="A-1",
        issue_date_raw="1405/09/26",
        items=[
            InvoiceItem(
                description="داروی نمونه",
                quantity=Decimal("2"),
                unit_price=Decimal("100"),
                line_total=Decimal("200"),
                insurance_share=Decimal("150"),
                patient_share=Decimal("50"),
            )
        ],
        subtotal=Decimal("200"),
        payable_total=Decimal("200"),
    )
    report = _make_report(
        layer3=Layer3Report(model="scripted-vlm", mock=True, extraction=extraction),
    ).model_copy(
        update={
            "layer4": Layer4Report(
                audit_checks=[
                    AuditCheck(
                        check_name="items_subtotal",
                        actual_value=Decimal("200"),
                        expected_value=Decimal("200"),
                        difference=Decimal("0"),
                        tolerance=Decimal("100"),
                        status=CheckStatus.PASSED,
                    )
                ]
            )
        }
    )

    facts = app.render_document_facts_html(report)
    assert "نسخه پزشکی" in facts
    assert "A-1" in facts
    assert "۱۴۰۵/۰۹/۲۶" in facts
    assert "۲۰۰" in facts
    assert app.render_document_facts_html(_make_report()) == ""

    items = app.render_items_table_html(report)
    assert "داروی نمونه" in items
    assert "۱۵۰" in items
    assert "قلمی استخراج نشد." in app.render_items_table_html(_make_report())

    checks = app.render_audit_checks_table_html(report)
    assert "قبول" in checks
    assert "مقدار مورد انتظار" in checks
    assert "تحمل" in checks
    assert "۱۰۰" in checks
    assert "ممیزی عددی ثبت نشد." in app.render_audit_checks_table_html(_make_report())


def test_pipeline_overview_includes_vlm_a_and_vlm_b_models() -> None:
    report = _rich_report()

    html = app.render_pipeline_overview_html(report)

    assert "خط لوله" not in html  # cards only; the section title is rendered outside
    assert "VLM-A — استخراج" in html
    assert "VLM-B — تحلیل نهایی شواهد" in html
    assert "scripted-vlm" in html
    assert "gemini-x" in html
    assert "ارزیابی: مشکوک شدید" in html
    assert "ممیزی قطعی پایتون" in html
    humanized = app._humanize_summary_text(
        _rich_report_with_code_summary(),
        "خلاصه دربارهٔ L3_NAME_FONT_MISMATCH و subtotal_payable",
    )
    assert "L3_NAME_FONT_MISMATCH" not in humanized
    assert "عنوان یافته" in humanized
    assert "مبلغ قابل پرداخت" in humanized


def _rich_report_with_code_summary() -> AnalysisReport:
    return _rich_report()
