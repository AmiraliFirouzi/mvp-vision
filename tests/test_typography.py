"""Tests for the focused identity typography inspection pass (ADR-037)."""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fraudguard.config import Settings
from fraudguard.layers import layer3_vlm, typography
from fraudguard.pipeline import run_analysis
from fraudguard.schemas import (
    AnalysisRequest,
    CheckStatus,
    Decision,
    LayerStatus,
    Severity,
)
from fraudguard.vlm.base import VLMClient, VLMError

TODAY = date(2026, 12, 17)


def _font(size: int = 28) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover
        return ImageFont.load_default()


def _synthetic_doc(*, lines: int = 4) -> Image.Image:
    image = Image.new("RGB", (900, 520), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 20, 880, 500], outline="black", width=2)
    draw.line([(20, 110), (880, 110)], fill="black", width=2)
    font = _font()
    texts = [
        "Patient Name: Sara Mohammadi",
        "Doctor Name: Ali Rezaei",
        "Invoice No: 12345",
        "Total Amount: 250000",
    ]
    y = 45
    for line in texts[:lines]:
        draw.text((45, y), line, font=font, fill=(20, 20, 20))
        y += 95
    return image


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _main_payload() -> str:
    return json.dumps(
        {
            "extraction": {
                "document_type": "general_invoice",
                "holder_name": "Sara Mohammadi",
                "issue_date_raw": "1405/09/26",
                "items": [
                    {
                        "description": "Service",
                        "quantity": "1",
                        "unit_price": "250000",
                        "line_total": "250000",
                    }
                ],
                "declared_total": "250000",
            },
            "visual_anomalies": [],
            "narrative_fa": "سند سالم به نظر می‌رسد.",
        },
        ensure_ascii=False,
    )


class _QueueClient(VLMClient):
    model = "scripted-typography"
    is_mock = False

    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.calls.append(
            {
                "image_bytes": image_bytes,
                "mime_type": mime_type,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            }
        )
        response = self._responses[min(len(self.calls) - 1, len(self._responses) - 1)]
        if isinstance(response, Exception):
            raise response
        return str(response)


_LOCATOR = json.dumps({"holder_line": "L1", "reference_line": "L2", "confidence": 0.9})
_MISMATCH = json.dumps(
    {
        "same_font": False,
        "same_size": True,
        "same_weight": True,
        "confidence": 95,
        "difference": "font",
        "evidence_fa": "فونت نام با متن مرجع متفاوت است.",
    },
    ensure_ascii=False,
)
_MATCH = json.dumps(
    {
        "same_font": True,
        "same_size": True,
        "same_weight": True,
        "confidence": 0.95,
        "difference": "none",
        "evidence_fa": "فونت یکسان است.",
    }
)


def test_segment_text_lines_finds_text_lines_and_removes_table_borders() -> None:
    rgb = np.asarray(_synthetic_doc(), dtype=np.uint8)

    boxes = typography.segment_text_lines(rgb)

    assert len(boxes) >= 4
    assert [box[1] for box in boxes] == sorted(box[1] for box in boxes)
    for x0, y0, x1, y1 in boxes:
        assert 0 <= x0 < x1 < rgb.shape[1]
        assert 0 <= y0 < y1 < rgb.shape[0]
    assert typography.segment_text_lines(np.full((20, 20, 3), 255, dtype=np.uint8)) == []


def test_segment_text_lines_rejects_invalid_array() -> None:
    try:
        typography.segment_text_lines(np.zeros((10, 10), dtype=np.uint8))
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_contact_sheet_and_pair_image_are_valid_pngs() -> None:
    image = _synthetic_doc()
    rgb = np.asarray(image, dtype=np.uint8)
    boxes = typography.segment_text_lines(rgb)

    sheet_bytes = typography.build_line_contact_sheet(rgb, boxes)
    pair_bytes = typography.build_pair_image(rgb, boxes[0], boxes[1])

    with Image.open(io.BytesIO(sheet_bytes)) as sheet:
        assert sheet.format == "PNG"
        assert sheet.width > 900
        assert sheet.height > 100
    with Image.open(io.BytesIO(pair_bytes)) as pair:
        assert pair.format == "PNG"
        assert pair.width > 400
        assert pair.height > 100


def test_inspect_identity_typography_detects_font_mismatch() -> None:
    image_bytes = _png_bytes(_synthetic_doc())
    client = _QueueClient([_LOCATOR, _MISMATCH])

    status, findings = typography.inspect_identity_typography(image_bytes, client=client)

    assert status is CheckStatus.FOUND
    assert len(client.calls) == 2
    assert client.calls[0]["mime_type"] == "image/png"
    assert client.calls[1]["image_bytes"]
    assert len(findings) == 1
    finding = findings[0]
    assert finding.code == "L3_NAME_FONT_MISMATCH"
    assert finding.severity is Severity.HIGH
    assert finding.layer == 3
    assert finding.evidence["source"] == "typography_pass"
    assert finding.evidence["holder_line"] == 1
    assert finding.evidence["reference_line"] == 2
    assert finding.evidence["difference"] == "font"
    assert finding.evidence["confidence"] == 0.95
    assert "فونت نام با متن مرجع متفاوت است." in finding.detail_fa


def test_inspect_identity_typography_records_trace() -> None:
    client = _QueueClient([_LOCATOR, _MISMATCH])
    trace: list[dict[str, object]] = []

    status, findings = typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=client, trace=trace
    )

    assert status is CheckStatus.FOUND
    assert findings
    assert [entry["stage"] for entry in trace] == [
        "typography_locator",
        "typography_comparator",
    ]
    assert trace[0]["response_text"] == _LOCATOR
    assert trace[1]["response_text"] == _MISMATCH
    assert trace[0]["model"] == "scripted-typography"


def test_inspect_identity_typography_same_typography_returns_empty() -> None:
    client = _QueueClient([_LOCATOR, _MATCH])

    status, findings = typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=client
    )

    assert status is CheckStatus.PASSED
    assert findings == []
    assert len(client.calls) == 2


def test_inspect_identity_typography_low_confidence_returns_empty() -> None:
    low_confidence = json.dumps(
        {
            "same_font": False,
            "same_size": False,
            "confidence": 0.2,
            "difference": "multiple",
            "evidence_fa": "نامطمئن",
        }
    )
    client = _QueueClient([_LOCATOR, low_confidence])

    status, findings = typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=client
    )
    assert status is CheckStatus.PASSED
    assert findings == []


def test_inspect_identity_typography_invalid_locator_is_not_applicable() -> None:
    invalid_locator = json.dumps({"holder_line": "L1", "reference_line": "L1"})
    client = _QueueClient([invalid_locator])

    status, findings = typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=client
    )

    assert status is CheckStatus.NOT_APPLICABLE
    assert findings == []
    assert len(client.calls) == 1


def test_inspect_identity_typography_invalid_locator_json_is_error() -> None:
    client = _QueueClient(["not valid json"])

    status, findings = typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=client
    )

    assert status is CheckStatus.ERROR
    assert findings == []


def test_inspect_identity_typography_vlm_error_is_soft_failure() -> None:
    locator_error = _QueueClient([VLMError("offline")])
    assert typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=locator_error
    ) == (CheckStatus.ERROR, [])
    comparator_error = _QueueClient([_LOCATOR, VLMError("offline")])
    assert typography.inspect_identity_typography(
        _png_bytes(_synthetic_doc()), client=comparator_error
    ) == (CheckStatus.ERROR, [])


def test_inspect_identity_typography_unreadable_image_returns_empty() -> None:
    client = _QueueClient([_LOCATOR, _MISMATCH])
    assert typography.inspect_identity_typography(b"not-an-image", client=client) == (
        CheckStatus.ERROR,
        [],
    )
    assert client.calls == []


def test_layer3_typography_check_adds_finding_only_when_enabled() -> None:
    image_bytes = _png_bytes(_synthetic_doc())

    enabled_client = _QueueClient([_main_payload(), _LOCATOR, _MISMATCH])
    enabled = layer3_vlm.analyze(
        image_bytes, client=enabled_client, typography_check=True
    )
    assert enabled.status is LayerStatus.OK
    assert len(enabled_client.calls) == 3
    codes = [finding.code for finding in enabled.findings]
    assert codes == ["L3_NAME_FONT_MISMATCH"]
    assert enabled.findings[0].severity is Severity.HIGH
    assert enabled.subcheck_status["typography"] is CheckStatus.FOUND
    assert enabled.subcheck_status["digit_scripts"] is CheckStatus.SKIPPED

    disabled_client = _QueueClient([_main_payload()])
    disabled = layer3_vlm.analyze(
        image_bytes, client=disabled_client, typography_check=False
    )
    assert disabled.status is LayerStatus.OK
    assert len(disabled_client.calls) == 1
    assert disabled.findings == []
    assert disabled.subcheck_status["typography"] is CheckStatus.SKIPPED


def test_layer3_typography_check_records_error_and_not_applicable_statuses() -> None:
    image_bytes = _png_bytes(_synthetic_doc())

    error_client = _QueueClient([_main_payload(), VLMError("offline")])
    errored = layer3_vlm.analyze(
        image_bytes, client=error_client, typography_check=True
    )
    assert errored.status is LayerStatus.OK
    assert len(error_client.calls) == 2
    assert errored.findings == []
    assert errored.subcheck_status["typography"] is CheckStatus.ERROR

    no_holder_payload = json.loads(_main_payload())
    no_holder_payload["extraction"]["holder_name"] = None
    no_holder_client = _QueueClient([json.dumps(no_holder_payload, ensure_ascii=False)])
    not_applicable = layer3_vlm.analyze(
        image_bytes, client=no_holder_client, typography_check=True
    )
    assert not_applicable.status is LayerStatus.OK
    assert len(no_holder_client.calls) == 1
    assert not_applicable.subcheck_status["typography"] is CheckStatus.NOT_APPLICABLE


def test_pipeline_runs_typography_pass_and_requires_review(tmp_path: Path) -> None:
    image_path = tmp_path / "invoice.png"
    image_path.write_bytes(_png_bytes(_synthetic_doc()))
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_mock_mode=True,
        vlm_review_enabled=False,
    )
    client = _QueueClient([_main_payload(), _LOCATOR, _MISMATCH])

    report = run_analysis(
        AnalysisRequest(file_path=image_path),
        settings=settings,
        client=client,
        run_id="run-typography-pass",
        today=TODAY,
    )

    assert len(client.calls) == 3
    assert report.layer3.status is LayerStatus.OK
    finding = next(
        item for item in report.findings if item.code == "L3_NAME_FONT_MISMATCH"
    )
    assert finding.severity is Severity.HIGH
    assert finding.evidence["source"] == "typography_pass"
    assert report.layer3.subcheck_status["typography"] is CheckStatus.FOUND
    assert report.decision is Decision.MANUAL_REVIEW
    assert "ناهمگونی فونت یا اندازه نام/کد ملی" in report.plain_report_fa
