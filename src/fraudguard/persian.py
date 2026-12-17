"""Normalization and parsing helpers for Persian invoice text (digits, money, Jalali dates)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

import jdatetime

_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_TRANSLATION = str.maketrans(
    {
        **{char: str(index) for index, char in enumerate(_PERSIAN_DIGITS)},
        **{char: str(index) for index, char in enumerate(_ARABIC_DIGITS)},
    }
)
_LETTER_TRANSLATION = str.maketrans({"ي": "ی", "ك": "ک"})
_MONEY_SEPARATORS = "٬,،\u200c\u200e\u200f \t"
_MONEY_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_DATE_RE = re.compile(r"^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})$")
_UNITS = ("ریال", "تومان", "تومن")


def normalize_digits(text: str) -> str:
    """Convert Persian and Arabic-Indic digits to ASCII digits."""
    return text.translate(_DIGIT_TRANSLATION)


def normalize_text(text: str) -> str:
    """Normalize digits and Arabic Yeh/Kaf variants to their Persian forms."""
    return normalize_digits(text).translate(_LETTER_TRANSLATION)


def to_persian_digits(text: str) -> str:
    """Convert ASCII digits to Persian digits for display."""
    translation = str.maketrans({str(index): char for index, char in enumerate(_PERSIAN_DIGITS)})
    return text.translate(translation)


def parse_money(text: str | None) -> Decimal | None:
    """Parse a printed money amount (e.g. ``۱۲۵٬۰۰۰ ریال``) into ``Decimal``.

    Returns ``None`` for empty or non-numeric input; never guesses a value.
    """
    if text is None:
        return None
    value = normalize_text(text).strip()
    if not value:
        return None
    for unit in _UNITS:
        if value.endswith(unit):
            value = value[: -len(unit)].strip()
            break
    for separator in _MONEY_SEPARATORS:
        value = value.replace(separator, "")
    value = value.replace("٫", ".")
    if not _MONEY_RE.match(value):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def parse_jalali_date(text: str | None) -> jdatetime.date | None:
    """Parse ``YYYY/MM/DD`` (Persian digits allowed) into a Jalali date."""
    if text is None:
        return None
    match = _DATE_RE.match(normalize_digits(text).strip())
    if match is None:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return jdatetime.date(year, month, day)
    except ValueError:
        return None


def format_money_fa(value: Decimal, unit: str = "ریال") -> str:
    """Format a ``Decimal`` with Persian digits and thousands separators."""
    text = f"{value:,f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    text = to_persian_digits(text).replace(",", "٬").replace(".", "٫")
    return f"{text} {unit}".strip()


def format_date_fa(value: jdatetime.date) -> str:
    """Format a Jalali date as ``۱۴۰۵/۰۹/۲۶``."""
    return to_persian_digits(f"{value.year:04d}/{value.month:02d}/{value.day:02d}")
