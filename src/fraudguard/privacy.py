"""Privacy masking for persisted raw VLM traces and diagnostics.

Raw VLM output is never stored by default (``Settings.store_raw_vlm=False``).
When storage is explicitly enabled, :func:`sanitize_vlm_response_text` masks
personal names, national IDs and medical free-text/stamps inside JSON responses
before the trace is written (zero-training plan §12.7).
"""

from __future__ import annotations

import json
import re

MASK = "***"
_NAME_KEYS = frozenset(
    {
        "holder_name",
        "patient_name",
        "insured_name",
        "vendor_name",
        "first_name",
        "last_name",
        "full_name",
    }
)
_NATIONAL_ID_KEYS = frozenset({"national_id_raw", "national_id", "national_code"})
_MEDICAL_TEXT_KEYS = frozenset({"narrative_fa", "description", "stamps"})
_TEXT_PII_KEYS = frozenset(
    {"detail_fa", "title_fa", "evidence_fa", "location_hint", "summary_fa"}
)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
_NATIONAL_ID_TEXT_RE = re.compile(r"(?<![\d۰-۹٠-٩])([\d۰-۹٠-٩]{10})(?![\d۰-۹٠-٩])")
_NARRATIVE_HEADER = (
    "\nمشاهدات بصری اولیهٔ VLM-A (توصیفی؛ فهرست کامل یافته‌ها در بخش «یافته‌ها» است):\n"
)
_ATTENTION_HEADER = "\n\nتوجه:"


def mask_national_id(value: str) -> str:
    """Mask the middle digits of a national ID, preserving script and separators."""
    digit_positions = [index for index, char in enumerate(value) if char.isdigit()]
    if len(digit_positions) <= 5:
        return "".join("*" if char.isdigit() else char for char in value)
    keep = set(digit_positions[:3]) | set(digit_positions[-2:])
    return "".join(
        char if not char.isdigit() else (char if index in keep else "*")
        for index, char in enumerate(value)
    )


def _mask_medical_value(value: object) -> object:
    if isinstance(value, str):
        return MASK if value.strip() else value
    if isinstance(value, list):
        return [
            MASK if isinstance(item, str) and item.strip() else _sanitize_payload(item)
            for item in value
        ]
    return _sanitize_payload(value)


def _mask_national_ids_in_text(text: str) -> str:
    return _NATIONAL_ID_TEXT_RE.sub(
        lambda match: mask_national_id(match.group(1)), text
    )


def _mask_plain_report_narrative(text: str) -> str:
    start = text.find(_NARRATIVE_HEADER)
    if start == -1:
        return text
    body_start = start + len(_NARRATIVE_HEADER)
    tail = text.find(_ATTENTION_HEADER, body_start)
    if tail == -1:
        return text[:body_start] + MASK
    return text[:body_start] + MASK + text[tail:]


def _sanitize_mapping(mapping: dict[object, object]) -> dict[object, object]:
    field_hint = mapping.get("field")
    national_id_context = (
        isinstance(field_hint, str) and field_hint in _NATIONAL_ID_KEYS
    )
    result: dict[object, object] = {}
    for key, value in mapping.items():
        key_text = str(key)
        if key_text in _NAME_KEYS:
            if isinstance(value, str) and value.strip():
                result[key] = MASK
            else:
                result[key] = _sanitize_payload(value)
        elif key_text in _NATIONAL_ID_KEYS:
            if isinstance(value, str) and value.strip():
                result[key] = mask_national_id(value)
            else:
                result[key] = _sanitize_payload(value)
        elif (
            national_id_context
            and key_text in {"raw", "normalized"}
            and isinstance(value, str)
        ):
            result[key] = mask_national_id(value) if value.strip() else value
        elif key_text in _MEDICAL_TEXT_KEYS:
            result[key] = _mask_medical_value(value)
        elif key_text == "plain_report_fa" and isinstance(value, str):
            result[key] = _mask_national_ids_in_text(_mask_plain_report_narrative(value))
        elif key_text in _TEXT_PII_KEYS and isinstance(value, str):
            result[key] = _mask_national_ids_in_text(value)
        else:
            result[key] = _sanitize_payload(value)
    return result


def _sanitize_payload(value: object) -> object:
    if isinstance(value, dict):
        return _sanitize_mapping(value)
    if isinstance(value, list):
        return [_sanitize_payload(item) for item in value]
    return value


def sanitize_artifact_payload(payload: object) -> object:
    """Return a deep copy of a JSON-like payload with PII/medical fields masked."""
    return _sanitize_payload(payload)


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    match = _CODE_FENCE_RE.fullmatch(stripped)
    return match.group(1).strip() if match else stripped


def sanitize_vlm_response_text(text: str) -> str:
    """Sanitize a raw VLM response string (JSON structure-aware, text fallback)."""
    candidate = _strip_code_fence(text)
    try:
        payload = json.loads(candidate)
    except (ValueError, TypeError):
        return _mask_national_ids_in_text(text)
    if isinstance(payload, (dict, list)):
        return json.dumps(_sanitize_payload(payload), ensure_ascii=False)
    return text
