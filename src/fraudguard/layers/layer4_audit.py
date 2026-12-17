"""Layer 4: deterministic invoice math and Jalali date audit (numbers only, no VLM)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fraudguard.persian import parse_date
from fraudguard.schemas import (
    Finding,
    InvoiceExtraction,
    Layer4Report,
    LayerStatus,
    Severity,
)

DEFAULT_MAX_AGE_DAYS = 730
TOLERANCE_RATE = Decimal("0.005")
TOLERANCE_MIN = Decimal("1")
TAMPERING_LABEL_FA = "نشانه احتمال دست‌کاری مبلغ در سند"


def _tampering_evidence() -> dict[str, str]:
    return {"fraud_label": TAMPERING_LABEL_FA}


def _within_tolerance(diff: Decimal, reference: Decimal) -> bool:
    return abs(diff) <= max(TOLERANCE_MIN, abs(reference) * TOLERANCE_RATE)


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
    math_problem = False
    computed_total: Decimal | None = None
    total_diff: Decimal | None = None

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
            if (
                item.quantity is None
                and item.unit_price is None
                and item.line_total is None
            ):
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
                if expected != item.line_total:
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
            if item.line_total is not None:
                amounts.append(item.line_total)
            elif item.quantity is not None and item.unit_price is not None:
                amounts.append(item.quantity * item.unit_price)
            else:
                incomplete_indices.append(index)

        if not extraction.items and extraction.declared_total is None:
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

        if extraction.declared_total is not None and extraction.declared_total <= 0:
            math_problem = True
            findings.append(
                _non_positive_finding("extraction.declared_total", extraction.declared_total)
            )

        reference_total = (
            extraction.declared_total
            if extraction.declared_total is not None
            else declared_total
        )
        reference_source = (
            "extraction.declared_total"
            if extraction.declared_total is not None
            else "declared_total"
        )
        if computed_total is not None and reference_total is not None:
            total_diff = computed_total - reference_total
            if total_diff != 0 and not _within_tolerance(total_diff, reference_total):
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
                            "diff": str(total_diff),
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
        if (
            extraction.declared_total is not None
            and declared_total is not None
            and extraction.declared_total != declared_total
            and not _within_tolerance(extraction.declared_total - declared_total, declared_total)
        ):
            math_problem = True
            findings.append(
                _finding(
                    "L4_CLAIM_TOTAL_MISMATCH",
                    Severity.HIGH,
                    "تفاوت جمع کل سند با ادعای بیمه",
                    "جمع کل چاپ‌شده روی سند با مبلغ اعلام‌شده در درخواست بیمه برابر نیست؛ "
                    f"{TAMPERING_LABEL_FA} است.",
                    {
                        "extraction_total": str(extraction.declared_total),
                        "claimed_total": str(declared_total),
                        **_tampering_evidence(),
                    },
                )
            )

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
        total_diff=total_diff,
        date_valid=date_valid,
        findings=findings,
    )
