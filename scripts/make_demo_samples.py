"""Generate the reproducible insurance demo samples and role-specific mock sidecars.

Run from anywhere:
    .\\.venv\\Scripts\\python.exe scripts\\make_demo_samples.py

The images are synthetic (PIL/numpy) and deterministic. Each sample gets:

* ``{source_sha256}.vlm-a.mock.json``: extraction-only VLM-A payload
  (``extraction`` + ``field_metadata``, no visual anomalies/narrative);
* ``{stable_review_key}.vlm-b.mock.json``: VLM-B ``VLMReviewResult`` replay
  keyed by the stable review package content (not by run_id or PNG bytes).

The script seeds the same mock pipeline with the shared client factory to
obtain the stable review key, so UI, Golden Set and tests replay identical data.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "samples"
SAMPLE_DATE = "1405/09/26"
_SAMPLE_TODAY = date(2026, 12, 17)
_IMPORTANT_FIELDS = (
    "holder_name",
    "national_id_raw",
    "invoice_number",
    "issue_date_raw",
    "subtotal",
    "discount",
    "tax_and_fees",
    "insurance_share",
    "patient_copay",
    "non_covered_total",
    "payable_total",
    "declared_total",
)

# ---------------------------------------------------------------------------
# Minimal Persian shaper (Pillow on this machine has no libraqm)
# ---------------------------------------------------------------------------

_FORMS: dict[str, tuple[str, str | None, str | None, str | None]] = {
    "ا": ("\ufe8d", None, None, "\ufe8e"),
    "آ": ("\ufe81", None, None, "\ufe82"),
    "ب": ("\ufe8f", "\ufe91", "\ufe92", "\ufe90"),
    "پ": ("\ufb56", "\ufb58", "\ufb59", "\ufb57"),
    "ت": ("\ufe95", "\ufe97", "\ufe98", "\ufe96"),
    "ث": ("\ufe99", "\ufe9b", "\ufe9c", "\ufe9a"),
    "ج": ("\ufe9d", "\ufe9f", "\ufea0", "\ufe9e"),
    "چ": ("\ufb7a", "\ufb7c", "\ufb7d", "\ufb7b"),
    "ح": ("\ufea1", "\ufea3", "\ufea4", "\ufea2"),
    "خ": ("\ufea5", "\ufea7", "\ufea8", "\ufea6"),
    "د": ("\ufea9", None, None, "\ufeaa"),
    "ذ": ("\ufeab", None, None, "\ufeac"),
    "ر": ("\ufead", None, None, "\ufeae"),
    "ز": ("\ufeaf", None, None, "\ufeb0"),
    "ژ": ("\ufb8a", None, None, "\ufb8b"),
    "س": ("\ufeb1", "\ufeb3", "\ufeb4", "\ufeb2"),
    "ش": ("\ufeb5", "\ufeb7", "\ufeb8", "\ufeb6"),
    "ص": ("\ufeb9", "\ufebb", "\ufebc", "\ufeba"),
    "ض": ("\ufebd", "\ufebf", "\ufec0", "\ufebe"),
    "ط": ("\ufec1", "\ufec3", "\ufec4", "\ufec2"),
    "ظ": ("\ufec5", "\ufec7", "\ufec8", "\ufec6"),
    "ع": ("\ufec9", "\ufecb", "\ufecc", "\ufeca"),
    "غ": ("\ufecd", "\ufecf", "\ufed0", "\ufece"),
    "ف": ("\ufed1", "\ufed3", "\ufed4", "\ufed2"),
    "ق": ("\ufed5", "\ufed7", "\ufed8", "\ufed6"),
    "ک": ("\ufed9", "\ufedb", "\ufedc", "\ufeda"),
    "ك": ("\ufed9", "\ufedb", "\ufedc", "\ufeda"),
    "گ": ("\ufb92", "\ufb94", "\ufb95", "\ufb93"),
    "ل": ("\ufedd", "\ufedf", "\ufee0", "\ufede"),
    "م": ("\ufee1", "\ufee3", "\ufee4", "\ufee2"),
    "ن": ("\ufee5", "\ufee7", "\ufee8", "\ufee6"),
    "و": ("\ufeed", None, None, "\ufeee"),
    "ه": ("\ufee9", "\ufeeb", "\ufeec", "\ufeea"),
    "ی": ("\ufef1", "\ufef3", "\ufef4", "\ufef2"),
    "ي": ("\ufef1", "\ufef3", "\ufef4", "\ufef2"),
    "ة": ("\ufe93", None, None, "\ufe94"),
    "ء": ("\ufe80", None, None, None),
}


def _shape_fa(text: str) -> str:
    chars = list(text)
    shaped: list[str] = []
    for index, char in enumerate(chars):
        if char == "\u200c":
            shaped.append("")
            continue
        forms = _FORMS.get(char)
        if forms is None:
            shaped.append(char)
            continue
        isolated, initial, medial, final = forms
        previous = chars[index - 1] if index > 0 else ""
        following = chars[index + 1] if index + 1 < len(chars) else ""
        previous_forms = _FORMS.get(previous)
        previous_joins = previous_forms is not None and previous_forms[1] is not None
        next_joins = following in _FORMS
        if previous_joins and next_joins and medial is not None:
            shaped.append(medial)
        elif previous_joins and final is not None:
            shaped.append(final)
        elif next_joins and initial is not None:
            shaped.append(initial)
        else:
            shaped.append(isolated)
    return "".join(reversed(shaped))


def _font(size: int, *, english: bool = False, bold: bool = False) -> ImageFont.FreeTypeFont:
    windows = Path(r"C:\Windows\Fonts")
    if english:
        candidates = ["arialbd.ttf", "arial.ttf"] if bold else ["arial.ttf", "arialbd.ttf"]
    else:
        candidates = ["tahomabd.ttf", "tahoma.ttf"] if bold else ["tahoma.ttf", "tahomabd.ttf"]
    candidates += ["arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
    for name in candidates:
        path = windows / name
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow fallback
        return ImageFont.load_default()


def _draw_fa(
    draw: ImageDraw.ImageDraw,
    right_x: int,
    top_y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int] = (25, 25, 25),
) -> None:
    shaped = _shape_fa(text)
    width = draw.textlength(shaped, font=font)
    draw.text((right_x - width, top_y), shaped, font=font, fill=fill)


def _draw_ltr(
    draw: ImageDraw.ImageDraw,
    left_x: int,
    top_y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int] = (25, 25, 25),
) -> None:
    draw.text((left_x, top_y), text, font=font, fill=fill)


def _encode_jpeg(
    image: Image.Image,
    *,
    exif: Image.Exif | None = None,
    quality: int = 92,
) -> bytes:
    buffer = io.BytesIO()
    kwargs: dict[str, object] = {"format": "JPEG", "quality": quality}
    if exif is not None:
        kwargs["exif"] = exif
    image.save(buffer, **kwargs)
    return buffer.getvalue()


def _clean_camera_exif() -> Image.Exif:
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    return exif


# ---------------------------------------------------------------------------
# Sample 1: clean pharmacy prescription
# ---------------------------------------------------------------------------


def _sample_pharmacy_clean() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (252, 252, 250))
    draw = ImageDraw.Draw(image)
    title_fa = _font(34, bold=True)
    title_en = _font(20, english=True, bold=True)
    body = _font(22)
    small = _font(19)
    bold = _font(22, bold=True)
    number = _font(20, english=True)

    draw.rectangle([20, 20, 879, 1179], outline=(40, 60, 80), width=3)
    draw.rectangle([20, 20, 879, 110], fill=(224, 238, 248))
    _draw_fa(draw, 850, 34, "نسخه داروخانه", title_fa, (20, 50, 80))
    _draw_ltr(draw, 45, 52, "PHARMACY PRESCRIPTION", title_en, (40, 80, 110))

    _draw_fa(draw, 850, 140, "داروخانه مهر", bold)
    _draw_ltr(draw, 45, 142, "Invoice: RX-1405-001", number)
    _draw_fa(draw, 850, 180, "تاریخ:", small)
    _draw_ltr(draw, 730, 180, SAMPLE_DATE, number)

    draw.line([(40, 225), (860, 225)], fill=(60, 60, 60), width=2)
    headers = ["شرح دارو", "تعداد", "قیمت واحد", "جمع ردیف", "سهم بیمه", "سهم بیمار"]
    xs = [845, 610, 500, 380, 245, 105]
    for header, x in zip(headers, xs, strict=True):
        _draw_fa(draw, x, 245, header, _font(19, bold=True), (30, 30, 30))
    draw.line([(40, 280), (860, 280)], fill=(120, 120, 120), width=1)

    rows = [
        ("قرص آتورواستاتین", "2", "85,000", "170,000", "119,000", "51,000"),
        ("شربت سرفه", "1", "145,000", "145,000", "101,500", "43,500"),
    ]
    y = 305
    for row in rows:
        _draw_fa(draw, 845, y, row[0], body)
        for value, x in zip(row[1:], [610, 500, 380, 245, 105], strict=True):
            _draw_ltr(draw, x, y, value, number)
        y += 52
        draw.line([(40, y - 12), (860, y - 12)], fill=(190, 190, 190), width=1)

    totals = [
        ("جمع اقلام", "315,000"),
        ("تعرفه خدمات دارویی", "15,000"),
        ("سهم سازمان بیمه", "220,500"),
        ("مبلغ قابل پرداخت", "109,500"),
    ]
    y = 900
    for label, value in totals:
        _draw_fa(draw, 660, y, label, bold if "قابل" in label else body)
        _draw_ltr(draw, 380, y, value, number)
        y += 48
    draw.rectangle([40, 870, 860, 1125], outline=(70, 70, 70), width=2)
    draw.rectangle([500, 1085, 850, 1160], outline=(170, 40, 40), width=3)
    _draw_fa(draw, 820, 1104, "مهر سازمان بیمه", small, (150, 40, 40))
    _draw_fa(draw, 850, 1125, "نسخه الکترونیک", small)

    payload: dict[str, object] = {
        "extraction": {
            "document_type": "medical_prescription",
            "vendor_name": "داروخانه مهر",
            "invoice_number": "RX-1405-001",
            "issue_date_raw": SAMPLE_DATE,
            "items": [
                {
                    "description": "قرص آتورواستاتین",
                    "quantity": "2",
                    "unit_price": "85000",
                    "line_total": "170000",
                    "insurance_share": "119000",
                    "patient_share": "51000",
                },
                {
                    "description": "شربت سرفه",
                    "quantity": "1",
                    "unit_price": "145000",
                    "line_total": "145000",
                    "insurance_share": "101500",
                    "patient_share": "43500",
                },
            ],
            "subtotal": "315000",
            "discount": None,
            "tax_and_fees": "15000",
            "insurance_share": "220500",
            "payable_total": "109500",
            "declared_total": "109500",
            "stamps": ["مهر سازمان بیمه"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(image, exif=_clean_camera_exif(), quality=92), payload


# ---------------------------------------------------------------------------
# Sample 2: auto-repair invoice edited in Photoshop (mismatched labor amount)
# ---------------------------------------------------------------------------


def _sample_auto_repair_edited() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (246, 246, 244))
    draw = ImageDraw.Draw(image)
    title_fa = _font(34, bold=True)
    title_en = _font(20, english=True, bold=True)
    body = _font(22)
    bold = _font(22, bold=True)
    number = _font(20, english=True)

    draw.rectangle([20, 20, 879, 1179], outline=(70, 55, 45), width=3)
    draw.rectangle([20, 20, 879, 110], fill=(240, 228, 214))
    _draw_fa(draw, 850, 34, "فاکتور تعمیرگاه", title_fa, (70, 45, 25))
    _draw_ltr(draw, 45, 52, "AUTO REPAIR INVOICE", title_en, (90, 60, 35))

    _draw_fa(draw, 850, 140, "تعمیرگاه امید", bold)
    _draw_ltr(draw, 45, 142, "Invoice: AR-5521", number)
    _draw_fa(draw, 850, 180, "تاریخ:", body)
    _draw_ltr(draw, 730, 180, SAMPLE_DATE, number)

    draw.line([(40, 225), (860, 225)], fill=(60, 60, 60), width=2)
    headers = ["شرح خدمت", "تعداد", "قیمت واحد", "جمع ردیف"]
    xs = [845, 520, 390, 220]
    for header, x in zip(headers, xs, strict=True):
        _draw_fa(draw, x, 245, header, _font(19, bold=True))
    draw.line([(40, 280), (860, 280)], fill=(120, 120, 120), width=1)

    rows = [
        ("اجرت تعویض روغن", "1", "1,800,000", "1,300,000"),
        ("فیلتر روغن", "1", "450,000", "450,000"),
        ("لنت ترمز جلو", "1", "3,200,000", "3,200,000"),
    ]
    y = 315
    for row in rows:
        _draw_fa(draw, 845, y, row[0], body)
        for value, x in zip(row[1:], [520, 390, 220], strict=True):
            _draw_ltr(draw, x, y, value, number)
        y += 62
        draw.line([(40, y - 16), (860, y - 16)], fill=(190, 190, 190), width=1)

    _draw_fa(draw, 660, 860, "جمع کل", bold)
    _draw_ltr(draw, 220, 860, "4,950,000", number)
    draw.rectangle([500, 1030, 850, 1110], outline=(150, 40, 40), width=3)
    _draw_fa(draw, 820, 1050, "مهر تعمیرگاه", _font(19), (150, 40, 40))
    _draw_fa(draw, 850, 1120, "امضا: مدیر تعمیرگاه", _font(19))

    exif = _clean_camera_exif()
    exif[305] = "Adobe Photoshop 2024"
    payload: dict[str, object] = {
        "extraction": {
            "document_type": "auto_repair",
            "vendor_name": "تعمیرگاه امید",
            "invoice_number": "AR-5521",
            "issue_date_raw": SAMPLE_DATE,
            "items": [
                {
                    "description": "اجرت تعویض روغن",
                    "quantity": "1",
                    "unit_price": "1800000",
                    "line_total": "1300000",
                },
                {
                    "description": "فیلتر روغن",
                    "quantity": "1",
                    "unit_price": "450000",
                    "line_total": "450000",
                },
                {
                    "description": "لنت ترمز جلو",
                    "quantity": "1",
                    "unit_price": "3200000",
                    "line_total": "3200000",
                },
            ],
            "subtotal": None,
            "discount": None,
            "tax_and_fees": None,
            "insurance_share": None,
            "payable_total": None,
            "declared_total": "4950000",
            "stamps": ["مهر تعمیرگاه"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(image, exif=exif, quality=88), payload


# ---------------------------------------------------------------------------
# Sample 3: hospital bill on photographed paper with a flat Paint patch
# ---------------------------------------------------------------------------


def _sample_hospital_paint_erased() -> tuple[bytes, dict[str, object]]:
    width, height = 600, 800
    yy, xx = np.mgrid[0:height, 0:width]
    paper = 226 + 10 * np.sin(xx / 85.0) + 7 * np.cos(yy / 70.0)
    base = np.stack([paper, paper * 0.985, paper * 0.95], axis=2)
    base_image = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(base_image)
    title_fa = _font(30, bold=True)
    body = _font(19)
    bold = _font(19, bold=True)
    number = _font(17, english=True)

    draw.rectangle([24, 24, 575, 775], outline=(45, 45, 45), width=2)
    _draw_fa(draw, 550, 40, "صورت‌حساب بیمارستان", title_fa, (25, 25, 25))
    _draw_ltr(draw, 40, 46, "HOSPITAL BILL", _font(16, english=True, bold=True))
    _draw_fa(draw, 550, 95, "بیمارستان مهر", bold)
    _draw_ltr(draw, 40, 96, "Bill: HB-1405-314", number)
    _draw_fa(draw, 550, 130, "تاریخ:", body)
    _draw_ltr(draw, 470, 130, SAMPLE_DATE, number)
    draw.line([(36, 165), (564, 165)], fill=(50, 50, 50), width=2)

    _draw_fa(draw, 550, 185, "شرح خدمات", bold)
    _draw_fa(draw, 300, 185, "تعداد", bold)
    _draw_fa(draw, 200, 185, "مبلغ", bold)
    draw.line([(36, 215), (564, 215)], fill=(100, 100, 100), width=1)
    _draw_fa(draw, 550, 235, "هزینه بستری", body)
    _draw_ltr(draw, 285, 235, "1", number)
    _draw_ltr(draw, 140, 235, "1,800,000", number)
    _draw_fa(draw, 550, 280, "خدمات پرستاری", body)
    _draw_ltr(draw, 285, 280, "1", number)
    _draw_ltr(draw, 140, 280, "50,000", number)
    draw.line([(36, 325), (564, 325)], fill=(120, 120, 120), width=1)

    _draw_fa(draw, 360, 400, "جمع اقلام", body)
    _draw_ltr(draw, 140, 400, "1,850,000", number)
    _draw_fa(draw, 360, 445, "سهم سازمان بیمه", body)
    _draw_ltr(draw, 140, 445, "1,000,000", number)
    _draw_fa(draw, 360, 530, "مبلغ قابل پرداخت", bold)
    _draw_ltr(draw, 140, 530, "850,000", number)
    draw.rectangle([380, 690, 555, 755], outline=(160, 45, 45), width=3)
    _draw_fa(draw, 535, 708, "مهر بیمارستان", _font(17), (145, 40, 40))
    _draw_fa(draw, 360, 610, "تاریخ ترخیص:", body)
    _draw_ltr(draw, 150, 610, SAMPLE_DATE, number)

    # Camera sensor noise over the whole sheet (paper photo, not a digital PDF).
    rng = np.random.default_rng(20261217)
    noisy = np.asarray(base_image, dtype=np.float32)
    noise = rng.normal(0.0, 2.4, size=noisy.shape[:2] + (1,))
    noisy = np.clip(noisy + noise, 0, 255).astype(np.uint8)
    photo = Image.fromarray(noisy)
    # Flat Paint patch over the first digit of the payable amount (850,000 -> 50,000 look).
    draw_photo = ImageDraw.Draw(photo)
    patch_box = (136, 522, 166, 556)  # 30 x 34 flat patch covering the erased leading digit
    draw_photo.rectangle(patch_box, fill=(252, 252, 250))

    payload: dict[str, object] = {
        "extraction": {
            "document_type": "hospital_bill",
            "vendor_name": "بیمارستان مهر",
            "invoice_number": "HB-1405-314",
            "issue_date_raw": SAMPLE_DATE,
            "items": [
                {
                    "description": "هزینه بستری",
                    "quantity": "1",
                    "unit_price": "1800000",
                    "line_total": "1800000",
                },
                {
                    "description": "خدمات پرستاری",
                    "quantity": "1",
                    "unit_price": "50000",
                    "line_total": "50000",
                },
            ],
            "subtotal": "1850000",
            "discount": None,
            "tax_and_fees": None,
            "insurance_share": "1000000",
            "payable_total": "350000",
            "declared_total": "350000",
            "stamps": ["مهر بیمارستان"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(photo, exif=_clean_camera_exif(), quality=92), payload


# ---------------------------------------------------------------------------
# Sample 4: non-financial police accident report
# ---------------------------------------------------------------------------


def _sample_police_report() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (250, 250, 247))
    draw = ImageDraw.Draw(image)
    title_fa = _font(34, bold=True)
    title_en = _font(19, english=True, bold=True)
    body = _font(21)
    bold = _font(21, bold=True)
    small = _font(18)
    number = _font(20, english=True)

    draw.rectangle([20, 20, 879, 1179], outline=(35, 55, 85), width=3)
    draw.rectangle([20, 20, 879, 115], fill=(226, 234, 244))
    _draw_fa(draw, 850, 32, "گزارش حادثه رانندگی", title_fa, (25, 45, 75))
    _draw_ltr(draw, 45, 55, "POLICE ACCIDENT REPORT", title_en, (45, 65, 95))

    _draw_fa(draw, 850, 145, "پلیس راهور", bold)
    _draw_ltr(draw, 45, 147, "Report: PR-1405-0912", number)
    _draw_fa(draw, 850, 185, "تاریخ:", body)
    _draw_ltr(draw, 730, 185, SAMPLE_DATE, number)

    draw.line([(40, 230), (860, 230)], fill=(70, 70, 70), width=2)
    fields = [
        ("محل حادثه", "بزرگراه شهید همت، خروجی پل چوبی"),
        ("نوع حادثه", "برخورد دو خودرو سواری از سمت عقب"),
        ("خودرو اول", "سواری سفید رنگ با پلاک مشخص"),
        ("خودرو دوم", "سواری نقره‌ای رنگ با پلاک مشخص"),
        ("شرح حادثه", "خودرو دوم هنگام تغییر خط با خودرو اول برخورد کرده است."),
        ("نتیجه بازرسی", "خسارت بدنه در هر دو خودرو گزارش شده است."),
    ]
    y = 270
    for label, value in fields:
        _draw_fa(draw, 850, y, label + ":", bold)
        _draw_fa(draw, 690, y, value, body)
        draw.line([(40, y + 50), (860, y + 50)], fill=(205, 205, 205), width=1)
        y += 78

    y = 800
    for _ in range(5):
        _draw_fa(
            draw,
            850,
            y,
            "توضیحات تکمیلی درباره وضعیت جاده و شرایط دید در زمان حادثه ثبت شده است.",
            small,
            (90, 90, 90),
        )
        y += 44

    draw.ellipse([610, 1010, 840, 1140], outline=(165, 45, 45), width=4)
    _draw_fa(draw, 800, 1055, "مهر پلیس راهور", _font(19), (150, 40, 40))
    _draw_fa(draw, 500, 1125, "امضای افسر کشیک", small)

    payload: dict[str, object] = {
        "extraction": {
            "document_type": "police_report",
            "vendor_name": "پلیس راهور",
            "invoice_number": "PR-1405-0912",
            "issue_date_raw": SAMPLE_DATE,
            "items": [],
            "subtotal": None,
            "discount": None,
            "tax_and_fees": None,
            "insurance_share": None,
            "payable_total": None,
            "declared_total": None,
            "stamps": ["مهر پلیس راهور"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(image, exif=_clean_camera_exif(), quality=92), payload


# ---------------------------------------------------------------------------
# Sample 5: clean English general invoice with role-based payment components
# ---------------------------------------------------------------------------


def _sample_english_general_invoice_clean() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (250, 251, 252))
    draw = ImageDraw.Draw(image)
    title = _font(34, english=True, bold=True)
    subtitle = _font(20, english=True, bold=True)
    body = _font(22, english=True)
    bold = _font(22, english=True, bold=True)
    small = _font(19, english=True)

    draw.rectangle([20, 20, 879, 1179], outline=(40, 55, 75), width=3)
    draw.rectangle([20, 20, 879, 110], fill=(223, 235, 246))
    _draw_ltr(draw, 45, 34, "GENERAL INVOICE", title, (20, 45, 75))
    _draw_ltr(draw, 560, 52, "NORTHSIDE CLINIC", subtitle, (45, 70, 100))
    _draw_ltr(draw, 45, 140, "Vendor: Northside Clinic", bold)
    _draw_ltr(draw, 520, 140, "Invoice: INV-2026-045", body)
    _draw_ltr(draw, 45, 178, "Holder: Sara Ahmadi", body)
    _draw_ltr(draw, 520, 178, "Date: 2026-12-10", body)
    _draw_ltr(draw, 45, 216, "National ID: 0499370899", body)
    draw.line([(40, 258), (860, 258)], fill=(60, 60, 60), width=2)

    headers = ["Description", "Qty", "Unit Price", "Line Total", "Insurer", "Patient"]
    xs = [45, 430, 500, 610, 720, 800]
    for header, x in zip(headers, xs, strict=True):
        _draw_ltr(draw, x, 275, header, small, (30, 30, 30))
    draw.line([(40, 308), (860, 308)], fill=(120, 120, 120), width=1)
    rows = [
        ("Consultation", "1", "900,000", "900,000", "600,000", "300,000"),
        ("Lab tests", "2", "250,000", "500,000", "100,000", "400,000"),
    ]
    y = 335
    for row in rows:
        for cell, x in zip(row, xs, strict=True):
            _draw_ltr(draw, x, y, cell, body)
        y += 55
        draw.line([(40, y - 15), (860, y - 15)], fill=(195, 195, 195), width=1)

    totals = [
        ("Items Subtotal", "1,400,000"),
        ("Service Tax", "60,000"),
        ("Insurer Share", "700,000"),
        ("Patient Copay", "300,000"),
        ("Non-Covered", "400,000"),
        ("Amount Payable", "760,000"),
    ]
    y = 780
    for label, value in totals:
        _draw_ltr(draw, 60, y, label, bold if label == "Amount Payable" else body)
        _draw_ltr(draw, 360, y, value, body)
        y += 46
    draw.rectangle([40, 750, 860, 1080], outline=(70, 70, 70), width=2)
    draw.rectangle([560, 1085, 850, 1155], outline=(165, 45, 45), width=3)
    _draw_ltr(draw, 590, 1105, "NORTHSIDE CLINIC STAMP", small, (145, 40, 40))

    payload: dict[str, object] = {
        "extraction": {
            "document_type": "general_invoice",
            "vendor_name": "Northside Clinic",
            "holder_name": "Sara Ahmadi",
            "national_id_raw": "0499370899",
            "invoice_number": "INV-2026-045",
            "issue_date_raw": "2026-12-10",
            "items": [
                {
                    "description": "Consultation",
                    "quantity": "1",
                    "unit_price": "900000",
                    "line_total": "900000",
                    "insurance_share": "600000",
                    "patient_share": "300000",
                },
                {
                    "description": "Lab tests",
                    "quantity": "2",
                    "unit_price": "250000",
                    "line_total": "500000",
                    "insurance_share": "100000",
                    "patient_share": "400000",
                },
            ],
            "subtotal": "1400000",
            "discount": None,
            "tax_and_fees": "60000",
            "insurance_share": "700000",
            "patient_copay": "300000",
            "non_covered_total": "400000",
            "payable_total": "760000",
            "declared_total": "760000",
            "stamps": ["Northside Clinic Stamp"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(image, exif=_clean_camera_exif(), quality=92), payload


# ---------------------------------------------------------------------------
# Sample 6: English invoice whose extraction swaps insurer/patient roles
# ---------------------------------------------------------------------------


def _sample_english_invoice_roles_swapped() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (249, 249, 246))
    draw = ImageDraw.Draw(image)
    title = _font(34, english=True, bold=True)
    subtitle = _font(20, english=True, bold=True)
    body = _font(22, english=True)
    bold = _font(22, english=True, bold=True)
    small = _font(19, english=True)

    draw.rectangle([20, 20, 879, 1179], outline=(55, 65, 50), width=3)
    draw.rectangle([20, 20, 879, 110], fill=(229, 239, 224))
    _draw_ltr(draw, 45, 34, "GENERAL INVOICE", title, (30, 60, 35))
    _draw_ltr(draw, 530, 52, "RIVERSIDE DIAGNOSTICS", subtitle, (50, 85, 55))
    _draw_ltr(draw, 45, 140, "Vendor: Riverside Diagnostics", bold)
    _draw_ltr(draw, 520, 140, "Invoice: INV-2026-046", body)
    _draw_ltr(draw, 45, 178, "Holder: Omid Karimi", body)
    _draw_ltr(draw, 520, 178, "Date: 2026-12-11", body)
    _draw_ltr(draw, 45, 216, "National ID: 0499370899", body)
    draw.line([(40, 258), (860, 258)], fill=(60, 60, 60), width=2)

    headers = ["Description", "Qty", "Unit Price", "Line Total", "Insurer", "Patient"]
    xs = [45, 430, 500, 610, 720, 800]
    for header, x in zip(headers, xs, strict=True):
        _draw_ltr(draw, x, 275, header, small, (30, 30, 30))
    draw.line([(40, 308), (860, 308)], fill=(120, 120, 120), width=1)
    rows = [
        ("Blood panel", "1", "800,000", "800,000", "500,000", "300,000"),
        ("Imaging", "2", "300,000", "600,000", "200,000", "400,000"),
    ]
    y = 335
    for row in rows:
        for cell, x in zip(row, xs, strict=True):
            _draw_ltr(draw, x, y, cell, body)
        y += 55
        draw.line([(40, y - 15), (860, y - 15)], fill=(195, 195, 195), width=1)

    totals = [
        ("Items Subtotal", "1,400,000"),
        ("Service Tax", "60,000"),
        ("Patient Copay", "700,000"),
        ("Insurer Share", "300,000"),
        ("Non-Covered", "400,000"),
        ("Amount Payable", "760,000"),
    ]
    y = 780
    for label, value in totals:
        _draw_ltr(draw, 60, y, label, bold if label == "Amount Payable" else body)
        _draw_ltr(draw, 360, y, value, body)
        y += 46
    draw.rectangle([40, 750, 860, 1080], outline=(70, 70, 70), width=2)
    draw.ellipse([600, 1075, 850, 1155], outline=(160, 50, 50), width=3)
    _draw_ltr(draw, 625, 1102, "RIVERSIDE LAB STAMP", small, (145, 40, 40))

    payload: dict[str, object] = {
        "extraction": {
            "document_type": "general_invoice",
            "vendor_name": "Riverside Diagnostics",
            "holder_name": "Omid Karimi",
            "national_id_raw": "0499370899",
            "invoice_number": "INV-2026-046",
            "issue_date_raw": "2026-12-11",
            "items": [
                {
                    "description": "Blood panel",
                    "quantity": "1",
                    "unit_price": "800000",
                    "line_total": "800000",
                    "insurance_share": "500000",
                    "patient_share": "300000",
                },
                {
                    "description": "Imaging",
                    "quantity": "2",
                    "unit_price": "300000",
                    "line_total": "600000",
                    "insurance_share": "200000",
                    "patient_share": "400000",
                },
            ],
            "subtotal": "1400000",
            "discount": None,
            "tax_and_fees": "60000",
            "insurance_share": "300000",
            "patient_copay": "700000",
            "non_covered_total": "400000",
            "payable_total": "760000",
            "declared_total": "760000",
            "stamps": ["Riverside Lab Stamp"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(image, exif=_clean_camera_exif(), quality=92), payload


# ---------------------------------------------------------------------------
# Sample 7: WhatsApp-stripped scan with digit tampering and total mismatch
# ---------------------------------------------------------------------------


def _sample_whatsapp_digit_tamper() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (247, 247, 245))
    draw = ImageDraw.Draw(image)
    title = _font(34, english=True, bold=True)
    subtitle = _font(20, english=True, bold=True)
    body = _font(22, english=True)
    bold = _font(22, english=True, bold=True)
    small = _font(19, english=True)

    draw.rectangle([20, 20, 879, 1179], outline=(55, 55, 55), width=3)
    draw.rectangle([20, 20, 879, 110], fill=(230, 234, 238))
    _draw_ltr(draw, 45, 34, "PHARMACY RECEIPT", title, (30, 45, 60))
    _draw_ltr(draw, 590, 52, "CITYCARE PHARMACY", subtitle, (50, 70, 90))
    _draw_ltr(draw, 45, 140, "Vendor: CityCare Pharmacy", bold)
    _draw_ltr(draw, 520, 140, "Invoice: RX-2026-071", body)
    _draw_ltr(draw, 45, 178, "Holder: Nima Rezaei", body)
    _draw_ltr(draw, 520, 178, "Date: 2026-12-12", body)
    _draw_ltr(draw, 45, 216, "National ID: 0499370899", body)
    draw.line([(40, 258), (860, 258)], fill=(60, 60, 60), width=2)

    headers = ["Description", "Qty", "Unit Price", "Line Total", "Insurer", "Patient"]
    xs = [45, 430, 500, 610, 720, 800]
    for header, x in zip(headers, xs, strict=True):
        _draw_ltr(draw, x, 275, header, small, (30, 30, 30))
    draw.line([(40, 308), (860, 308)], fill=(120, 120, 120), width=1)
    rows = [
        ("Amoxicillin 500mg", "2", "150,000", "300,000", "200,000", "100,000"),
        ("Ibuprofen 400mg", "1", "200,000", "200,000", "120,000", "80,000"),
    ]
    y = 335
    for row in rows:
        for cell, x in zip(row, xs, strict=True):
            _draw_ltr(draw, x, y, cell, body)
        y += 55
        draw.line([(40, y - 15), (860, y - 15)], fill=(195, 195, 195), width=1)

    totals = [
        ("Items Subtotal", "500,000"),
        ("Service Tax", "20,000"),
        ("Insurer Share", "320,000"),
        ("Patient Copay", "180,000"),
        ("Amount Payable", "250,000"),
    ]
    y = 800
    for label, value in totals:
        _draw_ltr(draw, 60, y, label, bold if label == "Amount Payable" else body)
        _draw_ltr(draw, 360, y, value, body)
        y += 48
    draw.rectangle([40, 770, 860, 1030], outline=(70, 70, 70), width=2)

    # No EXIF (as after WhatsApp forwarding) plus a binary WhatsApp marker.
    raw = _encode_jpeg(image, exif=None, quality=84) + b"WhatsApp"
    payload: dict[str, object] = {
        "extraction": {
            "document_type": "medical_prescription",
            "vendor_name": "CityCare Pharmacy",
            "holder_name": "Nima Rezaei",
            "national_id_raw": "0499370899",
            "invoice_number": "RX-2026-071",
            "issue_date_raw": "2026-12-12",
            "items": [
                {
                    "description": "Amoxicillin 500mg",
                    "quantity": "2",
                    "unit_price": "150000",
                    "line_total": "300000",
                    "insurance_share": "200000",
                    "patient_share": "100000",
                },
                {
                    "description": "Ibuprofen 400mg",
                    "quantity": "1",
                    "unit_price": "200000",
                    "line_total": "200000",
                    "insurance_share": "120000",
                    "patient_share": "80000",
                },
            ],
            "subtotal": "500000",
            "discount": None,
            "tax_and_fees": "20000",
            "insurance_share": "320000",
            "patient_copay": "180000",
            "non_covered_total": None,
            "payable_total": "250000",
            "declared_total": "250000",
            "stamps": [],
            "handwritten": False,
        },
    }
    return raw, payload


# ---------------------------------------------------------------------------
# Sample 8: non-financial medical certificate with a name-font anomaly
# ---------------------------------------------------------------------------


def _sample_medical_certificate_font_mismatch() -> tuple[bytes, dict[str, object]]:
    image = Image.new("RGB", (900, 1200), (250, 250, 248))
    draw = ImageDraw.Draw(image)
    title_fa = _font(34, bold=True)
    body = _font(22)
    bold = _font(22, bold=True)
    small = _font(19)
    number = _font(20, english=True)
    # Deliberately different typeface/size for the patient name.
    name_font = _font(30, english=True, bold=True)

    draw.rectangle([20, 20, 879, 1179], outline=(45, 65, 55), width=3)
    draw.rectangle([20, 20, 879, 115], fill=(226, 238, 230))
    _draw_fa(draw, 850, 34, "گواهی پزشکی", title_fa, (25, 55, 40))
    _draw_ltr(draw, 45, 55, "MEDICAL CERTIFICATE", _font(19, english=True, bold=True))

    _draw_fa(draw, 850, 150, "دکتر سارا محمدی", bold)
    _draw_ltr(draw, 45, 152, "Cert: MC-1405-118", number)
    _draw_fa(draw, 850, 190, "تاریخ:", body)
    _draw_ltr(draw, 730, 190, SAMPLE_DATE, number)
    draw.line([(40, 235), (860, 235)], fill=(70, 70, 70), width=2)

    _draw_fa(draw, 850, 275, "نام بیمار:", bold)
    _draw_ltr(draw, 560, 272, "Maryam Rezaei", name_font, (35, 35, 35))
    _draw_fa(draw, 850, 340, "کد ملی: 0499370899", body)
    _draw_fa(draw, 850, 405, "تشخیص: بهبودی کامل پس از درمان سرپایی", body)
    _draw_fa(draw, 850, 470, "توضیحات: بیمار در تاریخ ذکرشده ویزیت و درمان شد.", small)
    draw.line([(40, 560), (860, 560)], fill=(190, 190, 190), width=1)
    _draw_fa(draw, 850, 600, "اینجانب صحت مطالب فوق را تأیید می‌کنم.", body)
    _draw_fa(draw, 850, 760, "نام و امضای پزشک:", bold)
    _draw_fa(draw, 850, 810, "دکتر سارا محمدی", body)
    draw.ellipse([560, 930, 840, 1080], outline=(45, 95, 70), width=4)
    _draw_fa(draw, 800, 985, "مهر پزشک", _font(21), (40, 90, 65))

    payload: dict[str, object] = {
        "extraction": {
            "document_type": "medical_certificate",
            "vendor_name": "دکتر سارا محمدی",
            "holder_name": "Maryam Rezaei",
            "national_id_raw": "0499370899",
            "invoice_number": "MC-1405-118",
            "issue_date_raw": SAMPLE_DATE,
            "items": [],
            "subtotal": None,
            "discount": None,
            "tax_and_fees": None,
            "insurance_share": None,
            "patient_copay": None,
            "non_covered_total": None,
            "payable_total": None,
            "declared_total": None,
            "stamps": ["مهر پزشک"],
            "handwritten": False,
        },
    }
    return _encode_jpeg(image, exif=_clean_camera_exif(), quality=92), payload


_BUILDERS = (
    ("01_pharmacy_clean.jpg", _sample_pharmacy_clean),
    ("02_auto_repair_edited_exif.jpg", _sample_auto_repair_edited),
    ("03_hospital_paint_erased.jpg", _sample_hospital_paint_erased),
    ("04_police_report.jpg", _sample_police_report),
    ("05_english_general_invoice_clean.jpg", _sample_english_general_invoice_clean),
    ("06_english_invoice_roles_swapped.jpg", _sample_english_invoice_roles_swapped),
    ("07_whatsapp_pharmacy_digit_tamper.jpg", _sample_whatsapp_digit_tamper),
    ("08_medical_certificate_font_mismatch.jpg", _sample_medical_certificate_font_mismatch),
)

_REVIEW_CASES: dict[str, dict[str, object]] = {
    "01_pharmacy_clean.jpg": {
        "assessment": "NO_SIGNIFICANT_SIGNAL",
        "summary_fa": (
            "نسخهٔ داروخانه با اقلام چاپی، مهر سازمان بیمه و جمع‌های منظم دیده می‌شود؛ "
            "در بررسی بصری و شواهد مالی نشانهٔ قابل توجهی مشاهده نشد."
        ),
        "public_action": "NO_SIGNIFICANT_SIGNAL",
        "priority": "LOW",
        "use_strong_ids": True,
    },
    "02_auto_repair_edited_exif.jpg": {
        "assessment": "HIGH_SUSPICION",
        "summary_fa": (
            "فاکتور تعمیرگاه با نشانهٔ ویرایشگر در متادیتا و ناسازگاری جمع ردیف اجرت "
            "دیده می‌شود؛ دو شاهد مستقل (متادیتا و ممیزی مالی) شک قوی ایجاد می‌کنند."
        ),
        "public_action": "UNDER_REVIEW",
        "priority": "HIGH",
        "use_strong_ids": True,
    },
    "03_hospital_paint_erased.jpg": {
        "assessment": "HIGH_SUSPICION",
        "summary_fa": (
            "صورت‌حساب بیمارستان با مهر رسمی دیده می‌شود، اما لکهٔ سفید پاک‌کن روی رقم "
            "مبلغ قابل پرداخت و ناسازگاری مالی با ناحیهٔ مشکوک پیکسلی هم‌راستاست."
        ),
        "public_action": "UNDER_REVIEW",
        "priority": "HIGH",
        "use_strong_ids": True,
    },
    "04_police_report.jpg": {
        "assessment": "SUSPICIOUS",
        "summary_fa": (
            "برگهٔ گزارش حادثهٔ پلیس با مهر رسمی دیده می‌شود و جدول مالی ندارد؛ "
            "سند غیرمالی برای بررسی انسانی ثبت می‌شود."
        ),
        "public_action": "UNDER_REVIEW",
        "priority": "MEDIUM",
        "evidence_codes": ["L4_NON_FINANCIAL_DOCUMENT"],
    },
    "05_english_general_invoice_clean.jpg": {
        "assessment": "NO_SIGNIFICANT_SIGNAL",
        "summary_fa": (
            "فاکتور عمومی انگلیسی با اقلام، مالیات و سهم‌های بیمه‌گر و بیمار دیده می‌شود؛ "
            "در بررسی بصری و شواهد مالی ناهنجاری قابل توجهی مشاهده نشد."
        ),
        "public_action": "NO_SIGNIFICANT_SIGNAL",
        "priority": "LOW",
        "use_strong_ids": True,
    },
    "06_english_invoice_roles_swapped.jpg": {
        "assessment": "SUSPICIOUS",
        "summary_fa": (
            "فاکتور عمومی انگلیسی با مهر آزمایشگاه دیده می‌شود؛ نقش‌های سهم بیمه‌گر و سهم "
            "بیمار در استخراج مبهم یا جابه‌جاست و نیازمند بررسی انسانی است."
        ),
        "public_action": "UNDER_REVIEW",
        "priority": "MEDIUM",
        "use_strong_ids": True,
    },
    "07_whatsapp_pharmacy_digit_tamper.jpg": {
        "assessment": "SUSPICIOUS",
        "summary_fa": (
            "رسید داروخانه با مهر و اقلام دیده می‌شود و رقم مبلغ قابل پرداخت با بقیهٔ "
            "ارقام تفاوت ظاهری دارد؛ ناسازگاری مالی نیز با آن هم‌راستاست."
        ),
        "public_action": "UNDER_REVIEW",
        "priority": "MEDIUM",
        "use_strong_ids": True,
    },
    "08_medical_certificate_font_mismatch.jpg": {
        "assessment": "SUSPICIOUS",
        "summary_fa": (
            "گواهی پزشکی با مهر پزشک دیده می‌شود؛ نام بیمار با فونت و اندازه‌ای متفاوت "
            "از بقیهٔ متن درج شده است و سند غیرمالی نیازمند بررسی انسانی است."
        ),
        "public_action": "UNDER_REVIEW",
        "priority": "MEDIUM",
        "evidence_codes": ["L4_NON_FINANCIAL_DOCUMENT"],
    },
}


def _mock_a_payload(extraction: dict[str, object]) -> dict[str, object]:
    metadata: dict[str, object] = {}
    for field_name in _IMPORTANT_FIELDS:
        value = extraction.get(field_name)
        value_text = None if value is None else str(value)
        metadata[field_name] = {
            "value_raw": value_text,
            "value_normalized": value_text,
            "bbox_normalized": None,
            "read_status": "READABLE" if value is not None else "MISSING",
            "lineage_id": "vlm-a-extraction",
        }
    return {"extraction": extraction, "field_metadata": metadata}


def _review_evidence_ids(
    package: object, config: dict[str, object]
) -> list[str]:
    from fraudguard.policy import _strong_evidence_groups
    from fraudguard.schemas import CheckStatus

    if config.get("use_strong_ids"):
        groups = _strong_evidence_groups(package)  # type: ignore[arg-type]
        return [ids[0] for ids in groups.values()]
    wanted = [str(code) for code in config.get("evidence_codes", [])]  # type: ignore[union-attr]
    found: list[str] = []
    checks = {
        check.check_name
        for check in package.audit_checks  # type: ignore[attr-defined]
        if check.status is CheckStatus.FOUND
    }
    for item in package.classical_evidence:  # type: ignore[attr-defined]
        if item.code in wanted and item.evidence_id not in found:
            found.append(item.evidence_id)
    for code in wanted:
        if code in checks and code not in found:
            found.append(code)
    return found


def _write_vlm_b_sidecar(
    output_dir: Path, image_bytes: bytes, filename: str
) -> Path:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from fraudguard.config import Settings
    from fraudguard.pipeline import run_analysis
    from fraudguard.schemas import AnalysisRequest
    from fraudguard.vlm.review_input import stable_review_key

    config = _REVIEW_CASES[filename]
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            _env_file=None,
            vlm_mock_mode=True,
            vlm_mock_sidecar_dir=output_dir,
            vlm_review_enabled=False,
            artifacts_dir=Path(tmp) / "artifacts",
            archive_path=Path(tmp) / "archive.json",
            doctamper_enabled=False,
        )
        report = run_analysis(
            AnalysisRequest(file_bytes=image_bytes),
            settings=settings,
            run_id="generate-sample",
            today=_SAMPLE_TODAY,
        )
        package = report.evidence_package
        if package is None:
            raise RuntimeError("generated sample analysis produced no evidence package")
        key = stable_review_key(package)
        payload: dict[str, object] = {
            "assessment": config["assessment"],
            "summary_fa": config["summary_fa"],
            "key_evidence_ids": _review_evidence_ids(package, config),
            "conflicts": [],
            "missing_evidence": [],
            "recommended_public_action": config["public_action"],
            "recommended_internal_priority": config["priority"],
        }
    sidecar_path = output_dir / f"{key}.vlm-b.mock.json"
    sidecar_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return sidecar_path


def generate_samples(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    for pattern in ("*.vlm-a.mock.json", "*.vlm-b.mock.json", "*.mock.json"):
        for stale in output_dir.glob(pattern):
            stale.unlink()
    generated: list[Path] = []
    for filename, builder in _BUILDERS:
        image_bytes, payload = builder()
        image_path = output_dir / filename
        image_path.write_bytes(image_bytes)
        digest = hashlib.sha256(image_bytes).hexdigest()
        a_sidecar = output_dir / f"{digest}.vlm-a.mock.json"
        extraction = payload["extraction"]
        assert isinstance(extraction, dict)
        a_sidecar.write_text(
            json.dumps(
                _mock_a_payload(extraction), ensure_ascii=False, indent=2
            )
            + "\n",
            encoding="utf-8",
        )
        generated.extend([image_path, a_sidecar])
    for filename, _builder in _BUILDERS:
        image_bytes = (output_dir / filename).read_bytes()
        generated.append(_write_vlm_b_sidecar(output_dir, image_bytes, filename))
    return generated


def main() -> None:
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT_DIR
    for path in generate_samples(output_dir):
        print(path.as_posix())


if __name__ == "__main__":
    main()
