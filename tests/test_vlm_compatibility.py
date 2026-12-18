"""VLM compatibility tests for new offline evidence (ADR-093).

Uses a scripted client (no network): ensures VLM-A extraction and VLM-B review
still work and receive the new pixel_line_consistency / pixel_text_fields
evidence added by the offline strengthening work.
"""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fraudguard.config import Settings
from fraudguard.pipeline import run_analysis
from fraudguard.pixel.document_text import segment_text_lines
from fraudguard.schemas import (
    AnalysisRequest,
    LayerStatus,
    Severity,
)
from fraudguard.vlm.base import VLMClient
from fraudguard.vlm.reviewer import VLM_B_SYSTEM_PROMPT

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


def _font(size: int = 28) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _tampered_rgb() -> np.ndarray:
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    for index, text in enumerate(_TEXTS):
        if index == 1:
            rng = np.random.default_rng(1)
            patch = np.full((56, 700, 3), 255, dtype=np.float64)
            patch = np.clip(patch + rng.normal(0, 9, size=patch.shape), 0, 255)
            image.paste(Image.fromarray(patch.astype(np.uint8)), (35, y - 8))
            draw = ImageDraw.Draw(image)
            draw.text((45, y), text, font=_font(42), fill=(10, 40, 150))
        else:
            draw.text((45, y), text, font=_font(28), fill=(20, 20, 20))
        y += 68
    return np.asarray(image, dtype=np.uint8)


def _png_bytes(rgb: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="PNG")
    return buffer.getvalue()


def _holder_bbox(rgb: np.ndarray) -> list[float]:
    x0, y0, x1, y1 = segment_text_lines(rgb)[1]
    height, width = rgb.shape[:2]
    left = max(0, x0 - 4) / width
    top = max(0, y0 - 4) / height
    right = min(width, x1 + 5) / width
    bottom = min(height, y1 + 5) / height
    return [left, top, right - left, bottom - top]


def _extraction_payload(rgb: np.ndarray) -> str:
    import json

    return json.dumps(
        {
            "extraction": {
                "document_type": "general_invoice",
                "vendor_name": "Test Clinic",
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
                "subtotal": "250000",
                "declared_total": "250000",
                "stamps": [],
                "handwritten": False,
                "field_metadata": {
                    "holder_name": {
                        "value_raw": "Sara Mohammadi",
                        "value_normalized": "Sara Mohammadi",
                        "bbox_normalized": _holder_bbox(rgb),
                        "read_status": "READABLE",
                        "lineage_id": "vlm-a-extraction",
                    }
                },
            }
        },
        ensure_ascii=False,
    )


class _RoleScriptedClient(VLMClient):
    is_mock = False
    model = "scripted-vlm-compat"

    def __init__(self, extraction_json: str, review_json: str) -> None:
        self._extraction_json = extraction_json
        self._review_json = review_json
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
        if system_prompt == VLM_B_SYSTEM_PROMPT:
            return self._review_json
        return self._extraction_json


def test_vlm_pipeline_still_works_with_new_offline_field_and_line_evidence(
    tmp_path: Path,
) -> None:
    import json

    rgb = _tampered_rgb()
    review_json = json.dumps(
        {
            "assessment": "SUSPICIOUS",
            "summary_fa": "کاندید ناهمگونی خط/فیلد پیکسلی برای بررسی انسانی ثبت شد.",
            "key_evidence_ids": ["ev-pixel-line-2"],
            "conflicts": [],
            "missing_evidence": [],
            "recommended_public_action": "UNDER_REVIEW",
            "recommended_internal_priority": "MEDIUM",
        },
        ensure_ascii=False,
    )
    client = _RoleScriptedClient(_extraction_payload(rgb), review_json)
    settings = Settings(
        _env_file=None,
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "archive.json",
        vlm_review_enabled=True,
        vlm_typography_check=False,
    )

    report = run_analysis(
        AnalysisRequest(file_bytes=_png_bytes(rgb)),
        settings=settings,
        client=client,
        run_id="vlm-compat-test",
        today=date(2026, 12, 17),
    )

    assert report.layer3.status is LayerStatus.OK
    assert report.layer3.extraction is not None
    assert report.layer2.status is LayerStatus.WARNING
    line_finding = next(
        finding
        for finding in report.findings
        if finding.code == "L2_LINE_CONSISTENCY"
        and finding.severity is Severity.MEDIUM
    )
    assert line_finding.layer == 2
    assert any(
        item.source == "pixel_line_consistency"
        for item in report.layer2.detector_evidence
    )
    assert any(
        item.source == "pixel_text_fields"
        for item in report.layer2.detector_evidence
    )
    assert report.vlm_review is not None
    assert report.vlm_review.assessment.value == "SUSPICIOUS"
    assert report.vlm_review.key_evidence_ids == ["ev-pixel-line-2"]
    assert report.internal_result.verdict.value == "SUSPICIOUS"
    assert report.public_result.status.value == "UNDER_REVIEW"

    vlm_b_calls = [
        call
        for call in client.calls
        if call["system_prompt"] == VLM_B_SYSTEM_PROMPT
    ]
    assert len(vlm_b_calls) == 1
    vlm_b_call = vlm_b_calls[0]
    assert vlm_b_call["mime_type"] == "image/png"
    assert bytes(vlm_b_call["image_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")
    review_text = str(vlm_b_call["user_prompt"])
    assert "L2_LINE_CONSISTENCY" in review_text
    assert "pixel_text_fields" in review_text
    assert "pixel_line_consistency" in review_text
    assert "ev-pixel-line-2" in review_text
    # Every VLM-B call must be accounted for; no policy-repair loop was needed.
    assert len(client.calls) == len(vlm_b_calls) + 1
