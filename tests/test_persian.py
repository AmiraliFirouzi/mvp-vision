from decimal import Decimal

import jdatetime
import pytest

from fraudguard.persian import (
    format_date_fa,
    format_money_fa,
    normalize_digits,
    normalize_text,
    parse_jalali_date,
    parse_money,
    to_persian_digits,
)


def test_normalize_digits_converts_persian_and_arabic_digits() -> None:
    assert normalize_digits("۱۲۳ ٤٥٦ 789") == "123 456 789"


def test_normalize_text_maps_arabic_letters() -> None:
    assert normalize_text("ريال كالا") == "ریال کالا"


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
