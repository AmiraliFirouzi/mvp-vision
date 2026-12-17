"""Tests for layer 3 VLM analysis (no network; mock or scripted clients)."""

import hashlib
import json
from pathlib import Path

import pytest

from fraudguard.layers.layer3_vlm import SYSTEM_PROMPT, analyze
from fraudguard.schemas import (
    CheckStatus,
    InvoiceExtraction,
    Layer3Report,
    LayerStatus,
    Severity,
)
from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.mock import MockVLMClient


class _ScriptedClient(VLMClient):
    model = "scripted-vlm"
    is_mock = False

    def __init__(self, responses: list[str | Exception]) -> None:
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
        item = self._responses[len(self.calls) - 1]
        if isinstance(item, Exception):
            raise item
        return item


def _valid_payload(narrative: str = "مهر فروشنده در پایین سند دیده می‌شود.") -> str:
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
            "narrative_fa": narrative,
        },
        ensure_ascii=False,
    )


def test_analyze_with_mock_client_succeeds(tmp_path: Path) -> None:
    image_bytes = b"mock-image"
    digest = hashlib.sha256(image_bytes).hexdigest()
    (tmp_path / f"{digest}.mock.json").write_text(
        _valid_payload(), encoding="utf-8"
    )

    report = analyze(image_bytes, client=MockVLMClient(sidecar_dir=tmp_path))

    assert report.status is LayerStatus.OK
    assert isinstance(report.extraction, InvoiceExtraction)
    assert report.extraction.items
    assert report.narrative_fa
    assert not any(ch.isdigit() for ch in report.narrative_fa)
    assert report.mock is True
    assert report.model == "mock-vlm"
    assert report.latency_ms >= 0
    assert report.findings == []
    assert Layer3Report.model_validate_json(report.model_dump_json()) == report


def test_analyze_with_mock_client_without_sidecar_fails_softly() -> None:
    report = analyze(b"mock-image", client=MockVLMClient())

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert report.narrative_fa is None
    assert report.mock is True
    assert report.model == "mock-vlm"
    assert report.findings == []


def test_analyze_parses_code_fenced_response() -> None:
    fenced = f"```json\n{_valid_payload('روایت داخل حصار')}\n```"
    client = _ScriptedClient([fenced])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.narrative_fa == "روایت داخل حصار"
    assert len(client.calls) == 1


def test_analyze_repairs_invalid_json_once() -> None:
    client = _ScriptedClient(["not valid json", _valid_payload("روایت ترمیم‌شده")])

    report = analyze(b"img", client=client, context="شواهد آزمایشگاهی")

    assert report.status is LayerStatus.OK
    assert report.narrative_fa == "روایت ترمیم‌شده"
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "not valid json" in repair_prompt
    assert "شواهد آزمایشگاهی" not in repair_prompt
    assert "شواهد آزمایشگاهی" not in client.calls[0]["user_prompt"]
    assert "خطا" in repair_prompt


def test_analyze_repairs_schema_violation() -> None:
    invalid = json.dumps({"extraction": {}, "narrative_fa": "x", "extra": 1})
    client = _ScriptedClient([invalid, _valid_payload("روایت دوم")])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.narrative_fa == "روایت دوم"
    assert len(client.calls) == 2


def test_analyze_fails_when_repair_also_invalid() -> None:
    client = _ScriptedClient(["bad one", "bad two"])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert report.narrative_fa is None
    assert report.model == "scripted-vlm"
    assert report.mock is False
    assert report.latency_ms >= 0
    assert report.findings == []
    assert len(client.calls) == 2
    assert Layer3Report.model_validate_json(report.model_dump_json()) == report


def test_analyze_vlm_error_does_not_retry() -> None:
    client = _ScriptedClient([VLMError("timeout"), _valid_payload()])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert report.narrative_fa is None
    assert len(client.calls) == 1


def test_analyze_error_during_repair_is_soft_failure() -> None:
    client = _ScriptedClient(["bad", VLMError("network down")])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert len(client.calls) == 2


def test_analyze_prompt_contents() -> None:
    context = "ناحیه مشکوک در گوشه پایین؛ متادیتا پاک‌شده"
    client = _ScriptedClient([_valid_payload()])

    analyze(b"img", client=client, context=context, mime_type="image/png")

    call = client.calls[0]
    assert call["image_bytes"] == b"img"
    assert call["mime_type"] == "image/png"
    system_prompt = call["system_prompt"]
    assert system_prompt == SYSTEM_PROMPT
    assert isinstance(system_prompt, str)
    assert "جمع" in system_prompt
    assert "ضرب" in system_prompt
    assert "محاسبه" in system_prompt
    assert "declared_total" in system_prompt
    assert "extraction" in system_prompt
    assert "narrative_fa" in system_prompt
    assert "شمسی یا میلادی" in system_prompt
    assert "ارقام انگلیسی" in system_prompt
    assert "فارسی یا انگلیسی" in system_prompt
    assert "document_type" in system_prompt
    assert "subtotal" in system_prompt
    assert "tax_and_fees" in system_prompt
    assert "insurance_share" in system_prompt
    assert "payable_total" in system_prompt
    assert "patient_share" in system_prompt
    assert "police_report" in system_prompt
    assert "holder_name" in system_prompt
    assert "national_id_raw" in system_prompt
    assert "بدون تبدیل ارقام" in system_prompt
    assert "visual_anomalies" in system_prompt
    assert "تایپیست اصلاح‌گر" in system_prompt
    assert "هرگز آن را در ذهنت کامل نکن" in system_prompt
    assert "WHITE_OUT_ERASE" in system_prompt
    assert "DIGIT_TAMPERING" in system_prompt
    assert "FONT_MISMATCH" in system_prompt
    assert "ALIGNMENT_ANOMALY" in system_prompt
    assert "HANDWRITTEN_ALTERATION" in system_prompt
    assert "STAMP_SIGNATURE_SUSPICIOUS" in system_prompt
    assert "PRICE_UNREALISTIC" in system_prompt
    assert "NAME_FONT_MISMATCH" in system_prompt
    assert "NUMERAL_SCRIPT_INCONSISTENCY" in system_prompt
    assert "نام صاحب سند، نام بیمه‌شده یا کد ملی" in system_prompt
    assert "همگی فارسی یا همگی انگلیسی/عربی" in system_prompt
    assert "کد ملی فارسی ولی بقیه اعداد انگلیسی" in system_prompt
    assert "قاعده صفر و null" in system_prompt
    assert "هرگز 0 جایگزین null نکن" in system_prompt
    assert "شماره ردیف" in system_prompt
    assert "مبلغ بیمه‌ای" in system_prompt
    assert "غیر بیمه‌ای" in system_prompt
    assert "unit_price و line_total را فقط از ستون‌های صریح" in system_prompt
    assert "patient_copay" in system_prompt
    assert "non_covered_total" in system_prompt
    assert "نقش‌محور" in system_prompt
    assert "سهم بیمار/بیمه‌شده" in system_prompt
    assert "سهم سازمان/شرکت بیمه‌گر" in system_prompt
    assert "غیر بیمه‌ای یا خارج از تعهد" in system_prompt
    user_prompt = call["user_prompt"]
    assert isinstance(user_prompt, str)
    assert "خلاصه شواهد لایه‌های ۰، ۱ و ۲" not in user_prompt
    assert context not in user_prompt
    assert "متادیتا" not in user_prompt
    assert "ناحیه مشکوک" not in user_prompt
    assert "pixel_risk" not in system_prompt
    assert "خلاصه شواهد" not in system_prompt


def test_analyze_ignores_classical_context_in_prompts() -> None:
    context = (
        "pixel_risk=99؛ متادیتا: نشانه‌های ویرایش=Adobe Photoshop؛ "
        "ناحیه مشکوک در گوشه پایین"
    )
    with_context = _ScriptedClient([_valid_payload()])
    without_context = _ScriptedClient([_valid_payload()])

    analyze(b"img", client=with_context, context=context)
    analyze(b"img", client=without_context)

    assert (
        with_context.calls[0]["user_prompt"]
        == without_context.calls[0]["user_prompt"]
    )
    assert context not in with_context.calls[0]["user_prompt"]
    assert "خلاصه شواهد لایه‌های ۰، ۱ و ۲" not in with_context.calls[0]["user_prompt"]


def test_analyze_normalizes_formatted_money_strings_without_repair() -> None:
    payload = json.dumps(
        {
            "extraction": {
                "vendor_name": "رستوران نمونه",
                "invoice_number": None,
                "issue_date_raw": "1403/07/12",
                "items": [
                    {
                        "description": "سالاد سزار",
                        "quantity": "۱",
                        "unit_price": "۵٬۲۵۰٬۰۰۰ ریال",
                        "line_total": "5,250,000",
                    },
                    {
                        "description": "نوشابه",
                        "quantity": "1",
                        "unit_price": "210,000",
                        "line_total": "210,000",
                    },
                ],
                "declared_total": "10,200,000",
                "stamps": [],
                "handwritten": False,
            },
            "narrative_fa": "مهر فروشنده دیده می‌شود.",
        },
        ensure_ascii=False,
    )
    client = _ScriptedClient([payload])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 1
    extraction = report.extraction
    assert extraction is not None
    assert extraction.declared_total == 10200000
    first, second = extraction.items
    assert first.quantity == 1
    assert first.unit_price == 5250000
    assert first.line_total == 5250000
    assert second.unit_price == 210000
    assert second.line_total == 210000


def test_analyze_normalizes_extended_money_fields_without_repair() -> None:
    payload = json.dumps(
        {
            "extraction": {
                "document_type": "medical_prescription",
                "vendor_name": "داروخانه نمونه",
                "issue_date_raw": "1405/09/26",
                "items": [
                    {
                        "description": "قرص A",
                        "quantity": "۲",
                        "unit_price": "100,000",
                        "line_total": "200,000",
                        "insurance_share": "140,000",
                        "patient_share": "60,000",
                    }
                ],
                "subtotal": "۳۵۰٬۰۰۰ ریال",
                "discount": "",
                "tax_and_fees": "10,000",
                "insurance_share": "245,000",
                "patient_copay": "۶۰٬۰۰۰ ریال",
                "non_covered_total": "55,000",
                "payable_total": "115,000",
                "declared_total": "",
                "stamps": [],
                "handwritten": False,
            },
            "narrative_fa": "نسخه با مهر سازمان دیده می‌شود.",
        },
        ensure_ascii=False,
    )
    client = _ScriptedClient([payload])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 1
    extraction = report.extraction
    assert extraction is not None
    assert extraction.document_type.value == "medical_prescription"
    assert extraction.subtotal == 350000
    assert extraction.discount is None
    assert extraction.tax_and_fees == 10000
    assert extraction.insurance_share == 245000
    assert extraction.patient_copay == 60000
    assert extraction.non_covered_total == 55000
    assert extraction.payable_total == 115000
    assert extraction.declared_total is None
    item = extraction.items[0]
    assert item.insurance_share == 140000
    assert item.patient_share == 60000


def test_analyze_converts_visual_anomalies_to_findings() -> None:
    base = json.loads(_valid_payload())
    base["visual_anomalies"] = [
        {
            "code": "WHITE_OUT_ERASE",
            "severity": "high",
            "title_fa": "لکه سفید پاک‌کن روی رقم",
            "detail_fa": "لکه سفید روی رقم دوم دیده می‌شود.",
            "location_hint": "ردیف دوم، ستون قیمت کل",
        },
        {
            "code": "FONT_MISMATCH",
            "severity": "medium",
            "title_fa": "اختلاف فونت رقم",
            "detail_fa": "ضخامت رقم آخر متفاوت است.",
            "location_hint": None,
        },
    ]
    client = _ScriptedClient([json.dumps(base, ensure_ascii=False)])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.extraction is not None
    assert [finding.code for finding in report.findings] == [
        "L3_WHITE_OUT_ERASE",
        "L3_FONT_MISMATCH",
    ]
    first, second = report.findings
    assert first.layer == 3
    assert first.severity.value == "high"
    assert first.title_fa == "لکه سفید پاک‌کن روی رقم"
    assert first.evidence["location_hint"] == "ردیف دوم، ستون قیمت کل"
    assert second.severity.value == "medium"
    assert "location_hint" not in second.evidence
    assert Layer3Report.model_validate_json(report.model_dump_json()) == report


def test_analyze_converts_name_font_and_numeral_script_anomalies() -> None:
    base = json.loads(_valid_payload())
    base["visual_anomalies"] = [
        {
            "code": "NAME_FONT_MISMATCH",
            "severity": "high",
            "title_fa": "فونت نام بیمه‌شده ناهمگون است",
            "detail_fa": "نام بیمه‌شده با فونت متفاوت از بقیه متن چاپ شده است.",
            "location_hint": "بخش نام بیمه‌شده",
        },
        {
            "code": "NUMERAL_SCRIPT_INCONSISTENCY",
            "severity": "high",
            "title_fa": "ناهمگونی خط ارقام در سند",
            "detail_fa": "کد ملی با ارقام فارسی و بقیه اعداد با ارقام انگلیسی نوشته شده‌اند.",
            "location_hint": "فیلد کد ملی",
        },
    ]
    client = _ScriptedClient([json.dumps(base, ensure_ascii=False)])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert [finding.code for finding in report.findings] == [
        "L3_NAME_FONT_MISMATCH",
        "L3_NUMERAL_SCRIPT_INCONSISTENCY",
    ]
    assert all(finding.layer == 3 for finding in report.findings)
    assert all(finding.severity.value == "high" for finding in report.findings)
    assert report.findings[0].evidence["location_hint"] == "بخش نام بیمه‌شده"
    assert report.findings[1].evidence["anomaly_code"] == "NUMERAL_SCRIPT_INCONSISTENCY"


def test_analyze_visual_anomaly_critical_severity_triggers_repair() -> None:
    invalid = json.loads(_valid_payload())
    invalid["visual_anomalies"] = [
        {
            "code": "WHITE_OUT_ERASE",
            "severity": "critical",
            "title_fa": "x",
            "detail_fa": "y",
        }
    ]
    client = _ScriptedClient(
        [json.dumps(invalid, ensure_ascii=False), _valid_payload("روایت ترمیم‌شده")]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.narrative_fa == "روایت ترمیم‌شده"
    assert report.findings == []
    assert len(client.calls) == 2


def test_analyze_absent_visual_anomalies_defaults_to_empty() -> None:
    client = _ScriptedClient([_valid_payload()])
    report = analyze(b"img", client=client)
    assert report.status is LayerStatus.OK
    assert report.findings == []


def test_analyze_preserves_raw_identity_fields_and_digit_script() -> None:
    payload = json.loads(_valid_payload())
    payload["extraction"]["holder_name"] = "سارا محمدی"
    payload["extraction"]["national_id_raw"] = "۰۴۹۹۳۷۰۸۹۹"
    payload["extraction"]["invoice_number"] = "۱۲۳۴۵"
    client = _ScriptedClient([json.dumps(payload, ensure_ascii=False)])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 1
    extraction = report.extraction
    assert extraction is not None
    assert extraction.holder_name == "سارا محمدی"
    assert extraction.national_id_raw == "۰۴۹۹۳۷۰۸۹۹"
    assert extraction.invoice_number == "۱۲۳۴۵"


def test_analyze_unparseable_money_string_still_requests_repair() -> None:
    broken = _valid_payload().replace('"250001.00"', '"نامشخص"', 1)
    client = _ScriptedClient([broken, _valid_payload("روایت ترمیم‌شده")])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.narrative_fa == "روایت ترمیم‌شده"
    assert len(client.calls) == 2


def test_analyze_empty_image_bytes_raises() -> None:
    client = _ScriptedClient([_valid_payload()])

    with pytest.raises(ValueError):
        analyze(b"", client=client)

    assert client.calls == []


def _suspicious_zero_payload() -> str:
    payload = json.loads(_valid_payload())
    payload["extraction"]["items"][0]["unit_price"] = "0"
    payload["extraction"]["items"][0]["line_total"] = "0"
    payload["extraction"]["declared_total"] = "0"
    return json.dumps(payload, ensure_ascii=False)


def _sequential_quantities_payload() -> str:
    items = [
        {
            "description": f"خدمت {index}",
            "quantity": str(index),
            "unit_price": "1000",
            "line_total": str(1000 * index),
        }
        for index in range(1, 5)
    ]
    payload = {
        "extraction": {
            "vendor_name": "فروشنده",
            "issue_date_raw": "1405/09/26",
            "items": items,
            "declared_total": "10000",
        },
        "visual_anomalies": [],
        "narrative_fa": "سند شامل چند ردیف است.",
    }
    return json.dumps(payload, ensure_ascii=False)


def test_analyze_quality_repair_fixes_zero_price_with_one_retry() -> None:
    client = _ScriptedClient([_suspicious_zero_payload(), _valid_payload()])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "الگوهای مشکوک" in repair_prompt
    assert "null" in repair_prompt
    assert "unit_price" in repair_prompt
    assert report.extraction is not None
    assert report.extraction.items[0].unit_price == pytest.approx(125000.50)
    assert report.findings == []


def _anomaly(
    *,
    code: str = "DIGIT_TAMPERING",
    severity: str = "high",
    title_fa: str = "دستکاری رقم",
    detail_fa: str = "رقم مبلغ با فونت متفاوت از ارقام کناری است.",
    location_hint: str | None = "مبلغ کل",
) -> dict[str, object]:
    return {
        "code": code,
        "severity": severity,
        "title_fa": title_fa,
        "detail_fa": detail_fa,
        "location_hint": location_hint,
    }


def test_quality_repair_preserves_previous_visual_anomalies() -> None:
    main_payload = json.loads(_suspicious_zero_payload())
    main_payload["visual_anomalies"] = [_anomaly(detail_fa="مشاهده اولیه")]
    repair_payload = json.loads(_valid_payload())
    repair_payload["visual_anomalies"] = []
    client = _ScriptedClient(
        [
            json.dumps(main_payload, ensure_ascii=False),
            json.dumps(repair_payload, ensure_ascii=False),
        ]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.extraction is not None
    assert report.extraction.items[0].unit_price == pytest.approx(125000.50)
    assert [finding.code for finding in report.findings] == ["L3_DIGIT_TAMPERING"]
    finding = report.findings[0]
    assert finding.severity is Severity.HIGH
    assert finding.detail_fa == "مشاهده اولیه"
    assert finding.evidence["location_hint"] == "مبلغ کل"


def test_quality_repair_deduplicates_keeps_original_and_adds_new_anomalies() -> None:
    main_payload = json.loads(_suspicious_zero_payload())
    main_payload["visual_anomalies"] = [_anomaly(detail_fa="مشاهده اولیه")]
    repair_payload = json.loads(_valid_payload())
    repair_payload["visual_anomalies"] = [
        _anomaly(title_fa="عنوان بازنویسی‌شده", detail_fa="مشاهده بازنویسی‌شده"),
        _anomaly(
            code="WHITE_OUT_ERASE",
            title_fa="لکه سفید",
            detail_fa="لکه سفید روی تاریخ دیده می‌شود.",
            location_hint="تاریخ",
        ),
    ]
    client = _ScriptedClient(
        [
            json.dumps(main_payload, ensure_ascii=False),
            json.dumps(repair_payload, ensure_ascii=False),
        ]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert [finding.code for finding in report.findings] == [
        "L3_DIGIT_TAMPERING",
        "L3_WHITE_OUT_ERASE",
    ]
    assert report.findings[0].detail_fa == "مشاهده اولیه"
    assert report.findings[1].evidence["location_hint"] == "تاریخ"


def test_schema_repair_preserves_salvaged_valid_visual_anomalies() -> None:
    broken = json.loads(_valid_payload())
    broken["extraction"]["items"][0]["unit_price"] = "نامشخص"
    broken["visual_anomalies"] = [
        _anomaly(detail_fa="مشاهده معتبر از پاسخ اول"),
        {
            "code": "WHITE_OUT_ERASE",
            "severity": "critical",
            "title_fa": "x",
            "detail_fa": "y",
        },
    ]
    repair_payload = json.loads(_valid_payload())
    repair_payload["visual_anomalies"] = []
    client = _ScriptedClient(
        [
            json.dumps(broken, ensure_ascii=False),
            json.dumps(repair_payload, ensure_ascii=False),
        ]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert [finding.code for finding in report.findings] == ["L3_DIGIT_TAMPERING"]
    assert report.findings[0].detail_fa == "مشاهده معتبر از پاسخ اول"


def test_failed_json_repair_keeps_salvaged_visual_findings_on_error() -> None:
    broken = json.loads(_valid_payload())
    broken["extraction"]["items"][0]["unit_price"] = "نامشخص"
    broken["visual_anomalies"] = [_anomaly(detail_fa="شاهد پاسخ نامعتبر")]
    client = _ScriptedClient(
        [json.dumps(broken, ensure_ascii=False), VLMError("offline")]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert report.narrative_fa is None
    assert [finding.code for finding in report.findings] == ["L3_DIGIT_TAMPERING"]
    assert report.findings[0].detail_fa == "شاهد پاسخ نامعتبر"


def test_quality_repair_fixes_sequential_quantities() -> None:
    client = _ScriptedClient([_sequential_quantities_payload(), _valid_payload()])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "شماره ردیف" in repair_prompt
    assert "quantity" in repair_prompt
    assert report.extraction is not None
    assert [item.quantity for item in report.extraction.items] == [pytest.approx(2)]
    assert report.findings == []


def test_analyze_records_raw_trace_stages() -> None:
    suspicious = _suspicious_zero_payload()
    clean = _valid_payload()
    client = _ScriptedClient([suspicious, clean])
    trace: list[dict[str, object]] = []

    report = analyze(b"img", client=client, trace=trace)

    assert report.status is LayerStatus.OK
    assert [entry["stage"] for entry in trace] == ["main", "quality_repair"]
    assert trace[0]["response_text"] == suspicious
    assert trace[1]["response_text"] == clean
    assert trace[0]["model"] == "scripted-vlm"
    assert trace[0]["mock"] is False


def test_analyze_records_vlm_error_in_trace() -> None:
    client = _ScriptedClient([VLMError("timeout")])
    trace: list[dict[str, object]] = []

    report = analyze(b"img", client=client, trace=trace)

    assert report.status is LayerStatus.ERROR
    assert len(trace) == 1
    assert trace[0]["stage"] == "main"
    assert "timeout" in str(trace[0]["error"])
    assert "response_text" not in trace[0]


def test_analyze_unresolved_suspicious_extraction_emits_agreement_finding() -> None:
    suspicious = _sequential_quantities_payload()
    client = _ScriptedClient([suspicious, suspicious])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.extraction is not None
    assert len(report.extraction.items) == 4
    finding = next(f for f in report.findings if f.code == "L3_AMOUNT_DISAGREEMENT")
    assert finding.severity.value == "medium"
    assert finding.layer == 3
    codes = [issue["code"] for issue in finding.evidence["issues"]]
    assert codes == ["SEQUENTIAL_QUANTITIES"]


def test_analyze_quality_repair_vlm_error_keeps_extraction_with_finding() -> None:
    client = _ScriptedClient([_suspicious_zero_payload(), VLMError("offline")])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.extraction is not None
    assert report.extraction.items[0].unit_price == 0
    finding = next(f for f in report.findings if f.code == "L3_AMOUNT_DISAGREEMENT")
    assert finding.evidence["issues"][0]["code"] == "ZERO_PRICE_OR_TOTAL"


def test_analyze_quality_repair_invalid_json_keeps_extraction_with_finding() -> None:
    client = _ScriptedClient([_suspicious_zero_payload(), "not valid json"])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.extraction is not None
    assert any(f.code == "L3_AMOUNT_DISAGREEMENT" for f in report.findings)


def _role_swap_payload(*, swapped: bool) -> str:
    insurance, patient = (
        ("12031447", "30388453") if swapped else ("30388453", "12031447")
    )
    payload = {
        "extraction": {
            "document_type": "medical_prescription",
            "issue_date_raw": "1404/07/08",
            "items": [],
            "subtotal": "85979300",
            "tax_and_fees": "336000",
            "insurance_share": insurance,
            "patient_copay": patient,
            "non_covered_total": "43559400",
            "payable_total": "55926847",
            "declared_total": "55926847",
            "stamps": [],
            "handwritten": False,
        },
        "visual_anomalies": [],
        "narrative_fa": "سند دارای اجزای پرداخت است.",
    }
    return json.dumps(payload, ensure_ascii=False)


def test_analyze_quality_repair_fixes_swapped_payment_roles() -> None:
    swapped = _role_swap_payload(swapped=True)
    corrected = _role_swap_payload(swapped=False)
    client = _ScriptedClient([swapped, corrected])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "insurance_share" in repair_prompt
    assert "patient_copay" in repair_prompt
    assert "جابه‌جا" in repair_prompt
    assert report.extraction is not None
    assert report.extraction.insurance_share == 30388453
    assert report.extraction.patient_copay == 12031447
    assert report.findings == []


def test_analyze_correct_payment_roles_need_no_repair() -> None:
    client = _ScriptedClient([_role_swap_payload(swapped=False)])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 1
    assert report.findings == []


def test_analyze_unresolved_role_swap_is_flagged_not_silently_swapped() -> None:
    swapped = _role_swap_payload(swapped=True)
    client = _ScriptedClient([swapped, swapped])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.extraction is not None
    assert report.extraction.insurance_share == 12031447
    assert report.extraction.patient_copay == 30388453
    finding = next(f for f in report.findings if f.code == "L3_AMOUNT_DISAGREEMENT")
    codes = [issue["code"] for issue in finding.evidence["issues"]]
    assert codes == ["PAYMENT_ROLE_SWAP_SUSPECTED"]


def _mixed_script_payload() -> str:
    payload = json.loads(_valid_payload())
    payload["extraction"]["holder_name"] = "سارا محمدی"
    payload["extraction"]["national_id_raw"] = "۰۴۹۹۳۷۰۸۹۹"
    payload["extraction"]["invoice_number"] = "A-123"
    payload["extraction"]["issue_date_raw"] = "1405/09/26"
    return json.dumps(payload, ensure_ascii=False)


_SCRIPT_MIXED = json.dumps(
    {
        "national_id_raw": "۰۴۹۹۳۷۰۸۹۹",
        "invoice_number": "A-123",
        "issue_date_raw": "1405/09/26",
    },
    ensure_ascii=False,
)
_SCRIPT_UNIFORM = json.dumps(
    {
        "national_id_raw": "0499370899",
        "invoice_number": "A-123",
        "issue_date_raw": "1405/09/26",
    },
    ensure_ascii=False,
)


def test_analyze_script_check_detects_mixed_digit_scripts_from_focused_pass() -> None:
    client = _ScriptedClient([_mixed_script_payload(), _SCRIPT_MIXED])
    trace: list[dict[str, object]] = []

    report = analyze(b"img", client=client, script_check=True, trace=trace)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert [entry["stage"] for entry in trace] == ["main", "digit_scripts"]
    second_system = client.calls[1]["system_prompt"]
    second_user = client.calls[1]["user_prompt"]
    assert isinstance(second_system, str)
    assert isinstance(second_user, str)
    assert "تبدیل نکن" in second_system
    assert "national_id_raw" in second_user
    finding = next(
        f for f in report.findings if f.code == "L3_NUMERAL_SCRIPT_INCONSISTENCY"
    )
    assert report.subcheck_status["digit_scripts"] is CheckStatus.FOUND
    assert report.subcheck_status["typography"] is CheckStatus.SKIPPED
    assert finding.severity.value == "high"
    assert finding.layer == 3
    assert finding.evidence["source"] == "digit_script_pass"
    assert finding.evidence["scripts"] == ["latin", "persian"]
    assert finding.evidence["field_scripts"]["national_id_raw"] == ["persian"]
    assert "فارسی" in finding.detail_fa


def test_analyze_script_check_uniform_scripts_no_finding() -> None:
    client = _ScriptedClient([_mixed_script_payload(), _SCRIPT_UNIFORM])

    report = analyze(b"img", client=client, script_check=True)

    assert len(client.calls) == 2
    assert report.findings == []
    assert report.subcheck_status["digit_scripts"] is CheckStatus.PASSED


def test_analyze_script_check_error_is_soft() -> None:
    client = _ScriptedClient([_mixed_script_payload(), VLMError("timeout")])

    report = analyze(b"img", client=client, script_check=True)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.findings == []
    assert report.subcheck_status["digit_scripts"] is CheckStatus.ERROR


def test_analyze_script_check_invalid_json_is_soft() -> None:
    client = _ScriptedClient([_mixed_script_payload(), "not json"])

    report = analyze(b"img", client=client, script_check=True)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.findings == []
    assert report.subcheck_status["digit_scripts"] is CheckStatus.ERROR


def test_analyze_script_check_disabled_by_default() -> None:
    client = _ScriptedClient([_mixed_script_payload()])

    report = analyze(b"img", client=client)

    assert len(client.calls) == 1
    assert report.findings == []
    assert report.subcheck_status["digit_scripts"] is CheckStatus.SKIPPED


def test_analyze_script_check_not_applicable_when_fewer_than_two_raw_fields() -> None:
    payload = json.loads(_valid_payload())
    payload["extraction"]["invoice_number"] = None
    payload["extraction"]["issue_date_raw"] = None
    client = _ScriptedClient([json.dumps(payload, ensure_ascii=False)])

    report = analyze(b"img", client=client, script_check=True)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 1
    assert report.subcheck_status["digit_scripts"] is CheckStatus.NOT_APPLICABLE


def test_analyze_script_check_empty_focused_response_is_not_applicable() -> None:
    empty_scripts = json.dumps(
        {"national_id_raw": None, "invoice_number": None, "issue_date_raw": None}
    )
    client = _ScriptedClient([_mixed_script_payload(), empty_scripts])

    report = analyze(b"img", client=client, script_check=True)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.findings == []
    assert report.subcheck_status["digit_scripts"] is CheckStatus.NOT_APPLICABLE


def test_analyze_script_check_skips_when_visual_anomaly_already_reported() -> None:
    payload = json.loads(_mixed_script_payload())
    payload["visual_anomalies"] = [
        {
            "code": "NUMERAL_SCRIPT_INCONSISTENCY",
            "severity": "high",
            "title_fa": "ناهمگونی خط ارقام در سند",
            "detail_fa": "کد ملی فارسی و بقیه اعداد انگلیسی است.",
            "location_hint": "فیلد کد ملی",
        }
    ]
    client = _ScriptedClient([json.dumps(payload, ensure_ascii=False)])

    report = analyze(b"img", client=client, script_check=True)

    assert len(client.calls) == 1
    assert [f.code for f in report.findings] == ["L3_NUMERAL_SCRIPT_INCONSISTENCY"]
    assert report.subcheck_status["digit_scripts"] is CheckStatus.FOUND


def _payable_copy_payload(*, copied: bool) -> str:
    payload = json.loads(_valid_payload())
    extraction = payload["extraction"]
    extraction["holder_name"] = "سارا محمدی"
    extraction["items"] = [
        {
            "description": "دارو",
            "quantity": "1",
            "unit_price": "315000",
            "line_total": "315000",
            "insurance_share": "220500",
            "patient_share": "94500",
        }
    ]
    extraction["subtotal"] = "315000"
    extraction["tax_and_fees"] = "15000"
    extraction["insurance_share"] = "220500"
    extraction["patient_copay"] = "109500" if copied else None
    extraction["payable_total"] = "109500"
    extraction["declared_total"] = "109500"
    return json.dumps(payload, ensure_ascii=False)


def test_analyze_quality_repair_fixes_payable_copied_into_patient_copay() -> None:
    suspicious = _payable_copy_payload(copied=True)
    corrected = _payable_copy_payload(copied=False)
    client = _ScriptedClient([suspicious, corrected])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "patient_copay" in repair_prompt
    assert "payable_total" in repair_prompt
    assert report.extraction is not None
    assert report.extraction.patient_copay is None
    assert report.findings == []


def test_analyze_unresolved_payable_copy_emits_agreement_finding() -> None:
    suspicious = _payable_copy_payload(copied=True)
    client = _ScriptedClient([suspicious, suspicious])

    report = analyze(b"img", client=client)

    assert len(client.calls) == 2
    finding = next(f for f in report.findings if f.code == "L3_AMOUNT_DISAGREEMENT")
    codes = [issue["code"] for issue in finding.evidence["issues"]]
    assert codes == ["PAYABLE_COPIED_INTO_PATIENT_COPAY"]


def test_analyze_correct_payable_without_patient_copay_needs_no_repair() -> None:
    client = _ScriptedClient([_payable_copy_payload(copied=False)])

    report = analyze(b"img", client=client)

    assert len(client.calls) == 1
    assert report.findings == []


def test_analyze_flags_share_column_copied_into_line_total() -> None:
    payload = json.loads(_valid_payload())
    payload["extraction"]["items"][0]["quantity"] = "10"
    payload["extraction"]["items"][0]["unit_price"] = "1000"
    payload["extraction"]["items"][0]["line_total"] = "1000"
    payload["extraction"]["items"][0]["insurance_share"] = "1000"
    payload["extraction"]["items"][0]["patient_share"] = "0"
    payload["extraction"]["declared_total"] = "1000"
    client = _ScriptedClient(
        [json.dumps(payload, ensure_ascii=False), _valid_payload()]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "insurance_share" in repair_prompt
    assert report.findings == []
