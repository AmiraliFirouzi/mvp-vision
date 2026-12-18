"""Tests for extraction-only VLM-A analysis (no network; mock or scripted clients)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from fraudguard.layers.layer3_vlm import (
    CROP_REREAD_LINEAGE_ID,
    CROP_REREAD_SYSTEM_PROMPT,
    QUALITY_REPAIR_LINEAGE_ID,
    REREAD_REASON_AMBIGUOUS,
    REREAD_REASON_CONTRADICTION,
    REREAD_REASON_UNREADABLE,
    SYSTEM_PROMPT,
    analyze,
    crop_reread_targets,
    field_values_agree,
    reread_field_crop,
)
from fraudguard.schemas import (
    VLM_A_LINEAGE_ID,
    AuditCheck,
    CheckStatus,
    ExtractedField,
    InvoiceExtraction,
    Layer3Report,
    LayerStatus,
    ReadStatus,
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
        return str(item)


def _extraction_dict(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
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
    }
    payload.update(overrides)
    return payload


def _field_metadata(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "payable_total": {
            "value_raw": "250001.00",
            "value_normalized": "250001.00",
            "bbox_normalized": [0.2, 0.7, 0.5, 0.08],
            "read_status": "READABLE",
            "lineage_id": "vlm-a-extraction",
        },
        "issue_date_raw": {
            "value_raw": "1405/09/26",
            "value_normalized": "1405/09/26",
            "bbox_normalized": None,
            "read_status": "READABLE",
            "lineage_id": "vlm-a-extraction",
        },
    }
    payload.update(overrides)
    return payload


def _valid_payload(
    *,
    extraction: dict[str, object] | None = None,
    field_metadata: dict[str, object] | None = None,
) -> str:
    payload: dict[str, object] = {
        "extraction": extraction or _extraction_dict(),
        "field_metadata": field_metadata or _field_metadata(),
    }
    return json.dumps(payload, ensure_ascii=False)


def test_analyze_with_mock_client_reads_role_a_sidecar(tmp_path: Path) -> None:
    image_bytes = b"mock-image"
    digest = hashlib.sha256(image_bytes).hexdigest()
    (tmp_path / f"{digest}.vlm-a.mock.json").write_text(
        _valid_payload(), encoding="utf-8"
    )

    report = analyze(
        image_bytes,
        client=MockVLMClient(sidecar_dir=tmp_path, role="a"),
    )

    assert report.status is LayerStatus.OK
    assert isinstance(report.extraction, InvoiceExtraction)
    assert report.extraction.items
    assert report.extraction.field_metadata["payable_total"].read_status is (
        ReadStatus.READABLE
    )
    assert (
        report.extraction.field_metadata["payable_total"].lineage_id
        == VLM_A_LINEAGE_ID
    )
    assert report.mock is True
    assert report.model == "mock-vlm"
    assert report.latency_ms >= 0
    assert report.findings == []
    assert report.subcheck_status == {}
    assert not hasattr(report, "narrative_fa")
    assert Layer3Report.model_validate_json(report.model_dump_json()) == report


def test_analyze_with_mock_client_without_sidecar_fails_softly() -> None:
    report = analyze(b"mock-image", client=MockVLMClient())

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert report.mock is True
    assert report.model == "mock-vlm"
    assert report.findings == []


def test_analyze_parses_code_fenced_response() -> None:
    fenced = f"```json\n{_valid_payload()}\n```"
    client = _ScriptedClient([fenced])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.extraction is not None
    assert report.extraction.invoice_number == "A-123"
    assert len(client.calls) == 1


@pytest.mark.parametrize(
    "legacy_key",
    ["visual_anomalies", "narrative_fa"],
)
def test_analyze_rejects_visual_or_narrative_fields_from_vlm_a(
    legacy_key: str,
) -> None:
    payload = json.loads(_valid_payload())
    payload[legacy_key] = [] if legacy_key == "visual_anomalies" else "روایت"
    invalid = json.dumps(payload, ensure_ascii=False)
    client = _ScriptedClient([invalid, invalid])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
    assert report.findings == []
    assert len(client.calls) == 2


def test_analyze_repairs_invalid_json_once() -> None:
    client = _ScriptedClient(["not valid json", _valid_payload()])

    report = analyze(b"img", client=client, context="شواهد آزمایشگاهی")

    assert report.status is LayerStatus.OK
    assert report.extraction is not None
    assert report.extraction.invoice_number == "A-123"
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "not valid json" in repair_prompt
    assert "شواهد آزمایشگاهی" not in repair_prompt
    assert "شواهد آزمایشگاهی" not in client.calls[0]["user_prompt"]
    assert "خطا" in repair_prompt


def test_analyze_repairs_schema_violation() -> None:
    invalid = json.dumps({"extraction": {}, "extra": 1})
    client = _ScriptedClient([invalid, _valid_payload()])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.extraction is not None
    assert len(client.calls) == 2


def test_analyze_fails_when_repair_also_invalid() -> None:
    client = _ScriptedClient(["bad one", "bad two"])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.ERROR
    assert report.extraction is None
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
    assert "field_metadata" in system_prompt
    assert "read_status" in system_prompt
    assert "bbox_normalized" in system_prompt
    assert "READABLE" in system_prompt
    assert "UNREADABLE" in system_prompt
    assert "MISSING" in system_prompt
    assert "AMBIGUOUS" in system_prompt
    assert "شمسی یا میلادی" in system_prompt
    assert "ارقام انگلیسی" in system_prompt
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
    assert "تایپیست اصلاح‌گر" in system_prompt
    assert "هرگز آن را در ذهنت کامل نکن" in system_prompt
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
    # Visual forgery analysis and narrative belong to VLM-B, not VLM-A.
    assert "visual_anomalies" not in system_prompt
    assert "narrative_fa" not in system_prompt
    assert "WHITE_OUT_ERASE" not in system_prompt
    assert "DIGIT_TAMPERING" not in system_prompt
    assert "NAME_FONT_MISMATCH" not in system_prompt
    assert "NUMERAL_SCRIPT_INCONSISTENCY" not in system_prompt
    assert "فهرست بازرسی بصری" not in system_prompt
    user_prompt = call["user_prompt"]
    assert isinstance(user_prompt, str)
    assert "خلاصه شواهد لایه‌های ۰، ۱ و ۲" not in user_prompt
    assert context not in user_prompt
    assert "متادیتا" not in user_prompt
    assert "ناحیه مشکوک" not in user_prompt
    assert "pixel_risk" not in system_prompt
    assert "خلاصه شواهد" not in system_prompt
    assert "visual_anomalies" not in user_prompt
    assert "بازرسی بصری" not in user_prompt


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
    payload = _valid_payload(
        extraction=_extraction_dict(
            vendor_name="رستوران نمونه",
            invoice_number=None,
            issue_date_raw="1403/07/12",
            items=[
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
            declared_total="10,200,000",
            stamps=[],
        )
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
    payload = _valid_payload(
        extraction=_extraction_dict(
            document_type="medical_prescription",
            issue_date_raw="1405/09/26",
            items=[
                {
                    "description": "قرص A",
                    "quantity": "۲",
                    "unit_price": "100,000",
                    "line_total": "200,000",
                    "insurance_share": "140,000",
                    "patient_share": "60,000",
                }
            ],
            subtotal="۳۵۰٬۰۰۰ ریال",
            discount="",
            tax_and_fees="10,000",
            insurance_share="245,000",
            patient_copay="۶۰٬۰۰۰ ریال",
            non_covered_total="55,000",
            payable_total="115,000",
            declared_total="",
            stamps=[],
        )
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


def test_analyze_merges_nested_and_top_level_field_metadata() -> None:
    payload = json.loads(_valid_payload())
    payload["extraction"]["field_metadata"] = {
        "subtotal": {
            "value_raw": "۲۵۰٬۰۰۱",
            "value_normalized": "250001",
            "bbox_normalized": [0.1, 0.5, 0.2, 0.05],
            "read_status": "READABLE",
            "lineage_id": "model-supplied",
        }
    }
    client = _ScriptedClient([json.dumps(payload, ensure_ascii=False)])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    extraction = report.extraction
    assert extraction is not None
    assert set(extraction.field_metadata) == {"subtotal", "payable_total", "issue_date_raw"}
    assert extraction.field_metadata["subtotal"].value_raw == "۲۵۰٬۰۰۱"
    assert extraction.field_metadata["subtotal"].lineage_id == VLM_A_LINEAGE_ID
    assert extraction.field_metadata["subtotal"].bbox_normalized == (0.1, 0.5, 0.2, 0.05)


@pytest.mark.parametrize(
    "metadata_overrides",
    [
        {"read_status": "UNKNOWN"},
        {"bbox_normalized": [-0.1, 0.2, 0.3, 0.4]},
        {"bbox_normalized": [0.2, 0.2, 0, 0.4]},
        {"bbox_normalized": [0.2, 0.2, 0.9, 0.4]},
        {"bbox_normalized": [0.2, 0.8, 0.3, 0.4]},
    ],
)
def test_analyze_rejects_invalid_field_metadata_and_repairs(
    metadata_overrides: dict[str, object],
) -> None:
    bad_metadata = _field_metadata(
        payable_total={
            "value_raw": "x",
            "value_normalized": "x",
            "bbox_normalized": [0.2, 0.7, 0.5, 0.08],
            "read_status": "READABLE",
            "lineage_id": "vlm-a-extraction",
            **metadata_overrides,
        }
    )
    invalid = _valid_payload(field_metadata=bad_metadata)
    client = _ScriptedClient([invalid, _valid_payload()])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    assert report.extraction is not None


def test_analyze_field_metadata_accepts_missing_bbox_and_missing_value() -> None:
    payload = _valid_payload(
        field_metadata={
            "declared_total": {
                "value_raw": None,
                "value_normalized": None,
                "bbox_normalized": None,
                "read_status": "MISSING",
                "lineage_id": "vlm-a-extraction",
            }
        }
    )
    client = _ScriptedClient([payload])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    extraction = report.extraction
    assert extraction is not None
    field = extraction.field_metadata["declared_total"]
    assert field.read_status is ReadStatus.MISSING
    assert field.bbox_normalized is None


def test_analyze_preserves_raw_identity_fields() -> None:
    payload = _valid_payload(
        extraction=_extraction_dict(
            holder_name="سارا محمدی",
            national_id_raw="۰۴۹۹۳۷۰۸۹۹",
            invoice_number="۱۲۳۴۵",
        )
    )
    client = _ScriptedClient([payload])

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
    client = _ScriptedClient([broken, _valid_payload()])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2


def test_analyze_empty_image_bytes_raises() -> None:
    client = _ScriptedClient([_valid_payload()])

    with pytest.raises(ValueError):
        analyze(b"", client=client)

    assert client.calls == []


def _suspicious_zero_payload() -> str:
    extraction = _extraction_dict()
    extraction["items"][0]["unit_price"] = "0"
    extraction["items"][0]["line_total"] = "0"
    extraction["declared_total"] = "0"
    return _valid_payload(extraction=extraction)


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
    return _valid_payload(
        extraction=_extraction_dict(
            vendor_name="فروشنده",
            items=items,
            declared_total="10000",
        )
    )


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
    assert all(
        field.lineage_id == QUALITY_REPAIR_LINEAGE_ID
        for field in report.extraction.field_metadata.values()
    )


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
    return _valid_payload(
        extraction=_extraction_dict(
            document_type="medical_prescription",
            issue_date_raw="1404/07/08",
            items=[],
            subtotal="85979300",
            tax_and_fees="336000",
            insurance_share=insurance,
            patient_copay=patient,
            non_covered_total="43559400",
            payable_total="55926847",
            declared_total="55926847",
            stamps=[],
        )
    )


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


def _payable_copy_payload(*, copied: bool) -> str:
    extraction = _extraction_dict(
        holder_name="سارا محمدی",
        items=[
            {
                "description": "دارو",
                "quantity": "1",
                "unit_price": "315000",
                "line_total": "315000",
                "insurance_share": "220500",
                "patient_share": "94500",
            }
        ],
        subtotal="315000",
        tax_and_fees="15000",
        insurance_share="220500",
        patient_copay="109500" if copied else None,
        payable_total="109500",
        declared_total="109500",
    )
    return _valid_payload(extraction=extraction)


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
    extraction = _extraction_dict()
    extraction["items"][0]["quantity"] = "10"
    extraction["items"][0]["unit_price"] = "1000"
    extraction["items"][0]["line_total"] = "1000"
    extraction["items"][0]["insurance_share"] = "1000"
    extraction["items"][0]["patient_share"] = "0"
    extraction["declared_total"] = "1000"
    client = _ScriptedClient(
        [_valid_payload(extraction=extraction), _valid_payload()]
    )

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert len(client.calls) == 2
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "insurance_share" in repair_prompt
    assert report.findings == []


def test_analyze_rejects_removed_visual_pass_arguments() -> None:
    client = _ScriptedClient([_valid_payload()])
    with pytest.raises(TypeError):
        analyze(b"img", client=client, typography_check=True)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        analyze(b"img", client=client, script_check=True)  # type: ignore[call-arg]
    assert client.calls == []


@pytest.mark.parametrize(
    "status_value",
    ["READABLE", "UNREADABLE", "MISSING", "AMBIGUOUS"],
)
def test_analyze_field_metadata_accepts_all_read_status_values(
    status_value: str,
) -> None:
    bbox = None if status_value == "MISSING" else [0.1, 0.2, 0.3, 0.2]
    payload = _valid_payload(
        field_metadata={
            "issue_date_raw": {
                "value_raw": "1405/09/26",
                "value_normalized": "1405/09/26",
                "bbox_normalized": bbox,
                "read_status": status_value,
                "lineage_id": "model-supplied",
            }
        }
    )
    client = _ScriptedClient([payload])

    report = analyze(b"img", client=client)

    assert report.status is LayerStatus.OK
    assert report.extraction is not None
    field = report.extraction.field_metadata["issue_date_raw"]
    assert field.read_status is ReadStatus(status_value)
    assert field.lineage_id == VLM_A_LINEAGE_ID


def _audit_check(
    name: str,
    status: CheckStatus,
    source_fields: list[str],
) -> AuditCheck:
    return AuditCheck(
        check_name=name,
        source_fields=source_fields,
        status=status,
    )


def _reread_extraction() -> InvoiceExtraction:
    return InvoiceExtraction.model_validate(
        {
            "field_metadata": {
                "payable_total": {
                    "value_raw": "100",
                    "value_normalized": "100",
                    "bbox_normalized": [0.1, 0.1, 0.2, 0.1],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                },
                "subtotal": {
                    "value_raw": "200",
                    "value_normalized": "200",
                    "bbox_normalized": [0.2, 0.2, 0.2, 0.1],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                },
                "issue_date_raw": {
                    "value_raw": "1405/09/26",
                    "value_normalized": "1405/09/26",
                    "bbox_normalized": [0.3, 0.3, 0.2, 0.1],
                    "read_status": "AMBIGUOUS",
                    "lineage_id": "vlm-a-extraction",
                },
                "holder_name": {
                    "value_raw": "سارا محمدی",
                    "value_normalized": "سارا محمدی",
                    "bbox_normalized": [0.4, 0.4, 0.2, 0.1],
                    "read_status": "UNREADABLE",
                    "lineage_id": "vlm-a-extraction",
                },
                "discount": {
                    "value_raw": None,
                    "value_normalized": None,
                    "bbox_normalized": None,
                    "read_status": "AMBIGUOUS",
                    "lineage_id": "vlm-a-extraction",
                },
                "declared_total": {
                    "value_raw": "100",
                    "value_normalized": "100",
                    "bbox_normalized": [0.5, 0.5, 0.2, 0.1],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                },
                "tax_and_fees": {
                    "value_raw": None,
                    "value_normalized": None,
                    "bbox_normalized": [0.6, 0.6, 0.2, 0.1],
                    "read_status": "MISSING",
                    "lineage_id": "vlm-a-extraction",
                },
            }
        }
    )


def test_crop_reread_targets_select_ambig_unreadable_and_contradiction_fields() -> None:
    audit_checks = [
        _audit_check(
            "subtotal_payable",
            CheckStatus.FOUND,
            [
                "extraction.subtotal",
                "extraction.payable_total",
                "extraction.tax_and_fees",
                "extraction.items",
                "request.declared_total",
            ],
        ),
        _audit_check(
            "claim_document",
            CheckStatus.PASSED,
            ["extraction.declared_total", "request.declared_total"],
        ),
    ]

    targets = crop_reread_targets(_reread_extraction(), audit_checks)

    assert targets == [
        ("holder_name", REREAD_REASON_UNREADABLE),
        ("issue_date_raw", REREAD_REASON_AMBIGUOUS),
        ("subtotal", REREAD_REASON_CONTRADICTION),
        ("payable_total", REREAD_REASON_CONTRADICTION),
    ]
    assert crop_reread_targets(None, audit_checks) == []


def test_reread_field_crop_returns_server_lineage_and_repairs_once() -> None:
    crop_png = b"\x89PNG\r\n\x1a\nfake-crop"
    valid = json.dumps(
        {
            "value_raw": "109,500",
            "value_normalized": "109500",
            "read_status": "READABLE",
        },
        ensure_ascii=False,
    )
    with_lineage = json.dumps(
        {
            "value_raw": "109,500",
            "value_normalized": "109500",
            "read_status": "READABLE",
            "lineage_id": "model-supplied",
        },
        ensure_ascii=False,
    )
    client = _ScriptedClient([with_lineage, valid])

    result = reread_field_crop(
        crop_png, client=client, field_name="payable_total"
    )

    assert result is not None
    assert result.value_raw == "109,500"
    assert result.value_normalized == "109500"
    assert result.read_status is ReadStatus.READABLE
    assert result.bbox_normalized is None
    assert result.lineage_id == CROP_REREAD_LINEAGE_ID
    assert len(client.calls) == 2
    first = client.calls[0]
    assert first["image_bytes"] == crop_png
    assert first["mime_type"] == "image/png"
    assert first["system_prompt"] == CROP_REREAD_SYSTEM_PROMPT
    user_prompt = first["user_prompt"]
    assert isinstance(user_prompt, str)
    assert "payable_total" in user_prompt
    repair_prompt = client.calls[1]["user_prompt"]
    assert isinstance(repair_prompt, str)
    assert "خطا" in repair_prompt


def test_reread_field_crop_fails_softly_on_invalid_and_vlm_error() -> None:
    invalid_client = _ScriptedClient(["bad one", "bad two"])
    assert (
        reread_field_crop(b"crop", client=invalid_client, field_name="subtotal")
        is None
    )
    assert len(invalid_client.calls) == 2

    error_client = _ScriptedClient([VLMError("offline")])
    assert (
        reread_field_crop(b"crop", client=error_client, field_name="subtotal")
        is None
    )
    assert len(error_client.calls) == 1
    with pytest.raises(ValueError):
        reread_field_crop(b"", client=error_client, field_name="subtotal")
    with pytest.raises(ValueError):
        reread_field_crop(b"crop", client=error_client, field_name=" ")


def test_reread_field_crop_missing_mock_sidecar_returns_none(tmp_path: Path) -> None:
    client = MockVLMClient(sidecar_dir=tmp_path, role="a")
    assert reread_field_crop(b"crop-bytes", client=client, field_name="subtotal") is None


def test_field_values_agree_normalizes_money_and_handles_none() -> None:
    original = ExtractedField(
        value_raw="۱۰۹٬۵۰۰",
        value_normalized="109500",
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    reread = ExtractedField(
        value_raw="109,500",
        value_normalized="109500.00",
        read_status=ReadStatus.READABLE,
        lineage_id=CROP_REREAD_LINEAGE_ID,
    )
    assert field_values_agree("payable_total", original, reread) is True
    assert (
        field_values_agree(
            "payable_total",
            original,
            reread.model_copy(update={"value_normalized": "109501"}),
        )
        is False
    )
    date_original = ExtractedField(
        value_raw="1405/09/26",
        value_normalized="1405/09/26",
        read_status=ReadStatus.READABLE,
        lineage_id="vlm-a-extraction",
    )
    assert field_values_agree("issue_date_raw", date_original, date_original) is True
    assert (
        field_values_agree(
            "issue_date_raw",
            date_original,
            date_original.model_copy(
                update={
                    "value_raw": "1405/09/27",
                    "value_normalized": "1405/09/27",
                }
            ),
        )
        is False
    )
    none_field = ExtractedField(
        read_status=ReadStatus.MISSING, lineage_id="vlm-a-extraction"
    )
    assert field_values_agree("discount", none_field, none_field) is True
