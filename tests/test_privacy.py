"""Tests for privacy masking helpers and artifact retention pruning."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fraudguard.privacy import (
    mask_national_id,
    sanitize_artifact_payload,
    sanitize_vlm_response_text,
)
from fraudguard.retention import prune_old_artifacts


def test_mask_national_id_keeps_script_and_separators() -> None:
    assert mask_national_id("0499370899") == "049*****99"
    assert mask_national_id("۰۴۹۹۳۷۰۸۹۹") == "۰۴۹*****۹۹"
    assert mask_national_id("049-937-0899") == "049-***-**99"
    assert mask_national_id("12345") == "*****"


def test_sanitize_artifact_payload_masks_names_ids_and_medical_text() -> None:
    payload = {
        "extraction": {
            "holder_name": "سارا محمدی",
            "vendor_name": "داروخانه نمونه",
            "national_id_raw": "۰۴۹۹۳۷۰۸۹۹",
            "items": [
                {
                    "description": "قرص استامینوفن",
                    "quantity": "2",
                    "line_total": "250001.00",
                }
            ],
            "declared_total": "250001.00",
            "stamps": ["مهر داروخانه", ""],
            "narrative_fa": "بیمار سارا محمدی داروی استامینوفن مصرف کرده است.",
        },
        "evidence": {
            "field": "national_id_raw",
            "raw": "۰۴۹۹۳۷۰۸۹۹",
            "normalized": "0499370899",
        },
        "visual_anomalies": [
            {"code": "DIGIT_TAMPERING", "title_fa": "عنوان", "detail_fa": "جزئیات"}
        ],
    }

    sanitized = sanitize_artifact_payload(payload)
    text = json.dumps(sanitized, ensure_ascii=False)

    assert "سارا محمدی" not in text
    assert "داروخانه نمونه" not in text
    assert "۰۴۹۹۳۷۰۸۹۹" not in text
    assert "0499370899" not in text
    assert "قرص استامینوفن" not in text
    assert "مهر داروخانه" not in text
    assert "بیمار سارا" not in text
    extraction = sanitized["extraction"]
    assert extraction["holder_name"] == "***"
    assert extraction["vendor_name"] == "***"
    assert extraction["national_id_raw"] == "۰۴۹*****۹۹"
    assert extraction["items"][0] == {
        "description": "***",
        "quantity": "2",
        "line_total": "250001.00",
    }
    assert extraction["stamps"] == ["***", ""]
    assert extraction["narrative_fa"] == "***"
    assert sanitized["evidence"]["raw"] == "۰۴۹*****۹۹"
    assert sanitized["evidence"]["normalized"] == "049*****99"
    assert sanitized["visual_anomalies"][0]["code"] == "DIGIT_TAMPERING"
    # The original payload is not mutated.
    assert payload["extraction"]["holder_name"] == "سارا محمدی"


def test_sanitize_report_payload_masks_narrative_section_and_finding_ids() -> None:
    payload = {
        "layer3": {
            "extraction": {
                "holder_name": "سارا محمدی",
                "national_id_raw": "0499370899",
                "items": [{"description": "دارو", "quantity": "1"}],
            },
            "narrative_fa": "بیمار سارا محمدی داروی خاصی مصرف کرده است.",
        },
        "findings": [
            {
                "code": "L4_NATIONAL_ID_INVALID",
                "title_fa": "کد ملی نامعتبر",
                "detail_fa": "کد ملی استخراج‌شده «0499370899» معتبر نیست.",
                "evidence": {
                    "field": "national_id_raw",
                    "raw": "0499370899",
                    "normalized": "0499370899",
                },
            }
        ],
        "plain_report_fa": (
            "گزارش ساده تحلیل فاکتور بیمه\n\nنتیجه کلی\n- تصمیم پیشنهادی: تأیید"
            "\n\nمشاهدات بصری اولیهٔ VLM-A (توصیفی؛ فهرست کامل یافته‌ها در بخش «یافته‌ها» است):\n"
            "بیمار سارا محمدی داروی خاصی مصرف کرده است."
            "\n\nتوجه: این بررسی‌ها با خطا مواجه شدند: استخراج VLM"
        ),
    }

    sanitized = sanitize_artifact_payload(payload)
    text = json.dumps(sanitized, ensure_ascii=False)

    assert "سارا محمدی" not in text
    assert "0499370899" not in text
    assert "داروی خاصی" not in text
    assert "کد ملی نامعتبر" in text
    assert sanitized["findings"][0]["detail_fa"].endswith("«049*****99» معتبر نیست.")
    assert sanitized["findings"][0]["evidence"]["raw"] == "049*****99"
    assert sanitized["findings"][0]["evidence"]["normalized"] == "049*****99"
    assert sanitized["plain_report_fa"].endswith(
        "مشاهدات بصری اولیهٔ VLM-A (توصیفی؛ فهرست کامل یافته‌ها در بخش «یافته‌ها» است):\n***\n\n"
        "توجه: این بررسی‌ها با خطا مواجه شدند: استخراج VLM"
    )


def test_sanitize_vlm_response_text_handles_json_fences_and_plain_text() -> None:
    payload = {
        "extraction": {
            "holder_name": "سارا محمدی",
            "national_id_raw": "0499370899",
            "items": [{"description": "آزمایش خون", "quantity": "1"}],
        },
        "narrative_fa": "مشاهده پزشکی",
    }
    fenced = "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    raw = sanitize_vlm_response_text(fenced)
    parsed = json.loads(raw)
    assert parsed["extraction"]["holder_name"] == "***"
    assert parsed["extraction"]["national_id_raw"] == "049*****99"
    assert parsed["extraction"]["items"][0]["description"] == "***"
    assert parsed["narrative_fa"] == "***"

    assert sanitize_vlm_response_text("not json 0499370899") == "not json 049*****99"
    assert sanitize_vlm_response_text("plain text") == "plain text"


def test_sanitize_vlm_response_text_keeps_non_json_list_and_scalar() -> None:
    assert sanitize_vlm_response_text("[1, 2]") == "[1, 2]"
    assert sanitize_vlm_response_text("42") == "42"


def test_prune_old_artifacts_removes_only_expired_entries(tmp_path: Path) -> None:
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    artifacts = tmp_path / "artifacts"
    old_run = artifacts / "old-run"
    old_run.mkdir(parents=True)
    old_file = old_run / "report.json"
    old_file.write_text("{}", encoding="utf-8")
    old_ts = (now - timedelta(days=31)).timestamp()
    os.utime(old_file, (old_ts, old_ts))
    os.utime(old_run, (old_ts, old_ts))

    recent_run = artifacts / "recent-run"
    recent_run.mkdir(parents=True)
    recent_file = recent_run / "report.json"
    recent_file.write_text("{}", encoding="utf-8")
    recent_ts = (now - timedelta(days=5)).timestamp()
    os.utime(recent_file, (recent_ts, recent_ts))
    os.utime(recent_run, (recent_ts, recent_ts))

    mixed_dir = artifacts / "mixed-run"
    mixed_dir.mkdir()
    mixed_old = mixed_dir / "old.json"
    mixed_old.write_text("{}", encoding="utf-8")
    os.utime(mixed_old, (old_ts, old_ts))
    mixed_new = mixed_dir / "report.json"
    mixed_new.write_text("{}", encoding="utf-8")
    os.utime(mixed_new, (recent_ts, recent_ts))
    os.utime(mixed_dir, (recent_ts, recent_ts))

    old_loose_file = artifacts / "old-result.json"
    old_loose_file.write_text("{}", encoding="utf-8")
    os.utime(old_loose_file, (old_ts, old_ts))

    removed = prune_old_artifacts(artifacts, 30, now=now)

    assert removed == ["old-result.json", "old-run"]
    assert not old_run.exists()
    assert not old_loose_file.exists()
    assert recent_run.is_dir()
    assert mixed_dir.is_dir()
    assert prune_old_artifacts(tmp_path / "missing", 30, now=now) == []


def test_prune_old_artifacts_rejects_non_positive_retention(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="retention_days"):
        prune_old_artifacts(tmp_path, 0)
