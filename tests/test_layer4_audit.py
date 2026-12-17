from datetime import date
from decimal import Decimal

import pytest

from fraudguard.layers import layer4_audit
from fraudguard.schemas import (
    CheckStatus,
    DocumentType,
    InvoiceExtraction,
    InvoiceItem,
    LayerStatus,
    Severity,
)

TODAY = date(2026, 12, 22)  # equivalent to 1405/10/01


def _item(
    quantity: str | None = "2",
    unit_price: str | None = "125000",
    line_total: str | None = "250000",
) -> InvoiceItem:
    return InvoiceItem(
        description="قلم آزمایشی",
        quantity=Decimal(quantity) if quantity is not None else None,
        unit_price=Decimal(unit_price) if unit_price is not None else None,
        line_total=Decimal(line_total) if line_total is not None else None,
    )


def _extraction(
    items: list[InvoiceItem] | None = None,
    declared_total: str | None = "250000",
    issue_date_raw: str | None = "1405/09/26",
) -> InvoiceExtraction:
    return InvoiceExtraction(
        items=items if items is not None else [_item()],
        declared_total=Decimal(declared_total) if declared_total is not None else None,
        issue_date_raw=issue_date_raw,
    )


def test_consistent_invoice_passes() -> None:
    report = layer4_audit.audit(
        _extraction(),
        declared_total=Decimal("250000"),
        declared_date="۱۴۰۵/۰۹/۲۶",
        today=TODAY,
    )
    assert report.status is LayerStatus.OK
    assert report.math_ok is True
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.date_valid is True
    assert report.findings == []


def test_clean_invoice_audit_checks_record_formula_values_and_status() -> None:
    report = layer4_audit.audit(
        _extraction(),
        declared_total=Decimal("250000"),
        today=TODAY,
    )

    checks = {check.check_name: check for check in report.audit_checks}
    assert set(checks) == {"item_line_total[0]", "items_total", "claim_document"}
    line = checks["item_line_total[0]"]
    assert line.actual_value == Decimal("250000")
    assert line.expected_value == Decimal("250000")
    assert line.difference == Decimal("0")
    assert line.tolerance == Decimal("0")
    assert line.status is CheckStatus.PASSED
    assert line.source_fields == [
        "items[0].quantity",
        "items[0].unit_price",
        "items[0].line_total",
    ]
    assert line.formula == "line_total = quantity * unit_price"

    total = checks["items_total"]
    assert total.actual_value == Decimal("250000")
    assert total.expected_value == Decimal("250000")
    assert total.difference == Decimal("0")
    assert total.tolerance == Decimal("1250")
    assert total.status is CheckStatus.PASSED
    assert total.source_fields == ["extraction.items", "extraction.declared_total"]

    claim = checks["claim_document"]
    assert claim.actual_value == Decimal("250000")
    assert claim.expected_value == Decimal("250000")
    assert claim.difference == Decimal("0")
    assert claim.tolerance == Decimal("1250")
    assert claim.status is CheckStatus.PASSED
    assert claim.source_fields == [
        "extraction.declared_total",
        "request.declared_total",
    ]


def test_audit_checks_tolerate_small_differences_but_record_them() -> None:
    report = layer4_audit.audit(_extraction(declared_total="250500"), today=TODAY)

    checks = {check.check_name: check for check in report.audit_checks}
    total = checks["items_total"]
    assert total.status is CheckStatus.PASSED
    assert total.actual_value == Decimal("250000")
    assert total.expected_value == Decimal("250500")
    assert total.difference == Decimal("-500")
    assert total.tolerance == Decimal("1252.5")


def test_line_total_mismatch_is_flagged() -> None:
    report = layer4_audit.audit(
        _extraction(items=[_item(line_total="300000")], declared_total="300000"),
        today=TODAY,
    )
    assert report.math_ok is False
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    checks = {check.check_name: check for check in report.audit_checks}
    line = checks["item_line_total[0]"]
    assert line.status is CheckStatus.FOUND
    assert line.actual_value == Decimal("300000")
    assert line.expected_value == Decimal("250000")
    assert line.difference == Decimal("50000")
    finding = next(f for f in report.findings if f.code == "L4_LINE_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.layer == 4
    assert finding.evidence["expected"] == "250000"
    assert finding.evidence["line_total"] == "300000"
    assert report.status is LayerStatus.WARNING
    assert layer4_audit.TAMPERING_LABEL_FA in finding.detail_fa
    assert finding.evidence["fraud_label"] == layer4_audit.TAMPERING_LABEL_FA


def test_total_mismatch_sets_negative_diff() -> None:
    report = layer4_audit.audit(_extraction(declared_total="300000"), today=TODAY)
    assert report.math_ok is False
    assert report.items_subtotal_diff == Decimal("-50000")
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    checks = {check.check_name: check for check in report.audit_checks}
    total = checks["items_total"]
    assert total.status is CheckStatus.FOUND
    assert total.actual_value == Decimal("250000")
    assert total.expected_value == Decimal("300000")
    assert total.difference == Decimal("-50000")
    assert total.tolerance == Decimal("1500")
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.evidence["diff"] == "-50000"
    assert layer4_audit.TAMPERING_LABEL_FA in finding.detail_fa


def test_total_within_tolerance_is_not_flagged() -> None:
    report = layer4_audit.audit(_extraction(declared_total="250500"), today=TODAY)
    assert report.math_ok is True
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.findings == []


def test_claim_total_mismatch_is_flagged() -> None:
    report = layer4_audit.audit(
        _extraction(), declared_total=Decimal("260000"), today=TODAY
    )
    codes = [f.code for f in report.findings]
    assert "L4_CLAIM_TOTAL_MISMATCH" in codes
    assert "L4_TOTAL_MISMATCH" not in codes
    assert report.math_ok is False
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff == Decimal("-10000")
    checks = {check.check_name: check for check in report.audit_checks}
    claim = checks["claim_document"]
    assert claim.status is CheckStatus.FOUND
    assert claim.actual_value == Decimal("250000")
    assert claim.expected_value == Decimal("260000")
    assert claim.difference == Decimal("-10000")
    assert claim.tolerance == Decimal("1300")
    finding = next(f for f in report.findings if f.code == "L4_CLAIM_TOTAL_MISMATCH")
    assert finding.evidence["diff"] == "-10000"
    assert layer4_audit.TAMPERING_LABEL_FA in finding.detail_fa
    assert finding.evidence["fraud_label"] == layer4_audit.TAMPERING_LABEL_FA


def test_non_positive_values_are_flagged_with_severity() -> None:
    extraction = _extraction(
        items=[_item(quantity="0", unit_price="-100", line_total="0")],
        declared_total="0",
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    non_positive = [f for f in report.findings if f.code == "L4_NON_POSITIVE_VALUE"]
    assert len(non_positive) >= 4
    severities = {
        f.evidence["field"]: f.severity for f in non_positive if "item_index" in f.evidence
    }
    assert severities["quantity"] is Severity.MEDIUM
    assert severities["unit_price"] is Severity.HIGH
    assert report.math_ok is False


def test_line_total_is_computed_from_quantity_and_unit_price_when_missing() -> None:
    extraction = _extraction(items=[_item(line_total=None)], declared_total="250000")
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.math_ok is True
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.findings == []


def test_all_null_items_are_incomplete() -> None:
    extraction = _extraction(
        items=[_item(quantity=None, unit_price=None, line_total=None)],
        declared_total=None,
        issue_date_raw=None,
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.status is LayerStatus.WARNING
    assert report.math_ok is False
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.date_valid is None
    finding = next(f for f in report.findings if f.code == "L4_EXTRACTION_INCOMPLETE")
    assert finding.severity is Severity.MEDIUM
    assert finding.evidence["total_items"] == 1


def test_descriptive_row_does_not_disable_sum_check_of_valid_rows() -> None:
    valid_items = [_item() for _ in range(11)]  # 11 * 250000 = 2750000
    descriptive = _item(quantity=None, unit_price=None, line_total=None)
    extraction = InvoiceExtraction(
        items=[*valid_items, descriptive],
        declared_total=Decimal("3000000"),
        issue_date_raw="1405/09/26",
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.math_ok is False
    assert report.items_subtotal_diff == Decimal("-250000")
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    codes = [f.code for f in report.findings]
    assert "L4_TOTAL_MISMATCH" in codes
    assert "L4_EXTRACTION_INCOMPLETE" not in codes
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.evidence["computed"] == "2750000"
    assert finding.evidence["non_financial_indices"] == [11]


def test_descriptive_row_with_matching_total_passes() -> None:
    extraction = InvoiceExtraction(
        items=[_item(), _item(quantity=None, unit_price=None, line_total=None)],
        declared_total=Decimal("250000"),
        issue_date_raw="1405/09/26",
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.status is LayerStatus.OK
    assert report.math_ok is True
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.findings == []


def test_partially_filled_row_emits_incomplete_finding() -> None:
    extraction = InvoiceExtraction(
        items=[
            _item(),
            InvoiceItem(
                description="ردیف نیمه‌کاره",
                quantity=Decimal("2"),
                unit_price=None,
                line_total=None,
            ),
        ],
        declared_total=Decimal("250000"),
        issue_date_raw="1405/09/26",
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.math_ok is False
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    finding = next(f for f in report.findings if f.code == "L4_EXTRACTION_INCOMPLETE")
    assert finding.severity is Severity.MEDIUM
    assert finding.evidence["total_items"] == 2
    assert finding.evidence["incomplete_indices"] == [1]


def test_empty_items_without_declared_total_are_incomplete() -> None:
    extraction = InvoiceExtraction(items=[], declared_total=None, issue_date_raw=None)
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.status is LayerStatus.WARNING
    assert report.math_ok is False
    finding = next(f for f in report.findings if f.code == "L4_EXTRACTION_INCOMPLETE")
    assert finding.severity is Severity.MEDIUM
    assert finding.evidence["total_items"] == 0


def test_invalid_date_is_flagged() -> None:
    report = layer4_audit.audit(_extraction(issue_date_raw="1405/13/01"), today=TODAY)
    assert report.date_valid is False
    assert any(f.code == "L4_DATE_INVALID" and f.severity is Severity.HIGH for f in report.findings)


def test_future_date_is_flagged() -> None:
    report = layer4_audit.audit(_extraction(issue_date_raw="1405/10/05"), today=TODAY)
    assert report.date_valid is False
    assert any(f.code == "L4_DATE_FUTURE" for f in report.findings)


def test_too_old_date_is_flagged_with_medium_severity() -> None:
    report = layer4_audit.audit(
        _extraction(issue_date_raw="1405/08/01"), today=TODAY, max_age_days=30
    )
    assert report.date_valid is False
    finding = next(f for f in report.findings if f.code == "L4_DATE_TOO_OLD")
    assert finding.severity is Severity.MEDIUM
    assert finding.evidence["age_days"] == 60
    assert finding.evidence["max_age_days"] == 30


def test_date_mismatch_between_sources_is_flagged() -> None:
    report = layer4_audit.audit(
        _extraction(issue_date_raw="1405/09/26"),
        declared_date="1405/09/27",
        today=TODAY,
    )
    assert report.date_valid is False
    finding = next(f for f in report.findings if f.code == "L4_DATE_MISMATCH")
    assert finding.severity is Severity.MEDIUM
    assert finding.evidence["extraction_date"] == "2026-12-17"
    assert finding.evidence["extraction_calendar"] == "jalali"
    assert finding.evidence["claimed_date"] == "2026-12-18"
    assert finding.evidence["claimed_calendar"] == "jalali"


def test_gregorian_dates_pass() -> None:
    report = layer4_audit.audit(
        _extraction(issue_date_raw="2026-12-17"),
        declared_date="2026/12/17",
        today=TODAY,
    )
    assert report.status is LayerStatus.OK
    assert report.date_valid is True
    assert report.findings == []


def test_equivalent_jalali_and_gregorian_dates_are_not_a_mismatch() -> None:
    report = layer4_audit.audit(
        _extraction(issue_date_raw="1405/09/26"),
        declared_date="2026-12-17",
        today=TODAY,
    )
    assert report.date_valid is True
    assert report.findings == []


def test_gregorian_future_and_invalid_dates_are_flagged() -> None:
    future = layer4_audit.audit(_extraction(issue_date_raw="2026-12-30"), today=TODAY)
    assert future.date_valid is False
    finding = next(f for f in future.findings if f.code == "L4_DATE_FUTURE")
    assert finding.evidence["calendar"] == "gregorian"

    invalid = layer4_audit.audit(_extraction(issue_date_raw="2026-02-30"), today=TODAY)
    assert invalid.date_valid is False
    assert any(f.code == "L4_DATE_INVALID" for f in invalid.findings)


def test_gregorian_old_date_is_flagged() -> None:
    report = layer4_audit.audit(
        _extraction(issue_date_raw="2026-10-01"), today=TODAY, max_age_days=30
    )
    assert report.date_valid is False
    finding = next(f for f in report.findings if f.code == "L4_DATE_TOO_OLD")
    assert finding.evidence["calendar"] == "gregorian"
    assert finding.evidence["age_days"] == 82


def test_missing_everything_is_skipped() -> None:
    report = layer4_audit.audit(None, today=TODAY)
    assert report.status is LayerStatus.SKIPPED
    assert report.math_ok is None
    assert report.date_valid is None
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.findings == []


def test_declared_date_is_audited_without_extraction() -> None:
    report = layer4_audit.audit(None, declared_date="نامشخص", today=TODAY)
    assert report.status is LayerStatus.WARNING
    assert report.math_ok is None
    assert report.date_valid is False
    assert any(f.code == "L4_DATE_INVALID" for f in report.findings)


def test_negative_claim_total_is_flagged_without_extraction() -> None:
    report = layer4_audit.audit(None, declared_total=Decimal("-5"), today=TODAY)
    assert report.math_ok is None
    assert report.status is LayerStatus.WARNING
    finding = next(f for f in report.findings if f.code == "L4_NON_POSITIVE_VALUE")
    assert finding.severity is Severity.HIGH


def test_report_serializes_findings_with_string_evidence() -> None:
    report = layer4_audit.audit(_extraction(declared_total="300000"), today=TODAY)
    dumped = report.model_dump_json()
    assert '"L4_TOTAL_MISMATCH"' in dumped
    assert '"diff":"-50000"' in dumped


def _pharmacy_extraction(
    *, payable_total: str = "115000", declared_total: str | None = None
) -> InvoiceExtraction:
    return InvoiceExtraction(
        document_type=DocumentType.MEDICAL_PRESCRIPTION,
        vendor_name="داروخانه نمونه",
        issue_date_raw="1405/09/26",
        items=[
            InvoiceItem(
                description="قرص A",
                quantity=Decimal("2"),
                unit_price=Decimal("100000"),
                line_total=Decimal("200000"),
                insurance_share=Decimal("140000"),
                patient_share=Decimal("60000"),
            ),
            InvoiceItem(
                description="شربت B",
                quantity=Decimal("1"),
                unit_price=Decimal("150000"),
                line_total=Decimal("150000"),
                insurance_share=Decimal("105000"),
                patient_share=Decimal("45000"),
            ),
        ],
        subtotal=Decimal("350000"),
        tax_and_fees=Decimal("10000"),
        insurance_share=Decimal("245000"),
        payable_total=Decimal(payable_total),
        declared_total=Decimal(declared_total) if declared_total is not None else None,
    )


def test_pharmacy_prescription_with_shares_is_consistent() -> None:
    report = layer4_audit.audit(_pharmacy_extraction(), today=TODAY)
    assert report.status is LayerStatus.OK
    assert report.math_ok is True
    assert report.findings == []
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None


def test_pharmacy_prescription_tampered_payable_is_total_mismatch() -> None:
    report = layer4_audit.audit(_pharmacy_extraction(payable_total="165000"), today=TODAY)
    assert report.math_ok is False
    assert report.subtotal_payable_diff == Decimal("50000")
    assert report.items_subtotal_diff is None
    assert report.claim_document_diff is None
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert layer4_audit.TAMPERING_LABEL_FA in finding.detail_fa
    assert finding.evidence["fraud_label"] == layer4_audit.TAMPERING_LABEL_FA
    assert finding.evidence["computed"] == "115000"
    assert finding.evidence["declared"] == "165000"
    assert finding.evidence["diff"] == "50000"


def test_pharmacy_prescription_claim_compares_with_payable_total() -> None:
    extraction = _pharmacy_extraction()
    ok = layer4_audit.audit(
        extraction, declared_total=Decimal("115000"), today=TODAY
    )
    assert ok.math_ok is True
    assert ok.findings == []

    mismatch = layer4_audit.audit(
        extraction, declared_total=Decimal("1150000"), today=TODAY
    )
    assert mismatch.math_ok is False
    finding = next(f for f in mismatch.findings if f.code == "L4_CLAIM_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.evidence["extraction_total"] == "115000"
    assert finding.evidence["extraction_source"] == "extraction.payable_total"


def test_taxed_invoice_formula_passes() -> None:
    extraction = InvoiceExtraction(
        document_type=DocumentType.AUTO_REPAIR,
        items=[
            InvoiceItem(
                description="تعمیرات",
                quantity=Decimal("1"),
                unit_price=Decimal("123000000"),
                line_total=Decimal("123000000"),
            )
        ],
        subtotal=Decimal("123000000"),
        tax_and_fees=Decimal("12300000"),
        payable_total=Decimal("135300000"),
        issue_date_raw="1405/09/26",
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.status is LayerStatus.OK
    assert report.math_ok is True
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff is None
    assert report.claim_document_diff is None
    assert report.findings == []


def test_pharmacy_alternative_equation_without_insurance_deduction_passes() -> None:
    extraction = _pharmacy_extraction()
    # subtotal is already the patient share; payable = subtotal + tax (no deduction).
    extraction = extraction.model_copy(
        update={
            "items": [
                InvoiceItem(
                    description="دارو",
                    quantity=Decimal("1"),
                    unit_price=Decimal("100000"),
                    line_total=Decimal("100000"),
                )
            ],
            "subtotal": Decimal("100000"),
            "tax_and_fees": Decimal("10000"),
            "insurance_share": Decimal("50000"),
            "payable_total": Decimal("110000"),
        }
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.math_ok is True
    assert report.findings == []


def test_row_shares_must_match_line_total() -> None:
    extraction = _pharmacy_extraction().model_copy(
        update={
            "items": [
                InvoiceItem(
                    description="دارو",
                    quantity=Decimal("1"),
                    unit_price=Decimal("100000"),
                    line_total=Decimal("100000"),
                    insurance_share=Decimal("70000"),
                    patient_share=Decimal("40000"),
                )
            ],
            "subtotal": Decimal("100000"),
            "tax_and_fees": Decimal("0"),
            "insurance_share": Decimal("70000"),
            "payable_total": Decimal("30000"),
        }
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.math_ok is False
    finding = next(f for f in report.findings if f.code == "L4_LINE_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.evidence["expected"] == "110000"
    assert finding.evidence["line_total"] == "100000"


def test_numeral_script_mismatch_between_national_id_and_other_fields() -> None:
    extraction = _extraction().model_copy(
        update={
            "holder_name": "سارا محمدی",
            "national_id_raw": "۰۴۹۹۳۷۰۸۹۹",
            "invoice_number": "RX-1405-001",
        }
    )
    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.math_ok is True
    assert report.status is LayerStatus.WARNING
    finding = next(f for f in report.findings if f.code == "L4_NUMERAL_SCRIPT_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.layer == 4
    assert finding.evidence["scripts"] == ["latin", "persian"]
    assert finding.evidence["field_scripts"] == {
        "national_id_raw": ["persian"],
        "invoice_number": ["latin"],
        "issue_date_raw": ["latin"],
    }
    assert "national_id_raw=فارسی" in finding.detail_fa
    assert "L4_NATIONAL_ID_INVALID" not in {f.code for f in report.findings}


def test_consistent_persian_digit_script_has_no_script_mismatch() -> None:
    extraction = _extraction(issue_date_raw="۱۴۰۵/۰۹/۲۶").model_copy(
        update={"national_id_raw": "۰۴۹۹۳۷۰۸۹۹", "invoice_number": "۱۲۳۴۵"}
    )
    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.date_valid is True
    codes = {f.code for f in report.findings}
    assert "L4_NUMERAL_SCRIPT_MISMATCH" not in codes
    assert "L4_NATIONAL_ID_INVALID" not in codes
    assert report.findings == []


def test_mixed_digit_scripts_inside_single_field_are_flagged() -> None:
    extraction = _extraction(issue_date_raw=None).model_copy(
        update={"national_id_raw": "049937089۹"}
    )
    report = layer4_audit.audit(extraction, today=TODAY)

    finding = next(f for f in report.findings if f.code == "L4_NUMERAL_SCRIPT_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.evidence["field_scripts"]["national_id_raw"] == ["latin", "persian"]
    assert "L4_NATIONAL_ID_INVALID" not in {f.code for f in report.findings}


def test_valid_iranian_national_id_has_no_invalid_finding() -> None:
    extraction = _extraction().model_copy(update={"national_id_raw": "0499370899"})
    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.findings == []


@pytest.mark.parametrize(
    "raw_id",
    ["0499370890", "1111111111", "12345", "not-an-id"],
)
def test_invalid_iranian_national_id_is_medium_finding(raw_id: str) -> None:
    extraction = _extraction(issue_date_raw=None).model_copy(
        update={"national_id_raw": raw_id}
    )
    report = layer4_audit.audit(extraction, today=TODAY)

    finding = next(f for f in report.findings if f.code == "L4_NATIONAL_ID_INVALID")
    assert finding.severity is Severity.MEDIUM
    assert finding.layer == 4
    assert finding.evidence["field"] == "national_id_raw"
    assert finding.evidence["raw"] == raw_id


def _multi_component_extraction(
    *,
    document_type: DocumentType = DocumentType.GENERAL_INVOICE,
    subtotal: str | None = "1900",
    payable_total: str | None = "1290",
    tax_and_fees: str | None = "90",
    patient_copay: str | None = "200",
    non_covered_total: str | None = "1000",
) -> InvoiceExtraction:
    return InvoiceExtraction(
        document_type=document_type,
        holder_name="نمونه",
        items=[
            InvoiceItem(
                description="قلم اول",
                quantity=Decimal("2"),
                insurance_share=Decimal("400"),
                patient_share=Decimal("600"),
            ),
            InvoiceItem(
                description="قلم دوم",
                quantity=Decimal("1"),
                insurance_share=Decimal("500"),
                patient_share=Decimal("400"),
            ),
        ],
        subtotal=Decimal(subtotal) if subtotal is not None else None,
        insurance_share=Decimal("700"),
        patient_copay=Decimal(patient_copay) if patient_copay is not None else None,
        non_covered_total=(
            Decimal(non_covered_total) if non_covered_total is not None else None
        ),
        tax_and_fees=Decimal(tax_and_fees) if tax_and_fees is not None else None,
        payable_total=Decimal(payable_total) if payable_total is not None else None,
    )


@pytest.mark.parametrize(
    "document_type",
    [
        DocumentType.GENERAL_INVOICE,
        DocumentType.AUTO_REPAIR,
        DocumentType.HOSPITAL_BILL,
        DocumentType.MEDICAL_PRESCRIPTION,
        DocumentType.UNKNOWN,
    ],
)
def test_generic_multi_component_payment_passes_for_all_document_types(
    document_type: DocumentType,
) -> None:
    report = layer4_audit.audit(
        _multi_component_extraction(document_type=document_type), today=TODAY
    )

    assert report.status is LayerStatus.OK
    assert report.math_ok is True
    assert report.findings == []


def test_multi_component_tampered_payable_is_total_mismatch() -> None:
    report = layer4_audit.audit(
        _multi_component_extraction(payable_total="1590"), today=TODAY
    )

    assert report.math_ok is False
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert layer4_audit.TAMPERING_LABEL_FA in finding.detail_fa
    assert finding.evidence["computed"] == "1290"
    assert finding.evidence["declared"] == "1590"
    assert finding.evidence["diff"] == "300"
    assert finding.evidence["patient_copay"] == "200"
    assert finding.evidence["non_covered_total"] == "1000"


def test_multi_component_split_mismatch_is_total_mismatch() -> None:
    extraction = _multi_component_extraction(
        subtotal="2100", payable_total="1490"
    )
    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.math_ok is False
    findings = [f for f in report.findings if f.code == "L4_TOTAL_MISMATCH"]
    split_finding = next(
        f for f in findings if f.evidence.get("source") == "extraction.subtotal_split"
    )
    assert split_finding.severity is Severity.HIGH
    assert split_finding.evidence["computed"] == "1900"
    assert split_finding.evidence["declared"] == "2100"
    assert split_finding.evidence["diff"] == "-200"
    checks = {check.check_name: check for check in report.audit_checks}
    split_check = checks["subtotal_split"]
    assert split_check.status is CheckStatus.FOUND
    assert split_check.actual_value == Decimal("1900")
    assert split_check.expected_value == Decimal("2100")
    assert split_check.difference == Decimal("-200")
    assert "extraction.subtotal" in split_check.source_fields


def test_components_without_subtotal_check_payable_formula() -> None:
    ok = layer4_audit.audit(
        _multi_component_extraction(subtotal=None), today=TODAY
    )
    assert ok.math_ok is True
    assert ok.findings == []

    tampered = layer4_audit.audit(
        _multi_component_extraction(subtotal=None, payable_total="1490"), today=TODAY
    )
    assert tampered.math_ok is False
    finding = next(f for f in tampered.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.evidence["computed"] == "1290"
    assert finding.evidence["declared"] == "1490"
    assert finding.evidence["diff"] == "200"


def test_swapped_payment_roles_emit_ambiguity_not_tampering_mismatch() -> None:
    extraction = _multi_component_extraction().model_copy(
        update={
            "insurance_share": Decimal("200"),
            "patient_copay": Decimal("700"),
        }
    )

    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.math_ok is True
    assert not any(f.code == "L4_TOTAL_MISMATCH" for f in report.findings)
    finding = next(
        f for f in report.findings if f.code == "L4_PAYMENT_ROLE_SWAP_SUSPECTED"
    )
    assert finding.severity is Severity.MEDIUM
    assert finding.layer == 4
    assert finding.evidence["insurance_share"] == "200"
    assert finding.evidence["patient_copay"] == "700"
    assert finding.evidence["swapped_insurance_share"] == "700"
    assert finding.evidence["swapped_patient_copay"] == "200"
    assert "جابه‌جایی" in finding.detail_fa
    assert extraction.insurance_share == Decimal("200")
    assert extraction.patient_copay == Decimal("700")


def test_swapped_payment_roles_without_subtotal_use_split_payable_check() -> None:
    extraction = _multi_component_extraction(subtotal=None).model_copy(
        update={
            "insurance_share": Decimal("200"),
            "patient_copay": Decimal("700"),
        }
    )

    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.math_ok is True
    assert not any(f.code == "L4_TOTAL_MISMATCH" for f in report.findings)
    finding = next(
        f for f in report.findings if f.code == "L4_PAYMENT_ROLE_SWAP_SUSPECTED"
    )
    assert finding.evidence["swapped_insurance_share"] == "700"
    assert "subtotal" not in finding.evidence


def test_swapped_roles_still_mismatch_remains_tampering_mismatch() -> None:
    extraction = _multi_component_extraction(payable_total="1590").model_copy(
        update={
            "insurance_share": Decimal("200"),
            "patient_copay": Decimal("700"),
        }
    )

    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.math_ok is False
    assert not any(
        f.code == "L4_PAYMENT_ROLE_SWAP_SUSPECTED" for f in report.findings
    )
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH


def test_hospital_payable_diff_minus_850000_does_not_set_zero_items_diff() -> None:
    extraction = InvoiceExtraction(
        document_type=DocumentType.HOSPITAL_BILL,
        items=[
            InvoiceItem(
                description="خدمات بیمارستانی",
                quantity=Decimal("1"),
                unit_price=Decimal("1850000"),
                line_total=Decimal("1850000"),
            )
        ],
        subtotal=Decimal("1850000"),
        insurance_share=Decimal("1000000"),
        payable_total=Decimal("0"),
        issue_date_raw="1405/09/26",
    )

    report = layer4_audit.audit(extraction, today=TODAY)

    assert report.math_ok is False
    assert report.items_subtotal_diff is None
    assert report.subtotal_payable_diff == Decimal("-850000")
    assert report.claim_document_diff is None
    checks = {check.check_name: check for check in report.audit_checks}
    assert set(checks) == {"item_line_total[0]", "items_subtotal", "subtotal_payable"}
    assert checks["items_subtotal"].status is CheckStatus.PASSED
    assert checks["items_subtotal"].difference == Decimal("0")
    payable_check = checks["subtotal_payable"]
    assert payable_check.status is CheckStatus.FOUND
    assert payable_check.actual_value == Decimal("0")
    assert payable_check.expected_value == Decimal("850000")
    assert payable_check.difference == Decimal("-850000")
    assert payable_check.tolerance == Decimal("4250")
    assert "extraction.payable_total" in payable_check.source_fields
    assert payable_check.formula is not None
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.severity is Severity.HIGH
    assert finding.evidence["source"] == "extraction.payable_total"
    assert finding.evidence["computed"] == "850000"
    assert finding.evidence["declared"] == "0"
    assert finding.evidence["diff"] == "-850000"


def test_police_report_without_money_is_non_financial_info() -> None:
    extraction = InvoiceExtraction(
        document_type=DocumentType.POLICE_REPORT,
        vendor_name="راهور انتظامی",
        issue_date_raw="1405/09/26",
    )
    report = layer4_audit.audit(extraction, today=TODAY)
    assert report.status is LayerStatus.WARNING
    assert report.math_ok is True
    assert report.date_valid is True
    codes = [f.code for f in report.findings]
    assert codes == ["L4_NON_FINANCIAL_DOCUMENT"]
    finding = report.findings[0]
    assert finding.severity is Severity.INFO
    assert finding.evidence["document_type"] == "police_report"
    assert "L4_EXTRACTION_INCOMPLETE" not in codes
