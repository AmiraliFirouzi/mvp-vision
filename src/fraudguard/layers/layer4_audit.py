"""Layer 4: deterministic invoice math and Jalali date audit (numbers only, no VLM)."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from fraudguard.persian import detect_digit_scripts, normalize_digits, parse_date
from fraudguard.schemas import (
    AuditCheck,
    CheckStatus,
    DocumentType,
    Finding,
    InvoiceExtraction,
    Layer4Report,
    LayerStatus,
    Severity,
)

DEFAULT_MAX_AGE_DAYS = 730
TOLERANCE_RATE = Decimal("0.005")
TOLERANCE_MIN = Decimal("1")
DOC_TOLERANCE_MIN = Decimal("100")
TAMPERING_LABEL_FA = "نشانه احتمال دست‌کاری مبلغ در سند"
_NON_FINANCIAL_TYPES = frozenset(
    {DocumentType.POLICE_REPORT, DocumentType.MEDICAL_CERTIFICATE}
)
_AGGREGATE_MONEY_FIELDS = (
    "subtotal",
    "discount",
    "tax_and_fees",
    "insurance_share",
    "patient_copay",
    "non_covered_total",
    "payable_total",
)
_RAW_IDENTITY_TEXT_FIELDS = ("national_id_raw", "invoice_number", "issue_date_raw")
_SCRIPT_LABELS_FA: dict[str, str] = {
    "persian": "فارسی",
    "arabic": "عربی",
    "latin": "لاتین",
}
_NATIONAL_ID_SEPARATORS_RE = re.compile(r"[\s\-\u200c]")


def _tampering_evidence() -> dict[str, str]:
    return {"fraud_label": TAMPERING_LABEL_FA}


def _tolerance_for(reference: Decimal) -> Decimal:
    return max(TOLERANCE_MIN, abs(reference) * TOLERANCE_RATE)


def _doc_tolerance_for(reference: Decimal) -> Decimal:
    return max(DOC_TOLERANCE_MIN, abs(reference) * TOLERANCE_RATE)


def _within_tolerance(diff: Decimal, reference: Decimal) -> bool:
    return abs(diff) <= _tolerance_for(reference)


def _within_doc_tolerance(diff: Decimal, reference: Decimal) -> bool:
    return abs(diff) <= _doc_tolerance_for(reference)


def _payment_role_swap_resolves(extraction: InvoiceExtraction, payable: Decimal) -> bool:
    """True when swapping top-level insurance_share/patient_copay explains payable.

    The extraction itself is never rewritten; callers report an explicit
    ambiguity finding instead of a high-severity tampering mismatch.
    """
    insurance = extraction.insurance_share
    patient = extraction.patient_copay
    if insurance is None or patient is None or insurance == patient:
        return False
    subtotal = extraction.subtotal
    discount = extraction.discount or Decimal("0")
    tax = extraction.tax_and_fees or Decimal("0")
    non_covered = extraction.non_covered_total or Decimal("0")
    has_split_components = (
        extraction.patient_copay is not None or extraction.non_covered_total is not None
    )

    def payable_matches(insurer: Decimal, copay: Decimal) -> bool:
        if subtotal is not None:
            candidates = [
                subtotal - discount + tax - insurer,
                subtotal - discount + tax,
                subtotal + tax,
            ]
            if has_split_components:
                candidates.append(copay + non_covered + tax)
        else:
            candidates = [copay + non_covered + tax]
        return any(
            _within_doc_tolerance(payable - candidate, candidate)
            for candidate in candidates
        )

    return not payable_matches(insurance, patient) and payable_matches(patient, insurance)


def _payment_role_swap_finding(
    extraction: InvoiceExtraction, payable: Decimal
) -> Finding:
    evidence: dict[str, Any] = {
        "insurance_share": str(extraction.insurance_share),
        "patient_copay": str(extraction.patient_copay),
        "payable_total": str(payable),
        "swapped_insurance_share": str(extraction.patient_copay),
        "swapped_patient_copay": str(extraction.insurance_share),
    }
    if extraction.subtotal is not None:
        evidence["subtotal"] = str(extraction.subtotal)
    return _finding(
        "L4_PAYMENT_ROLE_SWAP_SUSPECTED",
        Severity.MEDIUM,
        "احتمال جابه‌جایی سهم بیمه‌گر و سهم بیمار",
        "با مقدارهای استخراج‌شده، مبلغ قابل پرداخت با معادله‌های پرداخت نمی‌خواند؛ اما "
        "با جابه‌جایی سهم بیمه‌گر (insurance_share) و سهم بیمار (patient_copay) دقیقاً "
        "می‌خواند. مقدار استخراج‌شده تغییر نکرد؛ برچسب‌های چاپ‌شده روی سند باید بازبینی شود.",
        evidence,
    )


def _finding(
    code: str,
    severity: Severity,
    title_fa: str,
    detail_fa: str,
    evidence: dict[str, Any],
) -> Finding:
    return Finding(
        code=code,
        severity=severity,
        title_fa=title_fa,
        detail_fa=detail_fa,
        evidence=evidence,
        layer=4,
    )


def _non_positive_finding(field_name: str, value: Decimal, **extra: str | int) -> Finding:
    return _finding(
        "L4_NON_POSITIVE_VALUE",
        Severity.HIGH if value < 0 else Severity.MEDIUM,
        "مقدار غیرمثبت در سند",
        f"مقدار «{field_name}» برابر {value} است و باید مثبت باشد.",
        {"field": field_name, "value": str(value), **extra},
    )


def is_valid_iranian_national_id(code: str) -> bool:
    """Validate an Iranian 10-digit national ID using its official check digit."""
    if not re.fullmatch(r"\d{10}", code) or len(set(code)) == 1:
        return False
    digits = [int(char) for char in code]
    remainder = sum(digits[index] * (10 - index) for index in range(9)) % 11
    expected = remainder if remainder < 2 else 11 - remainder
    return digits[9] == expected


def _identity_findings(extraction: InvoiceExtraction) -> list[Finding]:
    findings: list[Finding] = []
    field_scripts: dict[str, list[str]] = {}
    raw_fields: dict[str, str] = {}
    for field_name in _RAW_IDENTITY_TEXT_FIELDS:
        raw = getattr(extraction, field_name)
        if not isinstance(raw, str) or not raw.strip():
            continue
        scripts = detect_digit_scripts(raw)
        if not scripts:
            continue
        field_scripts[field_name] = sorted(scripts)
        raw_fields[field_name] = raw.strip()
    all_scripts = sorted(
        {script for scripts in field_scripts.values() for script in scripts}
    )
    if len(all_scripts) > 1:
        description = "، ".join(
            f"{field_name}={_SCRIPT_LABELS_FA[script]}"
            for field_name, scripts in field_scripts.items()
            for script in scripts
        )
        findings.append(
            _finding(
                "L4_NUMERAL_SCRIPT_MISMATCH",
                Severity.HIGH,
                "ناهمگونی خط ارقام در فیلدهای سند",
                "ارقام فیلدهای خام سند یکدست نیستند "
                f"({description})؛ استفاده هم‌زمان از خطوط مختلف ارقام می‌تواند نشانه "
                "دست‌کاری یا جای‌گذاری ناسازگار باشد.",
                {
                    "field_scripts": field_scripts,
                    "fields": raw_fields,
                    "scripts": all_scripts,
                },
            )
        )
    national_id_raw = extraction.national_id_raw
    if isinstance(national_id_raw, str) and national_id_raw.strip():
        raw_id = national_id_raw.strip()
        normalized = _NATIONAL_ID_SEPARATORS_RE.sub("", normalize_digits(raw_id))
        if not is_valid_iranian_national_id(normalized):
            findings.append(
                _finding(
                    "L4_NATIONAL_ID_INVALID",
                    Severity.MEDIUM,
                    "کد ملی نامعتبر",
                    f"کد ملی استخراج‌شده «{raw_id}» قالب یا رقم کنترل معتبر ده‌رقمی ایران "
                    "را ندارد.",
                    {
                        "field": "national_id_raw",
                        "raw": raw_id,
                        "normalized": normalized,
                    },
                )
            )
    return findings


def audit(
    extraction: InvoiceExtraction | None,
    *,
    declared_total: Decimal | None = None,
    declared_date: str | None = None,
    today: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> Layer4Report:
    """Audit a VLM extraction against the claim using exact Decimal math and dates."""
    findings: list[Finding] = []
    audit_checks: list[AuditCheck] = []
    math_problem = False
    computed_total: Decimal | None = None
    items_subtotal_diff: Decimal | None = None
    subtotal_payable_diff: Decimal | None = None
    claim_document_diff: Decimal | None = None

    if declared_total is not None and declared_total <= 0:
        math_problem = True
        findings.append(_non_positive_finding("declared_total", declared_total))

    if extraction is not None:
        amounts: list[Decimal] = []
        incomplete_indices: list[int] = []
        descriptive_indices: list[int] = []
        for index, item in enumerate(extraction.items):
            for field_name, value in (
                ("quantity", item.quantity),
                ("unit_price", item.unit_price),
                ("line_total", item.line_total),
            ):
                if value is not None and value <= 0:
                    math_problem = True
                    findings.append(
                        _non_positive_finding(
                            field_name, value, item_index=index, description=item.description
                        )
                    )
            for field_name, value in (
                ("insurance_share", item.insurance_share),
                ("patient_share", item.patient_share),
            ):
                if value is not None and value < 0:
                    math_problem = True
                    findings.append(
                        _non_positive_finding(
                            field_name, value, item_index=index, description=item.description
                        )
                    )
            has_any_share = item.insurance_share is not None or item.patient_share is not None
            core_all_none = (
                item.quantity is None
                and item.unit_price is None
                and item.line_total is None
            )
            if core_all_none and not has_any_share:
                # Descriptive/non-financial row (e.g. "number of people served"):
                # it must not disable the sum check of the other rows (ADR-029).
                descriptive_indices.append(index)
                continue
            if (
                item.quantity is not None
                and item.unit_price is not None
                and item.line_total is not None
            ):
                expected = item.quantity * item.unit_price
                line_passed = expected == item.line_total
                if not line_passed:
                    math_problem = True
                    findings.append(
                        _finding(
                            "L4_LINE_TOTAL_MISMATCH",
                            Severity.HIGH,
                            "ناسازگاری جمع ردیف",
                            f"جمع ردیف {index + 1} با حاصل‌ضرب تعداد در قیمت واحد برابر نیست؛ "
                            f"{TAMPERING_LABEL_FA} است.",
                            {
                                "item_index": index,
                                "description": item.description,
                                "expected": str(expected),
                                "line_total": str(item.line_total),
                                **_tampering_evidence(),
                            },
                        )
                    )
                audit_checks.append(
                    AuditCheck(
                        check_name=f"item_line_total[{index}]",
                        actual_value=item.line_total,
                        expected_value=expected,
                        difference=item.line_total - expected,
                        tolerance=Decimal("0"),
                        source_fields=[
                            f"items[{index}].quantity",
                            f"items[{index}].unit_price",
                            f"items[{index}].line_total",
                        ],
                        status=(
                            CheckStatus.PASSED if line_passed else CheckStatus.FOUND
                        ),
                        formula="line_total = quantity * unit_price",
                    )
                )
            shares_total = (item.insurance_share or Decimal("0")) + (
                item.patient_share or Decimal("0")
            )
            if has_any_share and item.line_total is not None:
                if item.insurance_share is not None and item.patient_share is not None:
                    expected_shares = shares_total
                elif item.insurance_share is not None:
                    expected_shares = item.insurance_share
                else:
                    expected_shares = item.patient_share or Decimal("0")
                shares_passed = expected_shares == item.line_total
                if not shares_passed:
                    math_problem = True
                    findings.append(
                        _finding(
                            "L4_LINE_TOTAL_MISMATCH",
                            Severity.HIGH,
                            "ناسازگاری جمع ردیف",
                            f"جمع ردیف {index + 1} با سهم بیمه و سهم بیمار برابر نیست؛ "
                            f"{TAMPERING_LABEL_FA} است.",
                            {
                                "item_index": index,
                                "description": item.description,
                                "expected": str(expected_shares),
                                "line_total": str(item.line_total),
                                **_tampering_evidence(),
                            },
                        )
                    )
                share_source_fields = [f"items[{index}].line_total"]
                if item.insurance_share is not None:
                    share_source_fields.append(f"items[{index}].insurance_share")
                if item.patient_share is not None:
                    share_source_fields.append(f"items[{index}].patient_share")
                audit_checks.append(
                    AuditCheck(
                        check_name=f"item_shares_total[{index}]",
                        actual_value=item.line_total,
                        expected_value=expected_shares,
                        difference=item.line_total - expected_shares,
                        tolerance=Decimal("0"),
                        source_fields=share_source_fields,
                        status=(
                            CheckStatus.PASSED if shares_passed else CheckStatus.FOUND
                        ),
                        formula="line_total = insurance_share + patient_share",
                    )
                )
            if item.line_total is not None:
                amounts.append(item.line_total)
            elif item.quantity is not None and item.unit_price is not None:
                amounts.append(item.quantity * item.unit_price)
            elif has_any_share:
                amounts.append(shares_total)
            else:
                incomplete_indices.append(index)

        is_non_financial = extraction.document_type in _NON_FINANCIAL_TYPES
        has_money = any(
            getattr(extraction, field_name) is not None for field_name in _AGGREGATE_MONEY_FIELDS
        ) or extraction.declared_total is not None
        if not has_money:
            has_money = any(
                any(
                    value is not None
                    for value in (
                        item.quantity,
                        item.unit_price,
                        item.line_total,
                        item.insurance_share,
                        item.patient_share,
                    )
                )
                for item in extraction.items
            )
        non_financial_without_money = is_non_financial and not has_money

        if non_financial_without_money:
            findings.append(
                _finding(
                    "L4_NON_FINANCIAL_DOCUMENT",
                    Severity.INFO,
                    "سند غیرمالی",
                    f"نوع سند «{extraction.document_type.value}» غیرمالی است و اقلام مالی ندارد؛ "
                    "بررسی ریاضی انجام نشد و محتوای سند نیازمند بازبینی کارشناس است.",
                    {"document_type": extraction.document_type.value},
                )
            )
        elif (
            not extraction.items
            and extraction.declared_total is None
            and extraction.subtotal is None
            and extraction.payable_total is None
        ):
            math_problem = True
            findings.append(
                _finding(
                    "L4_EXTRACTION_INCOMPLETE",
                    Severity.MEDIUM,
                    "استخراج ناقص سند",
                    "هیچ ردیف یا جمع کل اعلام‌شده‌ای از سند استخراج نشده است؛ "
                    "بررسی ریاضی ممکن نیست.",
                    {"total_items": 0, "incomplete_indices": []},
                )
            )
        elif incomplete_indices:
            math_problem = True
            findings.append(
                _finding(
                    "L4_EXTRACTION_INCOMPLETE",
                    Severity.MEDIUM,
                    "استخراج ناقص اقلام",
                    "برخی ردیف‌های سند اطلاعات عددی ناقص دارند و قابل محاسبه نیستند؛ "
                    "بررسی ریاضی ممکن نیست.",
                    {
                        "total_items": len(extraction.items),
                        "incomplete_indices": incomplete_indices,
                        "descriptive_indices": descriptive_indices,
                    },
                )
            )
        elif extraction.items and not amounts:
            math_problem = True
            findings.append(
                _finding(
                    "L4_EXTRACTION_INCOMPLETE",
                    Severity.MEDIUM,
                    "استخراج ناقص اقلام",
                    "هیچ‌یک از ردیف‌های سند مبلغ قابل محاسبه‌ای ندارند؛ بررسی ریاضی ممکن نیست.",
                    {
                        "total_items": len(extraction.items),
                        "incomplete_indices": descriptive_indices,
                    },
                )
            )
        elif amounts:
            computed_total = sum(amounts, Decimal("0"))

        for field_name in _AGGREGATE_MONEY_FIELDS:
            value = getattr(extraction, field_name)
            if value is not None and value < 0:
                math_problem = True
                findings.append(
                    _non_positive_finding(f"extraction.{field_name}", value)
                )
        if extraction.declared_total is not None and extraction.declared_total <= 0:
            math_problem = True
            findings.append(
                _non_positive_finding("extraction.declared_total", extraction.declared_total)
            )

        subtotal = extraction.subtotal
        discount = extraction.discount or Decimal("0")
        tax = extraction.tax_and_fees or Decimal("0")
        insurance = extraction.insurance_share or Decimal("0")
        patient_copay = extraction.patient_copay or Decimal("0")
        non_covered = extraction.non_covered_total or Decimal("0")
        has_split_components = (
            extraction.patient_copay is not None
            or extraction.non_covered_total is not None
        )
        payable = extraction.payable_total
        adjustments_present = any(
            value is not None and value != 0
            for value in (
                extraction.discount,
                extraction.tax_and_fees,
                extraction.insurance_share,
                extraction.patient_copay,
                extraction.non_covered_total,
            )
        )
        document_total = payable if payable is not None else extraction.declared_total
        document_source = (
            "extraction.payable_total" if payable is not None else "extraction.declared_total"
        )

        if not non_financial_without_money:
            if subtotal is not None:
                if computed_total is not None:
                    diff_items = computed_total - subtotal
                    items_passed = not (
                        diff_items != 0 and not _within_doc_tolerance(diff_items, subtotal)
                    )
                    if not items_passed:
                        items_subtotal_diff = diff_items
                        math_problem = True
                        findings.append(
                            _finding(
                                "L4_TOTAL_MISMATCH",
                                Severity.HIGH,
                                "ناسازگاری جمع اقلام با جمع قبل از کسورات",
                                "جمع ردیف‌ها با جمع اقلام اعلام‌شده در سند برابر نیست؛ "
                                f"{TAMPERING_LABEL_FA} است.",
                                {
                                    "computed": str(computed_total),
                                    "declared": str(subtotal),
                                    "diff": str(diff_items),
                                    "source": "extraction.subtotal",
                                    **(
                                        {"non_financial_indices": descriptive_indices}
                                        if descriptive_indices
                                        else {}
                                    ),
                                    **_tampering_evidence(),
                                },
                            )
                        )
                    audit_checks.append(
                        AuditCheck(
                            check_name="items_subtotal",
                            actual_value=computed_total,
                            expected_value=subtotal,
                            difference=diff_items,
                            tolerance=_doc_tolerance_for(subtotal),
                            source_fields=["extraction.items", "extraction.subtotal"],
                            status=(
                                CheckStatus.PASSED if items_passed else CheckStatus.FOUND
                            ),
                            formula="sum(items.line_total) = subtotal",
                        )
                    )
                component_count = sum(
                    value is not None
                    for value in (
                        extraction.insurance_share,
                        extraction.patient_copay,
                        extraction.non_covered_total,
                    )
                )
                if has_split_components and component_count >= 2:
                    split_expected = insurance + patient_copay + non_covered
                    matched_split_expected: Decimal | None = None
                    if _within_doc_tolerance(subtotal - split_expected, split_expected):
                        matched_split_expected = subtotal
                    elif _within_doc_tolerance(
                        (subtotal - discount) - split_expected, split_expected
                    ):
                        matched_split_expected = subtotal - discount
                    split_ok = matched_split_expected is not None
                    split_check_expected = (
                        matched_split_expected if matched_split_expected is not None else subtotal
                    )
                    split_diff = split_expected - split_check_expected
                    if not split_ok:
                        math_problem = True
                        if items_subtotal_diff is None:
                            items_subtotal_diff = split_expected - subtotal
                        findings.append(
                            _finding(
                                "L4_TOTAL_MISMATCH",
                                Severity.HIGH,
                                "ناسازگاری تجزیه جمع اقلام",
                                "جمع اقلام با مجموع سهم بیمه، سهم بیمار و مبلغ غیر بیمه‌ای "
                                f"برابر نیست؛ {TAMPERING_LABEL_FA} است.",
                                {
                                    "computed": str(split_expected),
                                    "declared": str(subtotal),
                                    "diff": str(split_expected - subtotal),
                                    "source": "extraction.subtotal_split",
                                    "insurance_share": str(insurance),
                                    "patient_copay": str(patient_copay),
                                    "non_covered_total": str(non_covered),
                                    **_tampering_evidence(),
                                },
                            )
                        )
                    audit_checks.append(
                        AuditCheck(
                            check_name="subtotal_split",
                            actual_value=split_expected,
                            expected_value=split_check_expected,
                            difference=split_diff,
                            tolerance=_doc_tolerance_for(split_expected),
                            source_fields=[
                                "extraction.subtotal",
                                "extraction.discount",
                                "extraction.insurance_share",
                                "extraction.patient_copay",
                                "extraction.non_covered_total",
                            ],
                            status=(
                                CheckStatus.PASSED if split_ok else CheckStatus.FOUND
                            ),
                            formula=(
                                "subtotal - discount = insurance_share + patient_copay "
                                "+ non_covered_total"
                            ),
                        )
                    )
                if payable is not None:
                    payable_candidates = [
                        subtotal - discount + tax - insurance,
                        subtotal - discount + tax,
                        subtotal + tax,
                    ]
                    if has_split_components:
                        payable_candidates.append(patient_copay + non_covered + tax)
                    expected_payable = payable_candidates[0]
                    matched_candidate = next(
                        (
                            candidate
                            for candidate in payable_candidates
                            if _within_doc_tolerance(payable - candidate, candidate)
                        ),
                        None,
                    )
                    formula_ok = matched_candidate is not None
                    check_expected_payable = (
                        matched_candidate if matched_candidate is not None else expected_payable
                    )
                    diff_payable = payable - expected_payable
                    if not formula_ok and _payment_role_swap_resolves(extraction, payable):
                        findings.append(_payment_role_swap_finding(extraction, payable))
                    elif not formula_ok:
                        math_problem = True
                        subtotal_payable_diff = diff_payable
                        findings.append(
                            _finding(
                                "L4_TOTAL_MISMATCH",
                                Severity.HIGH,
                                "ناسازگاری مبلغ قابل پرداخت",
                                "مبلغ قابل پرداخت با جمع اقلام، تخفیف، مالیات و اجزای سهم "
                                f"بیمه/بیمار/غیر بیمه‌ای برابر نیست؛ {TAMPERING_LABEL_FA} است.",
                                {
                                    "computed": str(expected_payable),
                                    "declared": str(payable),
                                    "diff": str(diff_payable),
                                    "source": "extraction.payable_total",
                                    "subtotal": str(subtotal),
                                    "discount": str(discount),
                                    "tax_and_fees": str(tax),
                                    "insurance_share": str(insurance),
                                    "patient_copay": str(patient_copay),
                                    "non_covered_total": str(non_covered),
                                    "candidates": [str(item) for item in payable_candidates],
                                    **_tampering_evidence(),
                                },
                            )
                        )
                    audit_checks.append(
                        AuditCheck(
                            check_name="subtotal_payable",
                            actual_value=payable,
                            expected_value=check_expected_payable,
                            difference=payable - check_expected_payable,
                            tolerance=_doc_tolerance_for(check_expected_payable),
                            source_fields=[
                                "extraction.payable_total",
                                "extraction.subtotal",
                                "extraction.discount",
                                "extraction.tax_and_fees",
                                "extraction.insurance_share",
                                "extraction.patient_copay",
                                "extraction.non_covered_total",
                            ],
                            status=(
                                CheckStatus.PASSED if formula_ok else CheckStatus.FOUND
                            ),
                            formula=(
                                "payable_total = subtotal - discount + tax_and_fees "
                                "- insurance_share (or equivalent candidates)"
                            ),
                        )
                    )
            elif not adjustments_present:
                reference_total = (
                    document_total if document_total is not None else declared_total
                )
                reference_source = (
                    document_source if document_total is not None else "declared_total"
                )
                if computed_total is not None and reference_total is not None:
                    diff_total = computed_total - reference_total
                    total_passed = not (
                        diff_total != 0 and not _within_tolerance(diff_total, reference_total)
                    )
                    if not total_passed:
                        items_subtotal_diff = diff_total
                        math_problem = True
                        findings.append(
                            _finding(
                                "L4_TOTAL_MISMATCH",
                                Severity.HIGH,
                                "ناسازگاری جمع کل فاکتور",
                                "جمع ردیف‌ها با جمع کل اعلام‌شده در سند برابر نیست؛ "
                                f"{TAMPERING_LABEL_FA} است.",
                                {
                                    "computed": str(computed_total),
                                    "declared": str(reference_total),
                                    "diff": str(diff_total),
                                    "source": reference_source,
                                    **(
                                        {"non_financial_indices": descriptive_indices}
                                        if descriptive_indices
                                        else {}
                                    ),
                                    **_tampering_evidence(),
                                },
                            )
                        )
                    audit_checks.append(
                        AuditCheck(
                            check_name="items_total",
                            actual_value=computed_total,
                            expected_value=reference_total,
                            difference=diff_total,
                            tolerance=_tolerance_for(reference_total),
                            source_fields=["extraction.items", reference_source],
                            status=(
                                CheckStatus.PASSED if total_passed else CheckStatus.FOUND
                            ),
                            formula="sum(items.line_total) = document_total",
                        )
                    )
            elif has_split_components and payable is not None:
                split_payable = patient_copay + non_covered + tax
                diff_split = payable - split_payable
                split_payable_passed = _within_doc_tolerance(diff_split, split_payable)
                if not split_payable_passed:
                    if _payment_role_swap_resolves(extraction, payable):
                        findings.append(_payment_role_swap_finding(extraction, payable))
                    else:
                        math_problem = True
                        subtotal_payable_diff = diff_split
                        findings.append(
                            _finding(
                                "L4_TOTAL_MISMATCH",
                                Severity.HIGH,
                                "ناسازگاری مبلغ قابل پرداخت",
                                "مبلغ قابل پرداخت با مجموع سهم بیمار، مبلغ غیر بیمه‌ای و "
                                f"مالیات/تعرفه برابر نیست؛ {TAMPERING_LABEL_FA} است.",
                                {
                                    "computed": str(split_payable),
                                    "declared": str(payable),
                                    "diff": str(diff_split),
                                    "source": "extraction.payable_total",
                                    "tax_and_fees": str(tax),
                                    "patient_copay": str(patient_copay),
                                    "non_covered_total": str(non_covered),
                                    **_tampering_evidence(),
                                },
                            )
                        )
                audit_checks.append(
                    AuditCheck(
                        check_name="split_payable",
                        actual_value=payable,
                        expected_value=split_payable,
                        difference=diff_split,
                        tolerance=_doc_tolerance_for(split_payable),
                        source_fields=[
                            "extraction.payable_total",
                            "extraction.patient_copay",
                            "extraction.non_covered_total",
                            "extraction.tax_and_fees",
                        ],
                        status=(
                            CheckStatus.PASSED
                            if split_payable_passed
                            else CheckStatus.FOUND
                        ),
                        formula=(
                            "payable_total = patient_copay + non_covered_total + tax_and_fees"
                        ),
                    )
                )
            if document_total is not None and declared_total is not None:
                claim_diff = document_total - declared_total
                claim_passed = not (
                    document_total != declared_total
                    and not _within_tolerance(claim_diff, declared_total)
                )
                if not claim_passed:
                    claim_document_diff = claim_diff
                    math_problem = True
                    findings.append(
                        _finding(
                            "L4_CLAIM_TOTAL_MISMATCH",
                            Severity.HIGH,
                            "تفاوت جمع کل سند با ادعای بیمه",
                            "جمع کل چاپ‌شده روی سند با مبلغ اعلام‌شده در درخواست بیمه برابر نیست؛ "
                            f"{TAMPERING_LABEL_FA} است.",
                            {
                                "extraction_total": str(document_total),
                                "extraction_source": document_source,
                                "claimed_total": str(declared_total),
                                "diff": str(claim_document_diff),
                                **_tampering_evidence(),
                            },
                        )
                    )
                audit_checks.append(
                    AuditCheck(
                        check_name="claim_document",
                        actual_value=document_total,
                        expected_value=declared_total,
                        difference=claim_diff,
                        tolerance=_tolerance_for(declared_total),
                        source_fields=[document_source, "request.declared_total"],
                        status=(
                            CheckStatus.PASSED if claim_passed else CheckStatus.FOUND
                        ),
                        formula="document_total = claimed_total",
                    )
                )
        findings.extend(_identity_findings(extraction))

    math_ok: bool | None = None if extraction is None else not math_problem

    raw_dates: list[tuple[str, str]] = []
    if extraction is not None and extraction.issue_date_raw and extraction.issue_date_raw.strip():
        raw_dates.append(("extraction.issue_date_raw", extraction.issue_date_raw.strip()))
    if declared_date and declared_date.strip():
        raw_dates.append(("declared_date", declared_date.strip()))

    date_valid: bool | None = None
    if raw_dates:
        date_problem = False
        parsed_dates: list[tuple[str, date, str]] = []
        reference_today = today if today is not None else date.today()
        for source, raw in raw_dates:
            parsed = parse_date(raw)
            if parsed is None:
                date_problem = True
                findings.append(
                    _finding(
                        "L4_DATE_INVALID",
                        Severity.HIGH,
                        "تاریخ نامعتبر",
                        f"تاریخ «{raw}» در فیلد {source} قابل خواندن به‌عنوان "
                        "تاریخ شمسی یا میلادی معتبر نیست.",
                        {"source": source, "raw": raw},
                    )
                )
                continue
            gregorian, calendar = parsed
            parsed_dates.append((source, gregorian, calendar))
            if gregorian > reference_today:
                date_problem = True
                findings.append(
                    _finding(
                        "L4_DATE_FUTURE",
                        Severity.HIGH,
                        "تاریخ آینده",
                        "تاریخ سند بعد از تاریخ امروز است.",
                        {
                            "source": source,
                            "raw": raw,
                            "calendar": calendar,
                            "today": reference_today.isoformat(),
                        },
                    )
                )
            else:
                age_days = (reference_today - gregorian).days
                if age_days > max_age_days:
                    date_problem = True
                    findings.append(
                        _finding(
                            "L4_DATE_TOO_OLD",
                            Severity.MEDIUM,
                            "تاریخ سند قدیمی",
                            f"قدمت سند ({age_days} روز) از سقف مجاز ({max_age_days} روز) "
                            "بیشتر است.",
                            {
                                "source": source,
                                "raw": raw,
                                "calendar": calendar,
                                "age_days": age_days,
                                "max_age_days": max_age_days,
                            },
                        )
                    )
        if len(parsed_dates) == 2 and parsed_dates[0][1] != parsed_dates[1][1]:
            date_problem = True
            findings.append(
                _finding(
                    "L4_DATE_MISMATCH",
                    Severity.MEDIUM,
                    "تفاوت تاریخ سند با ادعای بیمه",
                    "تاریخ چاپ‌شده روی سند با تاریخ اعلام‌شده در درخواست بیمه برابر نیست.",
                    {
                        "extraction_date": parsed_dates[0][1].isoformat(),
                        "extraction_calendar": parsed_dates[0][2],
                        "claimed_date": parsed_dates[1][1].isoformat(),
                        "claimed_calendar": parsed_dates[1][2],
                    },
                )
            )
        date_valid = not date_problem

    if extraction is None and declared_total is None and declared_date is None:
        status = LayerStatus.SKIPPED
    elif findings:
        status = LayerStatus.WARNING
    else:
        status = LayerStatus.OK

    return Layer4Report(
        status=status,
        math_ok=math_ok,
        items_subtotal_diff=items_subtotal_diff,
        subtotal_payable_diff=subtotal_payable_diff,
        claim_document_diff=claim_document_diff,
        date_valid=date_valid,
        findings=findings,
        audit_checks=audit_checks,
    )
