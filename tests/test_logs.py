"""Tests for logging setup, secret redaction and log tail reading."""

from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from fraudguard import pipeline
from fraudguard.config import Settings
from fraudguard.logs import (
    LOG_FILE_NAME,
    configure_logging,
    read_log_tail,
    register_secret,
)
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import AnalysisRequest, LayerStatus


def _invoice_image() -> bytes:
    img = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(6):
        y = 50 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_configure_logging_writes_file_and_replaces_handler(tmp_path: Path) -> None:
    log_path = configure_logging(tmp_path / "logs")
    assert log_path == (tmp_path / "logs" / LOG_FILE_NAME).resolve()
    logger = logging.getLogger("fraudguard.test_idempotent")
    logger.info("first event")

    assert configure_logging(tmp_path / "logs") == log_path
    fraudguard_logger = logging.getLogger("fraudguard")
    ours = [
        handler
        for handler in fraudguard_logger.handlers
        if getattr(handler, "_fraudguard_file_handler", False)
    ]
    assert len(ours) == 1

    logger.info("second event")
    text = log_path.read_text(encoding="utf-8")
    assert "first event" in text
    assert "second event" in text
    assert "INFO" in text
    assert "fraudguard.test_idempotent" in text

    other_log = configure_logging(tmp_path / "other-logs")
    logger.info("third event")
    assert "third event" in other_log.read_text(encoding="utf-8")
    assert "third event" not in log_path.read_text(encoding="utf-8")


def test_formatter_redacts_registered_secret_patterns_and_tracebacks(tmp_path: Path) -> None:
    secret = "sk-integration-secret-123456"
    google_shape = "AIza" + "A" * 35
    register_secret(secret)
    log_path = configure_logging(tmp_path / "logs")
    logger = logging.getLogger("fraudguard.test_redaction")

    logger.info(
        "payload api_key=plain123 Bearer tok_abc %s and %s",
        google_shape,
        secret,
    )
    try:
        raise RuntimeError(f"provider rejected {secret}")
    except RuntimeError:
        logger.exception("request failed")

    text = log_path.read_text(encoding="utf-8")
    assert secret not in text
    assert google_shape not in text
    assert "plain123" not in text
    assert "tok_abc" not in text
    assert "***" in text
    assert "RuntimeError" in text
    assert "Traceback" in text


def test_read_log_tail_handles_missing_empty_and_large_files(tmp_path: Path) -> None:
    missing = tmp_path / "missing.log"
    assert read_log_tail(missing) == ""

    path = tmp_path / "sample.log"
    path.write_text("line-1\nline-2\nline-3\n", encoding="utf-8")
    assert read_log_tail(path) == "line-1\nline-2\nline-3"
    assert read_log_tail(path, max_lines=2) == "line-2\nline-3"
    assert read_log_tail(path, max_lines=0) == ""

    long_path = tmp_path / "long.log"
    lines = [f"event-{index:04d} " + "x" * 40 for index in range(200)]
    long_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tail = read_log_tail(long_path, max_lines=5, max_bytes=500)
    assert tail.splitlines() == lines[-5:]


def test_pipeline_logs_do_not_leak_extraction_pii_or_names_in_filename(
    tmp_path: Path,
) -> None:
    import json

    from fraudguard.vlm.base import VLMClient

    payload = json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "holder_name": "سارا محمدی",
                "national_id_raw": "۰۴۹۹۳۷۰۸۹۹",
                "invoice_number": "A-123",
                "issue_date_raw": "1405/09/26",
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "1",
                        "unit_price": "250000",
                        "line_total": "250000",
                    }
                ],
                "declared_total": "250000",
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
            "narrative_fa": "بیمار سارا محمدی داروی استامینوفن مصرف کرده است.",
        },
        ensure_ascii=False,
    )

    class _Client(VLMClient):
        model = "scripted-vlm"
        is_mock = False

        def complete(
            self,
            *,
            image_bytes: bytes,
            mime_type: str,
            system_prompt: str,
            user_prompt: str,
        ) -> str:
            return payload

    log_path = configure_logging(tmp_path / "logs")
    image_path = tmp_path / "سارا محمدی.jpg"
    image_path.write_bytes(_invoice_image())
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_api_key="sk-log-privacy-secret-123456",
        vlm_script_check=False,
        vlm_typography_check=False,
    )

    report = run_analysis(
        AnalysisRequest(file_path=image_path),
        settings=settings,
        client=_Client(),
        run_id="run-log-pii",
    )

    assert report.layer3.status is LayerStatus.OK
    text = log_path.read_text(encoding="utf-8")
    assert "analysis start run_id=run-log-pii" in text
    for sensitive in (
        "سارا محمدی",
        "۰۴۹۹۳۷۰۸۹۹",
        "قرص استامینوفن",
        "بیمار سارا محمدی",
        "مهر داروخانه",
        "داروخانه نمونه",
        "sk-log-privacy-secret-123456",
    ):
        assert sensitive not in text


def test_pipeline_logs_layer_failure_with_traceback_and_no_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-pipeline-secret-987654321"
    log_path = configure_logging(tmp_path / "logs")
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_api_key=secret,
    )

    def boom(*args: object, **kwargs: object) -> object:
        raise RuntimeError(f"layer2 exploded with {secret}")

    monkeypatch.setattr(pipeline.layer2_pixel, "analyze", boom)

    report = run_analysis(
        AnalysisRequest(file_bytes=_invoice_image()),
        settings=settings,
        run_id="run-log-test",
    )

    assert report.layer2.status is LayerStatus.ERROR
    text = log_path.read_text(encoding="utf-8")
    assert "analysis start run_id=run-log-test" in text
    assert "layer2 failed run_id=run-log-test; using error fallback" in text
    assert "Traceback" in text
    assert "RuntimeError" in text
    assert "layers completed run_id=run-log-test" in text
    assert "analysis done run_id=run-log-test" in text
    assert secret not in text
    assert "***" in text
