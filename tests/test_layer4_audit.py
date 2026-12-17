from datetime import date
from decimal import Decimal

from fraudguard.layers import layer4_audit
from fraudguard.schemas import InvoiceExtraction, InvoiceItem, LayerStatus, Severity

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
    assert report.total_diff == Decimal("0")
    assert report.date_valid is True
    assert report.findings == []


def test_line_total_mismatch_is_flagged() -> None:
    report = layer4_audit.audit(
        _extraction(items=[_item(line_total="300000")], declared_total="300000"),
        today=TODAY,
    )
    assert report.math_ok is False
    assert report.total_diff == Decimal("0")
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
    assert report.total_diff == Decimal("-50000")
    finding = next(f for f in report.findings if f.code == "L4_TOTAL_MISMATCH")
    assert finding.evidence["diff"] == "-50000"
    assert layer4_audit.TAMPERING_LABEL_FA in finding.detail_fa


def test_total_within_tolerance_is_not_flagged() -> None:
    report = layer4_audit.audit(_extraction(declared_total="250500"), today=TODAY)
    assert report.math_ok is True
    assert report.total_diff == Decimal("-500")
    assert report.findings == []


def test_claim_total_mismatch_is_flagged() -> None:
    report = layer4_audit.audit(
        _extraction(), declared_total=Decimal("260000"), today=TODAY
    )
    codes = [f.code for f in report.findings]
    assert "L4_CLAIM_TOTAL_MISMATCH" in codes
    assert "L4_TOTAL_MISMATCH" not in codes
    assert report.math_ok is False
    finding = next(f for f in report.findings if f.code == "L4_CLAIM_TOTAL_MISMATCH")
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
    assert report.total_diff == Decimal("0")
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
    assert report.total_diff is None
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
    assert report.total_diff == Decimal("-250000")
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
    assert report.total_diff == Decimal("0")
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
    assert report.total_diff is None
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
    assert report.total_diff is None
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
