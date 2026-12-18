"""Tests for the optional DocTamper/DTD plugin detector (stage 6 / ADR-077)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.config import Settings
from fraudguard.layers import layer2_pixel
from fraudguard.pipeline import run_analysis
from fraudguard.pixel.doctamper_detector import (
    DISABLED_REASON_FA,
    FORMAT_REASON_FA,
    INVALID_OUTPUT_REASON_FA,
    LIMITATIONS_FA,
    NOT_CONFIGURED_REASON_FA,
    TIMEOUT_REASON_FA,
    WORKER_FAILED_REASON_FA,
    WORKER_NOT_APPLICABLE_REASON_FA,
    DocTamperDetector,
)
from fraudguard.schemas import (
    AnalysisRequest,
    CheckStatus,
    EvidencePackage,
    Severity,
)
from fraudguard.vlm.base import VLMClient
from fraudguard.vlm.review_input import prepare_vlm_review_input

_CONTRACT_KEYS = {
    "mask_path",
    "integrity_score",
    "largest_component_bbox",
    "tampered_area_ratio",
    "component_count",
    "applicable",
    "limitations",
}

_FAKE_WORKER_TEMPLATE = '''
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

parser = argparse.ArgumentParser()
parser.add_argument("--input", required=True)
parser.add_argument("--output-dir", required=True)
parser.add_argument("--model-dir", required=True)
args = parser.parse_args()
out = Path(args.output_dir)
out.mkdir(parents=True, exist_ok=True)
mode = __MODE__

if mode == "sleep":
    time.sleep(5)
    sys.exit(0)
if mode == "crash":
    print("fake worker crash", file=sys.stderr)
    sys.exit(3)
if mode == "bad_json":
    (out / "result.json").write_text("not-json", encoding="utf-8")
    sys.exit(0)
if mode == "not_applicable":
    (out / "result.json").write_text(
        json.dumps({"applicable": False, "error": "boom"}),
        encoding="utf-8",
    )
    sys.exit(0)
if mode == "bad_mask":
    Image.new("L", (5, 5), 0).save(out / "mask.png")
    (out / "result.json").write_text(
        json.dumps({"applicable": True, "mask_file": "mask.png"}),
        encoding="utf-8",
    )
    sys.exit(0)

image = ImageOps.exif_transpose(Image.open(args.input)).convert("RGB")
width, height = image.size
mask = np.zeros((height, width), dtype=np.uint8)
mask[15:25, 20:32] = 255
mask[60:66, 80:86] = 255
mask[100:102, 100:102] = 255
if mask.shape != (height, width):
    raise SystemExit("unexpected shape")
Image.fromarray(mask, mode="L").save(out / "mask.png")
result = {
    "applicable": True,
    "mask_file": "mask.png",
    "duration_ms": 12,
    "mean_tampered_probability": 0.04,
    "dct_source": "fake",
    "qt_quality": 90,
    "device": "cpu",
    "patch_count": 1,
}
(out / "result.json").write_text(json.dumps(result), encoding="utf-8")
'''


def _load_worker_module() -> Any:
    worker_path = (
        Path(__file__).resolve().parents[1] / "scripts" / "doctamper_worker.py"
    )
    spec = importlib.util.spec_from_file_location("doctamper_worker_test", worker_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_doctamper_worker_helpers_patch_positions_and_quant_tables() -> None:
    worker = _load_worker_module()
    assert worker._patch_positions(512, 512, 512) == [(0, 0)]
    assert worker._patch_positions(520, 1024, 512) == [
        (0, 0),
        (0, 512),
        (8, 0),
        (8, 512),
    ]
    rgb = np.full((16, 16, 3), 180, dtype=np.uint8)
    qt = np.full((8, 8), 10, dtype=np.int64)
    dct = worker._quantized_dct_from_rgb(rgb, qt)
    assert dct.shape == (16, 16)
    assert dct.dtype == np.int64
    assert 0 <= int(dct.min()) and int(dct.max()) <= 20

    table_75 = np.arange(64, dtype=np.int64).reshape(8, 8)
    table_90 = (np.arange(64, dtype=np.int64) // 2).reshape(8, 8)
    standard = {75: table_75, 90: table_90}

    class _FakeImage:
        quantization = {0: table_90.flatten().tolist()}

    actual, model_table, nearest = worker._select_quant_tables(_FakeImage(), standard)
    assert nearest == 90
    assert np.array_equal(actual, table_90.flatten())
    assert np.array_equal(model_table, table_90.flatten())

    class _FakeNoQuant:
        quantization = {}

    _, model_table_fallback, none_quality = worker._select_quant_tables(
        _FakeNoQuant(), standard
    )
    assert none_quality is None
    assert np.array_equal(model_table_fallback, table_90.flatten())


def _fake_worker(tmp_path: Path, mode: str = "normal") -> Path:
    path = tmp_path / f"fake_worker_{mode}.py"
    path.write_text(
        _FAKE_WORKER_TEMPLATE.replace("__MODE__", repr(mode)), encoding="utf-8"
    )
    return path


def _jpeg_bytes(size: tuple[int, int] = (160, 120)) -> bytes:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for index in range(4):
        y = 20 + index * 22
        draw.line([(10, y), (size[0] - 10, y)], fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def _rgb_from_jpeg(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.uint8)


def _detector(
    tmp_path: Path,
    *,
    mode: str = "normal",
    **overrides: Any,
) -> DocTamperDetector:
    model_dir = tmp_path / "model"
    model_dir.mkdir(exist_ok=True)
    values: dict[str, Any] = {
        "enabled": True,
        "model_dir": model_dir,
        "worker_python": sys.executable,
        "worker_script": _fake_worker(tmp_path, mode),
        "source_bytes": _jpeg_bytes(),
        "artifacts_dir": tmp_path / "artifacts",
        "run_id": "run-doc",
        "image_format": "JPEG",
        "timeout_seconds": 5.0,
    }
    values.update(overrides)
    return DocTamperDetector(**values)


def test_doctamper_disabled_format_and_missing_config_are_soft(tmp_path: Path) -> None:
    rgb = np.full((64, 64, 3), 200, dtype=np.uint8)
    disabled = DocTamperDetector(enabled=False).analyze(rgb)
    assert disabled.applicable is False
    assert disabled.applicability_reason_fa == DISABLED_REASON_FA
    assert disabled.raw_metrics["execution_failed"] is False
    assert disabled.score == 0.0
    assert disabled.heatmap.shape == (64, 64)
    assert _CONTRACT_KEYS <= set(disabled.raw_metrics)
    assert disabled.raw_metrics["limitations"] == LIMITATIONS_FA

    png_detector = _detector(tmp_path, image_format="PNG")
    png_result = png_detector.analyze(rgb)
    assert png_result.applicable is False
    assert png_result.applicability_reason_fa == FORMAT_REASON_FA

    missing_source = _detector(tmp_path, source_bytes=None)
    assert missing_source.analyze(rgb).applicability_reason_fa == FORMAT_REASON_FA

    not_configured = _detector(
        tmp_path, model_dir=tmp_path / "missing-model", worker_python=None
    )
    missing_result = not_configured.analyze(rgb)
    assert missing_result.applicable is False
    assert missing_result.applicability_reason_fa == NOT_CONFIGURED_REASON_FA
    assert set(missing_result.raw_metrics["missing_config"]) == {
        "FRAUDGUARD_DOCTAMPER_MODEL_DIR",
        "FRAUDGUARD_DOCTAMPER_WORKER_PYTHON",
    }


def test_doctamper_detects_magic_bytes() -> None:
    from fraudguard.pixel.doctamper_detector import detect_image_format

    assert detect_image_format(b"\xff\xd8\xffrest") == "JPEG"
    assert detect_image_format(b"\x89PNG\r\n\x1a\nrest") == "PNG"
    assert detect_image_format(b"GIF89a") is None


def test_evaluate_doctamper_script_marks_png_not_applicable(tmp_path: Path) -> None:
    evaluate_path = (
        Path(__file__).resolve().parents[1] / "scripts" / "evaluate_doctamper.py"
    )
    spec = importlib.util.spec_from_file_location(
        "evaluate_doctamper_test", evaluate_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    png_path = tmp_path / "sample.png"
    Image.new("RGB", (32, 32), "white").save(png_path, format="PNG")

    results = module.evaluate_images(
        [png_path],
        model_dir=tmp_path / "model",
        worker_python=Path(sys.executable),
        worker_script=None,
        timeout_seconds=5.0,
        min_component_area=16,
        artifacts_dir=tmp_path / "artifacts",
    )

    assert len(results) == 1
    assert results[0]["format"] == "PNG"
    assert results[0]["applicable"] is False
    assert "JPEG" in results[0]["applicability_reason_fa"]
    assert results[0]["mask_path"] is None
    assert results[0]["score"] == 0.0


def test_doctamper_success_mask_statistics_and_artifact(tmp_path: Path) -> None:
    image_bytes = _jpeg_bytes()
    rgb = _rgb_from_jpeg(image_bytes)
    detector = _detector(
        tmp_path,
        source_bytes=image_bytes,
        focus_regions={
            "payable_total": (18, 14, 20, 14),
            "date": (100, 100, 10, 10),
            "ignored": (0, 0),
        },
    )

    result = detector.analyze(rgb)

    assert result.applicable is True
    assert result.applicability_reason_fa is None
    assert result.score == 0.0
    assert result.heatmap.shape == rgb.shape[:2]
    assert float(result.heatmap.max()) == 0.0
    assert result.limitations_fa == LIMITATIONS_FA
    metrics = result.raw_metrics
    assert metrics["applicable"] is True
    assert metrics["mask_path"] == "artifacts/run-doc/doctamper_mask.png"
    assert metrics["component_count"] == 2  # 2x2 noise component (area 4) excluded
    assert metrics["largest_component_bbox"] == [20, 15, 12, 10]
    expected_ratio = (120 + 36 + 4) / (160 * 120)
    assert metrics["tampered_area_ratio"] == pytest.approx(expected_ratio, rel=1e-4)
    assert metrics["integrity_score"] == pytest.approx(1 - expected_ratio, rel=1e-4)
    assert metrics["min_component_area"] == 16
    assert metrics["worker_duration_ms"] == 12
    assert metrics["mean_tampered_probability"] == 0.04
    assert metrics["dct_source"] == "fake"
    assert metrics["qt_quality"] == 90
    assert metrics["device"] == "cpu"
    assert metrics["mask_width"] == 160
    assert metrics["mask_height"] == 120
    assert _CONTRACT_KEYS <= set(metrics)
    overlaps = {entry["field"]: entry for entry in metrics["focus_overlap"]}
    assert set(overlaps) == {"payable_total", "date"}
    assert overlaps["payable_total"]["bbox"] == [18, 14, 20, 14]
    assert overlaps["payable_total"]["mask_pixels"] == 120
    assert overlaps["payable_total"]["region_overlap_ratio"] == pytest.approx(
        120 / 280, rel=1e-3
    )
    assert overlaps["payable_total"]["mask_share"] == pytest.approx(
        120 / 160, rel=1e-3
    )
    assert overlaps["date"]["mask_pixels"] == 4
    assert overlaps["date"]["region_overlap_ratio"] == pytest.approx(0.04)
    mask_file = tmp_path / "artifacts" / "run-doc" / "doctamper_mask.png"
    assert mask_file.is_file()
    saved = np.asarray(Image.open(mask_file).convert("L"))
    assert saved.shape == (120, 160)
    assert int((saved > 127).sum()) == 160


@pytest.mark.parametrize(
    ("mode", "expected_reason", "error_fragment"),
    [
        ("crash", WORKER_FAILED_REASON_FA, "fake worker crash"),
        ("bad_json", WORKER_FAILED_REASON_FA, None),
        ("not_applicable", WORKER_NOT_APPLICABLE_REASON_FA, "boom"),
        ("bad_mask", INVALID_OUTPUT_REASON_FA, "mask shape"),
        ("sleep", TIMEOUT_REASON_FA, "timeout"),
    ],
)
def test_doctamper_worker_failures_degrade_softly(
    tmp_path: Path, mode: str, expected_reason: str, error_fragment: str | None
) -> None:
    image_bytes = _jpeg_bytes()
    rgb = _rgb_from_jpeg(image_bytes)
    detector = _detector(
        tmp_path,
        mode=mode,
        source_bytes=image_bytes,
        timeout_seconds=0.3 if mode == "sleep" else 5.0,
    )

    result = detector.analyze(rgb)

    assert result.applicable is False
    assert result.applicability_reason_fa == expected_reason
    assert result.raw_metrics["execution_failed"] is True
    assert result.score == 0.0
    assert float(result.heatmap.max()) == 0.0
    assert _CONTRACT_KEYS <= set(result.raw_metrics)
    assert result.raw_metrics["applicable"] is False
    if error_fragment is not None:
        assert error_fragment in result.raw_metrics.get("worker_error", "")


def test_layer2_doctamper_worker_failure_is_error_evidence(tmp_path: Path) -> None:
    worker = _fake_worker(tmp_path, "crash")
    settings = _enabled_settings(tmp_path, worker)
    image_bytes = _jpeg_bytes()
    rgb = _rgb_from_jpeg(image_bytes)

    report = layer2_pixel.analyze(
        rgb,
        settings,
        run_id="run-doctamper-error",
        image_format="JPEG",
        source_bytes=image_bytes,
    )

    item = next(
        evidence
        for evidence in report.detector_evidence
        if evidence.source == "pixel_doctamper"
    )
    assert item.status is CheckStatus.ERROR
    assert item.severity is Severity.INFO
    assert item.applicable is False
    assert item.applicability_reason_fa == WORKER_FAILED_REASON_FA
    assert item.raw_metrics["execution_failed"] is True
    assert report.detector_scores["doctamper"] == 0.0
    assert report.status.value == "ok"


def test_doctamper_detector_validates_constructor() -> None:
    with pytest.raises(ValueError):
        DocTamperDetector(timeout_seconds=0)
    with pytest.raises(ValueError):
        DocTamperDetector(min_component_area=0)
    with pytest.raises(ValueError):
        DocTamperDetector(min_component_area=True)  # type: ignore[arg-type]


def _enabled_settings(tmp_path: Path, worker: Path) -> Settings:
    model_dir = tmp_path / "model"
    model_dir.mkdir(exist_ok=True)
    return Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        reviews_path=tmp_path / "reviews.json",
        log_dir=tmp_path / "logs",
        vlm_script_check=False,
        vlm_typography_check=False,
        vlm_review_enabled=False,
        doctamper_enabled=True,
        doctamper_model_dir=model_dir,
        doctamper_worker_python=Path(sys.executable),
        doctamper_worker_script=worker,
        doctamper_timeout_seconds=5.0,
    )


def test_layer2_doctamper_is_auxiliary_and_does_not_change_fusion(
    tmp_path: Path,
) -> None:
    worker = _fake_worker(tmp_path)
    image_bytes = _jpeg_bytes()
    rgb = _rgb_from_jpeg(image_bytes)
    enabled_settings = _enabled_settings(tmp_path, worker)
    disabled_settings = enabled_settings.model_copy(update={"doctamper_enabled": False})

    disabled = layer2_pixel.analyze(
        rgb,
        disabled_settings,
        run_id="run-disabled",
        image_format="JPEG",
        source_bytes=image_bytes,
    )
    enabled = layer2_pixel.analyze(
        rgb,
        enabled_settings,
        run_id="run-enabled",
        image_format="JPEG",
        source_bytes=image_bytes,
    )

    assert set(disabled.detector_scores) == {
        "ela",
        "srm",
        "erasure",
        "residual_stats",
        "color_channels",
        "copy_move",
        "resampling",
    }
    assert set(enabled.detector_scores) == {
        *disabled.detector_scores,
        "doctamper",
    }
    assert enabled.detector_scores["doctamper"] == 0.0
    for method, score in disabled.detector_scores.items():
        assert enabled.detector_scores[method] == pytest.approx(score)
    assert enabled.pixel_risk == disabled.pixel_risk
    assert enabled.hotspots == disabled.hotspots
    item = next(
        evidence
        for evidence in enabled.detector_evidence
        if evidence.source == "pixel_doctamper"
    )
    assert item.status is CheckStatus.FOUND
    assert item.severity is Severity.MEDIUM
    assert item.bbox == (20, 15, 12, 10)
    assert item.image_artifact_path == "artifacts/run-enabled/doctamper_mask.png"
    assert item.raw_metrics["component_count"] == 2
    assert item.raw_metrics["mask_path"] == item.image_artifact_path
    assert "doctamper" in item.summary_fa
    assert "کمکی" in item.summary_fa
    assert "نه احتمال تقلب" in item.summary_fa
    assert (tmp_path / "artifacts" / "run-enabled" / "doctamper_mask.png").is_file()
    assert not any(
        evidence.source == "pixel_doctamper"
        for evidence in disabled.detector_evidence
    )


def test_layer2_doctamper_zero_mask_is_passed_info(tmp_path: Path) -> None:
    worker = tmp_path / "zero_worker.py"
    worker.write_text(
        _FAKE_WORKER_TEMPLATE.replace(
            "__MODE__", repr("normal")
        ).replace(
            "mask[15:25, 20:32] = 255\nmask[60:66, 80:86] = 255\nmask[100:102, 100:102] = 255",
            "pass",
        ),
        encoding="utf-8",
    )
    image_bytes = _jpeg_bytes()
    rgb = _rgb_from_jpeg(image_bytes)
    settings = _enabled_settings(tmp_path, worker)

    report = layer2_pixel.analyze(
        rgb,
        settings,
        run_id="run-zero",
        image_format="JPEG",
        source_bytes=image_bytes,
    )

    item = next(
        evidence
        for evidence in report.detector_evidence
        if evidence.source == "pixel_doctamper"
    )
    assert item.status is CheckStatus.PASSED
    assert item.severity is Severity.INFO
    assert item.bbox is None
    assert item.raw_metrics["component_count"] == 0
    assert item.raw_metrics["integrity_score"] == 1.0


def test_review_input_includes_doctamper_mask_panel(tmp_path: Path) -> None:
    rgb = np.full((64, 96, 3), 255, dtype=np.uint8)
    mask = np.zeros((64, 96), dtype=np.uint8)
    mask[10:20, 10:30] = 255
    mask_path = tmp_path / "doctamper_mask.png"
    Image.fromarray(mask, mode="L").save(mask_path, format="PNG")

    review_input = prepare_vlm_review_input(
        package=EvidencePackage(analysis_id="a1"),
        rgb=rgb,
        mask_file=mask_path,
    )

    assert "doctamper_mask" in review_input.panels
    assert review_input.panels[0] == "original"
    sheet = Image.open(io.BytesIO(review_input.sheet_png))
    assert sheet.format == "PNG"
    assert sheet.width > 0 and sheet.height > 0


class _ScriptedClient(VLMClient):
    is_mock = False

    def __init__(self, response: str) -> None:
        self.model = "scripted-api-vlm"
        self._response = response

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        return self._response


def _clean_payload() -> str:
    return json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "A-123",
                "issue_date_raw": "1405/09/26",
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "2",
                        "unit_price": "125000.50",
                        "line_total": "250001.00",
                    }
                ],
                "declared_total": "250001.00",
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
        },
        ensure_ascii=False,
    )


def test_pipeline_passes_source_bytes_and_includes_doctamper_evidence(
    tmp_path: Path,
) -> None:
    worker = _fake_worker(tmp_path)
    settings = _enabled_settings(tmp_path, worker)
    image_bytes = _jpeg_bytes()
    request = AnalysisRequest(
        file_bytes=image_bytes,
        declared_total=Decimal("250001.00"),
        declared_date="1405/09/26",
        claim_id="CLM-DOC",
    )

    report = run_analysis(
        request,
        settings=settings,
        client=_ScriptedClient(_clean_payload()),
        run_id="run-pipeline-doctamper",
        today=date(2026, 12, 17),
    )

    assert report.layer2 is not None
    assert report.layer2.detector_scores["doctamper"] == 0.0
    assert (tmp_path / "artifacts" / "run-pipeline-doctamper" / "doctamper_mask.png").is_file()
    package = report.evidence_package
    assert package is not None
    item = next(
        evidence
        for evidence in package.classical_evidence
        if evidence.source == "pixel_doctamper"
    )
    assert item.status is CheckStatus.FOUND
    assert item.severity is Severity.MEDIUM
    assert item.bbox == (20, 15, 12, 10)
    assert item.raw_metrics["mask_path"].endswith("doctamper_mask.png")
    assert report.layer3 is not None and report.layer3.mock is False
