from datetime import date
from decimal import Decimal

import jdatetime
import pytest

from fraudguard.persian import (
    detect_digit_scripts,
    format_date_fa,
    format_money_fa,
    normalize_digits,
    normalize_text,
    parse_date,
    parse_gregorian_date,
    parse_jalali_date,
    parse_money,
    to_persian_digits,
)


def test_normalize_digits_converts_persian_and_arabic_digits() -> None:
    assert normalize_digits("۱۲۳ ٤٥٦ 789") == "123 456 789"


def test_normalize_text_maps_arabic_letters() -> None:
    assert normalize_text("ريال كالا") == "ریال کالا"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, set()),
        ("", set()),
        ("بدون رقم", set()),
        ("1405/09/26", {"latin"}),
        ("۱۴۰۵/۰۹/۲۶", {"persian"}),
        ("١٤٠٥/٠٩/٢٦", {"arabic"}),
        ("۱۲۳456", {"persian", "latin"}),
        ("۱۲٣", {"persian", "arabic"}),
    ],
)
def test_detect_digit_scripts(text: str | None, expected: set[str]) -> None:
    assert detect_digit_scripts(text) == expected


def test_to_persian_digits_only_changes_ascii_digits() -> None:
    assert to_persian_digits("1405/09/26") == "۱۴۰۵/۰۹/۲۶"
    assert to_persian_digits("abc") == "abc"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("۱۲۵٬۰۰۰", Decimal("125000")),
        ("1,250,000 ریال", Decimal("1250000")),
        ("۲۵۰۰۰۰ تومان", Decimal("250000")),
        ("125000ریال", Decimal("125000")),
        ("۱۲٫۵", Decimal("12.5")),
        ("-1,000", Decimal("-1000")),
        ("1,250.50 USD", Decimal("1250.50")),
        ("$99", Decimal("99")),
        ("150.00 EUR", Decimal("150.00")),
        ("  ", None),
        ("", None),
        (None, None),
        ("نامشخص", None),
        ("12.3.4", None),
    ],
)
def test_parse_money(text: str | None, expected: Decimal | None) -> None:
    assert parse_money(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("۱۴۰۵/۰۹/۲۶", jdatetime.date(1405, 9, 26)),
        ("1405-09-26", jdatetime.date(1405, 9, 26)),
        ("1405.9.26", jdatetime.date(1405, 9, 26)),
        ("1405/13/01", None),
        ("1405/12/29", jdatetime.date(1405, 12, 29)),
        ("1405/12/30", None),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_jalali_date(text: str | None, expected: jdatetime.date | None) -> None:
    assert parse_jalali_date(text) == expected


def test_format_money_fa_uses_persian_digits_and_separator() -> None:
    assert format_money_fa(Decimal("348000")) == "۳۴۸٬۰۰۰ ریال"
    assert format_money_fa(Decimal("12.50"), unit="تومان") == "۱۲٫۵ تومان"
    assert format_money_fa(Decimal("-1000"), unit="") == "-۱٬۰۰۰"


def test_format_date_fa_pads_and_converts_digits() -> None:
    assert format_date_fa(jdatetime.date(1405, 9, 6)) == "۱۴۰۵/۰۹/۰۶"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-17", date(2026, 12, 17)),
        ("2026/12/17", date(2026, 12, 17)),
        ("2026.12.17", date(2026, 12, 17)),
        ("۲۰۲۶-۱۲-۱۷", date(2026, 12, 17)),
        ("2026-02-30", None),
        ("2026-12-17T10:00:00", None),
        ("17/12/2026", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_gregorian_date(text: str | None, expected: date | None) -> None:
    assert parse_gregorian_date(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1405/09/26", (date(2026, 12, 17), "jalali")),
        ("۱۴۰۵/۰۹/۲۶", (date(2026, 12, 17), "jalali")),
        ("2026-12-17", (date(2026, 12, 17), "gregorian")),
        ("2026/12/17", (date(2026, 12, 17), "gregorian")),
        ("2026-02-30", None),
        ("1405/13/01", None),
        ("3000-01-01", None),
        ("1000/01/01", None),
        ("not a date", None),
        (None, None),
    ],
)
def test_parse_date_detects_calendar_by_year_range(
    text: str | None, expected: tuple[date, str] | None
) -> None:
    assert parse_date(text) == expected


def test_parse_date_equates_jalali_and_gregorian_equivalents() -> None:
    jalali = parse_date("1405/09/26")
    gregorian = parse_date("2026-12-17")
    assert jalali is not None and gregorian is not None
    assert jalali[0] == gregorian[0] == date(2026, 12, 17)
    assert jalali[1] == "jalali"
    assert gregorian[1] == "gregorian"
