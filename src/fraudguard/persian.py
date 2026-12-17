"""Normalization and parsing helpers for Persian/international invoice text.

Digits may be Latin, Persian or Arabic-Indic; dates may be Jalali or Gregorian
(year-first numeric formats only, so ambiguous day/month orders are never guessed).
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from typing import Literal

import jdatetime

DateCalendar = Literal["jalali", "gregorian"]
DigitScript = Literal["persian", "arabic", "latin"]

_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_SCRIPT_DIGIT_SETS: tuple[tuple[DigitScript, frozenset[str]], ...] = (
    ("persian", frozenset(_PERSIAN_DIGITS)),
    ("arabic", frozenset(_ARABIC_DIGITS)),
    ("latin", frozenset("0123456789")),
)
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
_CURRENCY_WORDS_RE = re.compile(r"(?i)\b(?:usd|eur|gbp|jpy|cny|irr|irt|rial|rials|toman)\b")
_CURRENCY_SYMBOLS = "$€£¥"
_JALALI_YEAR_MIN = 1200
_JALALI_YEAR_MAX = 1699
_GREGORIAN_YEAR_MIN = 1700
_GREGORIAN_YEAR_MAX = 2200


def normalize_digits(text: str) -> str:
    """Convert Persian and Arabic-Indic digits to ASCII digits."""
    return text.translate(_DIGIT_TRANSLATION)


def normalize_text(text: str) -> str:
    """Normalize digits and Arabic Yeh/Kaf variants to their Persian forms."""
    return normalize_digits(text).translate(_LETTER_TRANSLATION)


def detect_digit_scripts(text: str | None) -> set[DigitScript]:
    """Return the digit scripts present in ``text`` (persian/arabic/latin).

    Non-digit characters are ignored; an empty set means the text has no digits.
    """
    if not text:
        return set()
    return {
        script
        for script, characters in _SCRIPT_DIGIT_SETS
        if any(char in characters for char in text)
    }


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
    value = _CURRENCY_WORDS_RE.sub("", value).strip()
    value = value.translate(str.maketrans("", "", _CURRENCY_SYMBOLS)).strip()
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


def _date_parts(text: str | None) -> tuple[int, int, int] | None:
    if text is None:
        return None
    match = _DATE_RE.match(normalize_digits(text).strip())
    if match is None:
        return None
    year, month, day = (int(part) for part in match.groups())
    return year, month, day


def parse_jalali_date(text: str | None) -> jdatetime.date | None:
    """Parse ``YYYY/MM/DD`` (Persian digits allowed) into a Jalali date."""
    parts = _date_parts(text)
    if parts is None:
        return None
    try:
        return jdatetime.date(*parts)
    except ValueError:
        return None


def parse_gregorian_date(text: str | None) -> dt.date | None:
    """Parse a year-first Gregorian date (``YYYY-MM-DD``, ``/`` or ``.`` separators)."""
    parts = _date_parts(text)
    if parts is None:
        return None
    try:
        return dt.date(*parts)
    except ValueError:
        return None


def parse_date(text: str | None) -> tuple[dt.date, DateCalendar] | None:
    """Parse a Jalali or Gregorian date and return ``(gregorian_date, calendar)``.

    Calendar is chosen by year range (Jalali 1200-1699, Gregorian 1700-2200) so
    cross-calendar comparisons happen on one Gregorian timeline.
    """
    parts = _date_parts(text)
    if parts is None:
        return None
    year = parts[0]
    if _GREGORIAN_YEAR_MIN <= year <= _GREGORIAN_YEAR_MAX:
        try:
            return dt.date(*parts), "gregorian"
        except ValueError:
            return None
    if _JALALI_YEAR_MIN <= year <= _JALALI_YEAR_MAX:
        try:
            return jdatetime.date(*parts).togregorian(), "jalali"
        except ValueError:
            return None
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
