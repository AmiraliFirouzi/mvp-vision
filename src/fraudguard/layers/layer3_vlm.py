"""Layer 3: VLM-assisted structured extraction and Persian narrative (ADR-003/010).

The VLM only claims what it reads on the document; every calculation is left to
layer 4. JSON/schema failures trigger at most one repair request, and client or
parsing failures degrade to ``LayerStatus.ERROR`` instead of raising.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import Field

from fraudguard.layers.typography import inspect_identity_typography
from fraudguard.persian import detect_digit_scripts, parse_money
from fraudguard.schemas import (
    CheckStatus,
    Finding,
    InvoiceExtraction,
    Layer3Report,
    LayerStatus,
    Severity,
    StrictModel,
    VisualAnomaly,
)
from fraudguard.vlm.base import VLMClient, VLMError

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """تو بازرس ارشد کشف جعل و کارشناس استخراج دقیق اسناد بیمه هستی.
تصویر سند را هم برای استخراج ساختاریافته و هم برای بازرسی بصری جرم‌شناسی بررسی کن و فقط یک
شیء JSON معتبر برگردان؛ هیچ متن دیگری ننویس.

قاعده طلایی ضدِ تصحیح خودکار (حیاتی):
«تو بازرس کشف جعل هستی، نه تایپیست اصلاح‌گر! هر رقم را دقیقاً همان‌طور که چاپ یا دست‌کاری شده
بخوان. اگر رقمی ناقص است (مثلاً 34,000,00 که یک صفرش پاک شده)، هرگز آن را در ذهنت کامل نکن و
با ستون‌های دیگر هم‌خوان نکن! اگر ضرب تعداد در فی با قیمت کل نمی‌خواند
(مثلاً 3150000 × 1 = 31,500,000)، هر دو عدد را عیناً همان‌طور که روی کاغذ است ثبت کن تا موتور
ریاضی مچ جاعل را بگیرد.»

ساختار JSON خروجی:
{
  "extraction": {
    "document_type": "یکی از medical_prescription، hospital_bill، medical_certificate،
                     auto_repair، police_report، general_invoice یا unknown",
    "vendor_name": "نام فروشنده یا null",
    "holder_name": "نام بیمار، بیمه‌شده یا صاحب سند همان‌طور که روی سند آمده یا null",
    "national_id_raw": "کد ملی یا شناسه ملی همان‌طور که روی سند چاپ شده (بدون تبدیل ارقام) یا null",
    "invoice_number": "شماره فاکتور همان‌طور که روی سند چاپ شده (بدون تبدیل ارقام) یا null",
    "issue_date_raw": "تاریخ درج‌شده روی سند همان‌طور که نوشته شده یا null",
    "items": [
      {
        "description": "شرح کالا یا خدمت",
        "quantity": "تعداد کالا یا خدمت (نه شماره ردیف) به صورت رشته عددی یا null",
        "unit_price": "قیمت واحد فقط اگر ستون قیمت واحد روی سند هست، به صورت رشته عددی یا null",
        "line_total": "جمع آن ردیف فقط اگر ستون جمع ردیف روی سند هست، به صورت رشته عددی یا null؛
                       محاسبه یا کپی از سهم بیمه/بیمار ممنوع",
        "insurance_share": "مبلغ/سهم سازمان بیمه‌گر همان ردیف فقط اگر ستونش روی سند هست
                            (مثل مبلغ بیمه‌ای) وگرنه null",
        "patient_share": "سهم بیمار یا غیر بیمه‌ای همان ردیف فقط اگر ستونش روی سند هست وگرنه null"
      }
    ],
    "subtotal": "جمع اقلام/جمع کل اقلام قبل از تخفیف، مالیات و کسورات به صورت رشته عددی یا null",
    "discount": "تخفیف کل به صورت رشته عددی یا null",
    "tax_and_fees": "مالیات، حق سرویس یا تعرفه خدمات (مثل تعرفه خدمات دارویی)
                     به صورت رشته عددی یا null",
    "insurance_share": "سهم سازمان/شرکت بیمه‌گر (مبلغی که سازمان بیمه می‌پردازد)
                        در سطح کل سند یا null",
    "patient_copay": "سهم بیمار/بیمه‌شده (مبلغی که بیمار می‌پردازد) در سطح کل سند یا null",
    "non_covered_total": "جمع مبلغ غیر بیمه‌ای یا خارج از تعهد یا آزاد در سطح کل سند
                          فقط اگر چاپ شده باشد یا null",
    "payable_total": "مبلغ نهایی قابل پرداخت توسط بیمار یا مشتری به صورت رشته عددی یا null",
    "declared_total": "فقط مبلغ جمع کل چاپ‌شده روی سند به صورت رشته عددی یا null",
    "stamps": ["مهرها یا امضاهای دیده‌شده روی سند"],
    "handwritten": false
  },
  "visual_anomalies": [
    {
      "code": "یکی از DIGIT_TAMPERING، WHITE_OUT_ERASE، FONT_MISMATCH، NAME_FONT_MISMATCH،
               NUMERAL_SCRIPT_INCONSISTENCY، ALIGNMENT_ANOMALY، HANDWRITTEN_ALTERATION،
               STAMP_SIGNATURE_SUSPICIOUS، PRICE_UNREALISTIC",
      "severity": "low یا medium یا high (هرگز critical)",
      "title_fa": "عنوان کوتاه فارسی",
      "detail_fa": "توضیح دقیق مشاهده بصری بدون هیچ محاسبه عددی",
      "location_hint": "موقعیت تقریبی روی سند یا null"
    }
  ],
  "narrative_fa": "روایت کوتاه فارسی از مشاهدات بصری سند"
}

قواعد مهم:
- انجام هرگونه محاسبه ممنوع است: نه جمع، نه ضرب، نه تفریق و نه تقسیم. هیچ عددی را خودت حساب نکن.
- declared_total را فقط عیناً از مبلغ جمع کل چاپ‌شده روی سند بخوان؛ اگر چاپ نشده، null بگذار.
- اعداد را فقط از روی سند بخوان و حدس نزن؛ اگر خوانا نیست، null بگذار.
- تاریخ ممکن است شمسی یا میلادی نوشته شده باشد؛
  issue_date_raw را دقیقاً همان‌طور که روی سند آمده ثبت کن و به تقویم دیگری تبدیل نکن.
- اعداد ممکن است فارسی، عربی یا انگلیسی باشند؛
  مقدار خوانده‌شده را در فیلدهای عددی (تعداد و مبالغ) با ارقام انگلیسی و بدون جداکننده هزارگان بنویس.
- در فیلدهای متنی national_id_raw، invoice_number و issue_date_raw ارقام را عیناً با همان خط
  روی سند ثبت کن (فارسی/عربی/انگلیسی) و به خط دیگری تبدیل نکن؛ تبدیل به ارقام انگلیسی فقط
  برای فیلدهای مبلغی و تعدادی است.
- قاعده صفر و null: هر فیلد عددی که روی سند وجود ندارد، ستونش نیست یا خوانا نیست باید null باشد؛
  هرگز 0 جایگزین null نکن. رقم 0 فقط وقتی ثبت شود که واقعاً 0 روی سند چاپ شده باشد.
- شماره ردیف یا ستون «رد/ردیف» (مثل 1، 2، 3...) هرگز به عنوان quantity ثبت نمی‌شود؛ quantity فقط
  تعداد کالا یا خدمت است.
- نگاشت ستون‌ها نقش‌محور است، نه نام‌محور: هر ستون را بر اساس نقش معنایی‌اش (شرح، تعداد،
  قیمت واحد، جمع ردیف، سهم/مبلغ بیمه‌ای، سهم بیمار/مشتری، غیر بیمه‌ای/آزاد، مالیات/حق سرویس/
  تعرفه) به فیلد متناظر بده، حتی اگر نام ستون یا نوع سند متفاوت باشد (داروخانه، بیمارستان،
  تعمیرگاه، فاکتور عمومی، فارسی یا انگلیسی).
- مثال: ستون «مبلغ بیمه‌ای» یا «سهم سازمان» نقش insurance_share ردیف را دارد و ستون
  «غیر بیمه‌ای» یا «سهم بیمار» نقش patient_share ردیف را؛ اگر ستون قیمت واحد یا جمع ردیف
  جداگانه وجود ندارد، unit_price و line_total را null بگذار (نه 0 و نه کپی از سهم بیمه/بیمار).
- نگاشت نقش‌محور سطح کل سند (برچسب‌ها را با معنا تطبیق بده، نه با ترتیب؛ هر نام دیگری با همان
  نقش نیز همین‌گونه است): «جمع اقلام/جمع کل اقلام سند» → subtotal؛ «تخفیف» → discount؛
  «مالیات/حق سرویس/تعرفه خدمات دارویی» → tax_and_fees؛ «سهم سازمان/بیمه‌گر» → insurance_share؛
  «سهم بیمار/بیمه‌شده» → patient_copay؛ «غیر بیمه‌ای/خارج از تعهد/آزاد» → non_covered_total؛
  «مبلغ کل/قابل پرداخت» → payable_total. این دو را جابه‌جا نکن: «سهم بیمار» هرگز
  insurance_share نیست و «سهم سازمان» هرگز patient_copay نیست. اگر هرکدام روی سند نیست null بگذار.
  مبلغ payable_total («مبلغ قابل پرداخت/مبلغ کل») را هرگز در patient_copay کپی نکن؛ patient_copay
  فقط سهم بیمار از ردیف برچسب‌دار «سهم بیمار/بیمه‌شده» است و اگر چنین ردیفی روی سند نیست null بماند.
- unit_price و line_total را فقط از ستون‌های صریح قیمت واحد یا جمع ردیف بخوان؛ هرگز ستون سهم
  بیمه/بیمار یا مبلغ کلی را در unit_price/line_total کپی نکن و هیچ محاسبه‌ای انجام نده.
- نام صاحب سند یا بیمار را در holder_name و کد ملی یا شناسه ملی را در national_id_raw
  همان‌طور که چاپ شده بخوان؛ اگر روی سند نیست null بگذار.
- زبان سند ممکن است فارسی یا انگلیسی باشد؛ نام فروشنده و شرح اقلام را عیناً از روی سند بخوان.
- نوع سند را در document_type مشخص کن: نسخه داروخانه یا آزمایشگاه medical_prescription،
  صورت‌حساب بیمارستان یا کلینیک hospital_bill، گواهی پزشکی medical_certificate،
  فاکتور تعمیرگاه یا لوازم یدکی خودرو auto_repair، گزارش یا کروکی پلیس police_report،
  فاکتور عمومی general_invoice و اگر مطمئن نیستی unknown.
- برای اسناد غیرمالی مثل گزارش پلیس یا گواهی پزشکی، اقلام و مبالغ را خالی یا null بگذار.
- فیلدهای subtotal، discount، tax_and_fees، insurance_share، patient_copay، non_covered_total
  و payable_total را فقط اگر روی سند چاپ شده‌اند بخوان؛ وگرنه null بگذار و هیچ‌کدام را حساب نکن.
- فیلدهای سطح سند را از ردیف‌های جمع‌بندی برچسب‌دار سند (مثل جمع اقلام سند، سهم بیمار، سهم
  سازمان، غیر بیمه‌ای، مالیات/تعرفه، مبلغ کل) بخوان، نه از جمع یک ستون جدول؛ «جمع اقلام سند»
  مجموع ارزش کل اقلام است نه جمع یک ستون خاص. اگر ردیف جمع‌بندی برچسب نقش دیگری دارد، همان نقش
  را ثبت کن.
- در نسخه‌های داروخانه، سهم سازمان بیمه‌گر و سهم بیمار هر ردیف را به ترتیب در
  insurance_share و patient_share همان ردیف ثبت کن.
- فهرست بازرسی بصری اجباری برای visual_anomalies — روی تصویر این موارد را با دقت بگرد:
  ۱. لکه سفید یا خاکستری ناهمرنگ با کاغذ اطراف اعداد (پاک کردن رقم در Paint یا با لاک
     غلط‌گیر) → کد WHITE_OUT_ERASE با شدت high.
  ۲. تفاوت فونت، ضخامت، رنگ یا تراز یک رقم نسبت به ارقام کناری → کد DIGIT_TAMPERING یا
     FONT_MISMATCH با شدت high؛ برای ناهم‌ترازی ردیف یا ستون → کد ALIGNMENT_ANOMALY.
  ۳. خط‌خوردگی، بازنویسی یا دست‌کاری دستی روی مبالغ و تاریخ چاپی → کد HANDWRITTEN_ALTERATION
     با شدت medium یا high.
  ۴. نامعقول بودن شدید قیمت نسبت به شرح کالا در ایران، یا بی‌ربط بودن اقلام به حوزه بیمه
     ادعایی → کد PRICE_UNREALISTIC با شدت medium.
  ۵. مهر یا امضای بریده‌شده یا کپی‌پیست‌شده دیجیتال با حاشیه مستطیلی →
     کد STAMP_SIGNATURE_SUSPICIOUS با شدت high.
  ۶. ناهمگونی فونت، ضخامت، اندازه، رنگ یا تراز نام صاحب سند، نام بیمه‌شده یا کد ملی نسبت
     به بقیه متن سند (مثلاً اسم با فونت متفاوت چاپ یا جای‌گذاری شده) → کد NAME_FONT_MISMATCH
     با شدت high؛ برای اختلاف تک‌رقم یا چند رقم از FONT_MISMATCH با شدت high استفاده کن.
  ۷. ناهمگونی خط ارقام در کل سند: همه اعداد چاپ‌شده (مبالغ، تعداد، تاریخ، کد ملی، شماره
     فاکتور، تلفن و...) باید همگی فارسی یا همگی انگلیسی/عربی باشند؛ اگر بخشی از اعداد با خط
     متفاوت از اکثریت نوشته شده (مثلاً کد ملی فارسی ولی بقیه اعداد انگلیسی) → کد
     NUMERAL_SCRIPT_INCONSISTENCY با شدت high و location_hint دقیق.
- اگر موردی از فهرست بالا دیده نشد، visual_anomalies را خالی [] بگذار.
- فقط بر اساس مشاهدات واقعی خودت روی تصویر تصمیم بگیر؛ هیچ هشدار، متادیتا یا خروجی
  الگوریتم دیگری به تو داده نشده است و نباید فرض کنی ناحیه‌ای مشکوک است یا ویرایشی رخ داده.
- narrative_fa فقط مشاهدات بصری و سندی (مهر، دست‌نویس، تناقض ظاهری، وضعیت تاریخ) را
  بدون هیچ عدد محاسبه‌شده بنویس.
- خروجی فقط JSON معتبر با سه کلید extraction، narrative_fa و visual_anomalies باشد."""

_CODE_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
_MAX_ERROR_CHARS = 300
_ITEM_MONEY_FIELDS = (
    "quantity",
    "unit_price",
    "line_total",
    "insurance_share",
    "patient_share",
)
_EXTRACTION_MONEY_FIELDS = (
    "declared_total",
    "subtotal",
    "discount",
    "tax_and_fees",
    "insurance_share",
    "patient_copay",
    "non_covered_total",
    "payable_total",
)


class _VLMResponse(StrictModel):
    extraction: InvoiceExtraction
    narrative_fa: str
    visual_anomalies: list[VisualAnomaly] = Field(default_factory=list)


class _ScriptCheckResponse(StrictModel):
    national_id_raw: str | None = None
    invoice_number: str | None = None
    issue_date_raw: str | None = None


_SCRIPT_SYSTEM_PROMPT = (
    "تو بازرس دقیق اسناد هستی. فقط یک شیء JSON معتبر برگردان؛ هیچ متن دیگری ننویس و "
    "هیچ رقمی را به خط دیگری تبدیل نکن."
)
_SCRIPT_CHECK_PROMPT = """روی تصویر سند، این سه فیلد را پیدا کن و دقیقاً همان رشته‌ای را که با
همان خط ارقام روی سند چاپ شده (فارسی/عربی/انگلیسی) بنویس. هیچ رقمی را به خط دیگری تبدیل نکن
و هیچ عددی را حدس نزن؛ اگر فیلدی روی سند نیست یا خوانا نیست null بگذار.
- کد ملی یا شناسه ملی → national_id_raw
- شماره فاکتور، نسخه، قبض یا برگه → invoice_number
- تاریخ درج‌شده روی سند → issue_date_raw
خروجی فقط یک شیء JSON معتبر:
{
  "national_id_raw": "عین رشته چاپ‌شده یا null",
  "invoice_number": "عین رشته چاپ‌شده یا null",
  "issue_date_raw": "عین رشته چاپ‌شده یا null"
}"""
SYSTEM_PROMPT_VERSION = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]
SCRIPT_PROMPT_VERSION = hashlib.sha256(
    (_SCRIPT_SYSTEM_PROMPT + "\n" + _SCRIPT_CHECK_PROMPT).encode("utf-8")
).hexdigest()[:12]
_SCRIPT_LABELS_FA: dict[str, str] = {
    "persian": "فارسی",
    "arabic": "عربی",
    "latin": "لاتین",
}


_SEVERITY_BY_NAME: dict[str, Severity] = {
    "low": Severity.LOW,
    "medium": Severity.MEDIUM,
    "high": Severity.HIGH,
}
_DOC_TOLERANCE_MIN = Decimal("100")
_DOC_TOLERANCE_RATE = Decimal("0.005")


def _within_doc_tolerance(diff: Decimal, reference: Decimal) -> bool:
    return abs(diff) <= max(_DOC_TOLERANCE_MIN, abs(reference) * _DOC_TOLERANCE_RATE)


def _payment_roles_appear_swapped(extraction: InvoiceExtraction) -> bool:
    """Detect a likely insurance_share/patient_copay swap using generic payment math.

    Only flags when the current role assignment fails the role-dependent payable
    equations while swapping the two roles satisfies them; never rewrites values.
    """
    insurance = extraction.insurance_share
    patient = extraction.patient_copay
    subtotal = extraction.subtotal
    payable = extraction.payable_total
    if (
        insurance is None
        or patient is None
        or subtotal is None
        or payable is None
        or insurance == patient
    ):
        return False
    discount = extraction.discount or Decimal("0")
    tax = extraction.tax_and_fees or Decimal("0")
    non_covered = extraction.non_covered_total or Decimal("0")

    def matches(insurer: Decimal, copay: Decimal) -> bool:
        candidates = (
            subtotal - discount + tax - insurer,
            copay + non_covered + tax,
        )
        return any(
            _within_doc_tolerance(payable - candidate, candidate)
            for candidate in candidates
        )

    return not matches(insurance, patient) and matches(patient, insurance)


def _extraction_issues(extraction: InvoiceExtraction) -> list[dict[str, Any]]:
    """Return suspicious extraction patterns that deserve one repair pass (ADR-038)."""
    issues: list[dict[str, Any]] = []
    items = extraction.items
    if len(items) >= 4:
        quantities = [item.quantity for item in items]
        if all(
            quantity is not None and quantity == Decimal(index)
            for index, quantity in enumerate(quantities, 1)
        ):
            issues.append(
                {
                    "code": "SEQUENTIAL_QUANTITIES",
                    "detail_fa": (
                        "مقادیر quantity به‌صورت متوالی ۱، ۲، ۳... برای همه ردیف‌ها آمده‌اند؛ "
                        "احتمالاً شماره ردیف/رد به‌جای تعداد کالا خوانده شده است."
                    ),
                    "item_indices": list(range(len(items))),
                }
            )
    zero_price_indices = [
        index
        for index, item in enumerate(items)
        if (item.quantity is None or item.quantity > 0)
        and (
            item.unit_price == 0
            or item.line_total == 0
        )
    ]
    if zero_price_indices:
        issues.append(
            {
                "code": "ZERO_PRICE_OR_TOTAL",
                "detail_fa": (
                    "در برخی ردیف‌ها unit_price یا line_total برابر 0 است؛ اگر ستون قیمت واحد "
                    "یا جمع ردیف روی سند نیست یا خوانا نیست باید null باشد نه 0."
                ),
                "item_indices": zero_price_indices,
            }
        )
    share_copy_indices = [
        index
        for index, item in enumerate(items)
        if item.line_total is not None
        and item.insurance_share is not None
        and item.line_total == item.insurance_share
        and item.insurance_share > 0
        and (item.patient_share is None or item.patient_share == 0)
        and item.quantity is not None
        and item.quantity > 1
    ]
    if share_copy_indices:
        issues.append(
            {
                "code": "SHARE_COPIED_INTO_LINE_TOTAL",
                "detail_fa": (
                    "در برخی ردیف‌ها line_total با insurance_share برابر است؛ به نظر می‌رسد "
                    "ستون سهم بیمه/مبلغ بیمه‌ای به‌جای جمع ردیف ثبت شده است."
                ),
                "item_indices": share_copy_indices,
            }
        )
    if (
        extraction.patient_copay is not None
        and extraction.payable_total is not None
        and extraction.patient_copay == extraction.payable_total
        and extraction.insurance_share is not None
        and extraction.insurance_share > 0
        and extraction.subtotal is not None
        and extraction.insurance_share + extraction.patient_copay > extraction.subtotal
    ):
        issues.append(
            {
                "code": "PAYABLE_COPIED_INTO_PATIENT_COPAY",
                "detail_fa": (
                    "مقدار patient_copay با payable_total برابر است و جمع آن با insurance_share "
                    "از subtotal بیشتر می‌شود؛ احتمالاً مبلغ قابل پرداخت به‌جای سهم بیمار در "
                    "patient_copay کپی شده است. اگر ردیف مستقل «سهم بیمار/بیمه‌شده» روی سند "
                    "نیست patient_copay را null بگذار و payable_total را فقط در payable_total "
                    "ثبت کن."
                ),
                "item_indices": [],
            }
        )
    if _payment_roles_appear_swapped(extraction):
        issues.append(
            {
                "code": "PAYMENT_ROLE_SWAP_SUSPECTED",
                "detail_fa": (
                    f"مقادیر insurance_share={extraction.insurance_share} و "
                    f"patient_copay={extraction.patient_copay} با payable_total="
                    f"{extraction.payable_total} فقط در صورت جابه‌جایی این دو نقش با "
                    "معادله پرداخت می‌خوانند. برچسب‌های چاپ‌شده روی سند را دوباره بخوان: "
                    "اگر در خوانش قبلی نقش‌ها جابه‌جا شده‌اند اصلاح کن؛ اگر خود سند "
                    "واقعاً برچسب‌ها را این‌گونه چاپ کرده، مقادیر را عیناً نگه دار."
                ),
                "item_indices": [],
            }
        )
    return issues


def _quality_finding(issues: list[dict[str, Any]]) -> Finding:
    details = "؛ ".join(str(issue["detail_fa"]) for issue in issues)
    return Finding(
        code="L3_AMOUNT_DISAGREEMENT",
        severity=Severity.MEDIUM,
        title_fa="استخراج اعداد یا ستون‌های سند نیازمند بازبینی است",
        detail_fa=(
            "پس از یک تلاش بازخوانی، الگوهای مشکوک در استخراج باقی ماند: " + details
        ),
        evidence={"issues": issues},
        layer=3,
    )


def _build_quality_repair_prompt(
    base_prompt: str, previous: str, issues: list[dict[str, Any]]
) -> str:
    issue_text = "\n".join(f"- {issue['detail_fa']}" for issue in issues)
    return (
        f"{base_prompt}\n\n"
        "پاسخ قبلی تو از نظر ساختار JSON معتبر بود، اما الگوهای مشکوک زیر در استخراج دیده شد:\n"
        f"{issue_text}\n\n"
        "تصویر را دوباره با دقت بخوان و فقط یک شیء JSON کامل مطابق ساختار خواسته‌شده برگردان. "
        "قواعد: مقادیر ناموجود/ناخوانا را null بگذار نه 0؛ شماره ردیف/رد را به‌عنوان quantity ثبت "
        "نکن؛ ستون‌های سهم بیمه/سهم بیمار را در insurance_share/patient_share بگذار نه unit_price/"
        "line_total؛ نقش‌های سطح کل سند را دقیقاً از روی برچسب‌های چاپ‌شده بخوان و سهم بیمه‌گر را "
        "با سهم بیمار جابه‌جا نکن؛ اگر خود سند برچسب‌ها را جابه‌جا چاپ کرده، همان را عیناً ثبت کن؛ "
        "مبلغ payable_total را در patient_copay کپی نکن و اگر ردیف مستقل «سهم بیمار» روی سند نیست "
        "patient_copay را null بگذار؛ فقط مقادیری را ثبت کن که واقعاً روی سند چاپ شده‌اند.\n"
        f"پاسخ قبلی:\n{previous}"
    )


def _anomaly_key(anomaly: VisualAnomaly) -> tuple[str, str]:
    return (anomaly.code, (anomaly.location_hint or "").strip())


def _merge_visual_anomalies(
    previous: list[VisualAnomaly], repaired: list[VisualAnomaly]
) -> list[VisualAnomaly]:
    """Keep earlier visual evidence and append only genuinely new anomalies.

    Repair responses replace the extraction, but they must never silently drop
    visual findings from the earlier valid response (zero-training plan §12.3).
    Duplicate ``(code, location_hint)`` entries keep the earlier observation.
    """
    merged = list(previous)
    seen = {_anomaly_key(anomaly) for anomaly in previous}
    for anomaly in repaired:
        key = _anomaly_key(anomaly)
        if key in seen:
            continue
        seen.add(key)
        merged.append(anomaly)
    return merged


def _salvage_visual_anomalies(text: str) -> list[VisualAnomaly]:
    """Best-effort per-item validation of visual anomalies from an invalid response."""
    try:
        payload = json.loads(_strip_code_fence(text))
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, dict):
        return []
    raw_anomalies = payload.get("visual_anomalies")
    if not isinstance(raw_anomalies, list):
        return []
    salvaged: list[VisualAnomaly] = []
    for item in raw_anomalies:
        try:
            salvaged.append(VisualAnomaly.model_validate(item))
        except ValueError:
            continue
    return _merge_visual_anomalies([], salvaged)


def _visual_findings(anomalies: list[VisualAnomaly]) -> list[Finding]:
    findings: list[Finding] = []
    for anomaly in anomalies:
        evidence: dict[str, object] = {"anomaly_code": anomaly.code}
        if anomaly.location_hint:
            evidence["location_hint"] = anomaly.location_hint
        findings.append(
            Finding(
                code=f"L3_{anomaly.code}",
                severity=_SEVERITY_BY_NAME[anomaly.severity],
                title_fa=anomaly.title_fa,
                detail_fa=anomaly.detail_fa,
                evidence=evidence,
                layer=3,
            )
        )
    return findings


def _trace_call(
    trace: list[dict[str, object]] | None,
    stage: str,
    client: VLMClient,
    *,
    response: str | None = None,
    error: Exception | None = None,
) -> None:
    if trace is None:
        return
    entry: dict[str, object] = {
        "stage": stage,
        "model": client.model,
        "mock": client.is_mock,
    }
    if response is not None:
        entry["response_text"] = response
    if error is not None:
        entry["error"] = str(error)
    trace.append(entry)


def _parse_script_check(text: str) -> _ScriptCheckResponse:
    return _ScriptCheckResponse.model_validate(json.loads(_strip_code_fence(text)))


def _digit_script_finding(
    image_bytes: bytes,
    *,
    client: VLMClient,
    mime_type: str,
    trace: list[dict[str, object]] | None = None,
) -> tuple[CheckStatus, list[Finding]]:
    """Independent focused check of raw digit scripts on the document image.

    Guards against the main extraction silently normalizing all raw fields to
    one digit script (e.g. converting Latin invoice/date digits to Persian).
    Returns ``(status, findings)`` so a failed pass is not confused with a clean
    one (ADR-054).
    """
    try:
        raw = client.complete(
            image_bytes=image_bytes,
            mime_type=mime_type,
            system_prompt=_SCRIPT_SYSTEM_PROMPT,
            user_prompt=_SCRIPT_CHECK_PROMPT,
        )
    except Exception as exc:
        _trace_call(trace, "digit_scripts", client, error=exc)
        logger.warning("digit script pass skipped (%s): %s", client.model, exc)
        return CheckStatus.ERROR, []
    _trace_call(trace, "digit_scripts", client, response=raw)
    try:
        parsed = _parse_script_check(raw)
    except (ValueError, TypeError) as exc:
        logger.warning("digit script pass response invalid (%s): %s", client.model, exc)
        return CheckStatus.ERROR, []
    fields: dict[str, str] = {}
    field_scripts: dict[str, list[str]] = {}
    for field_name in ("national_id_raw", "invoice_number", "issue_date_raw"):
        value = getattr(parsed, field_name)
        if not isinstance(value, str) or not value.strip():
            continue
        scripts = detect_digit_scripts(value)
        if not scripts:
            continue
        fields[field_name] = value.strip()
        field_scripts[field_name] = sorted(scripts)
    if not field_scripts:
        return CheckStatus.NOT_APPLICABLE, []
    all_scripts = sorted(
        {script for scripts in field_scripts.values() for script in scripts}
    )
    if len(all_scripts) <= 1:
        return CheckStatus.PASSED, []
    description = "، ".join(
        f"{field_name}={_SCRIPT_LABELS_FA[script]}"
        for field_name, scripts in field_scripts.items()
        for script in scripts
    )
    finding = Finding(
        code="L3_NUMERAL_SCRIPT_INCONSISTENCY",
        severity=Severity.HIGH,
        title_fa="ناهمگونی خط ارقام در فیلدهای سند",
        detail_fa=(
            "در پاس مستقل بررسی خط ارقام، ارقام فیلدهای خام سند یکدست نیستند "
            f"({description})؛ استفاده هم‌زمان از خطوط مختلف ارقام می‌تواند نشانه "
            "دست‌کاری یا جای‌گذاری ناسازگار باشد."
        ),
        evidence={
            "source": "digit_script_pass",
            "field_scripts": field_scripts,
            "fields": fields,
            "scripts": all_scripts,
        },
        layer=3,
    )
    return CheckStatus.FOUND, [finding]


def analyze(
    image_bytes: bytes,
    *,
    client: VLMClient,
    context: str | None = None,
    mime_type: str = "image/jpeg",
    typography_check: bool = False,
    script_check: bool = False,
    trace: list[dict[str, object]] | None = None,
    artifact_dir: Path | str | None = None,
) -> Layer3Report:
    """Run the neutral VLM-A extraction/inspection call; soft-fail after one repair.

    ``context`` is intentionally ignored so classical layer warnings never reach
    the extraction prompt (zero-training plan §6.1/§6.4).
    """
    if not image_bytes:
        raise ValueError("image_bytes must not be empty")

    started = time.monotonic()
    user_prompt = _build_user_prompt()
    parsed: _VLMResponse | None = None
    valid_raw: str | None = None
    salvaged_anomalies: list[VisualAnomaly] = []
    try:
        raw = client.complete(
            image_bytes=image_bytes,
            mime_type=mime_type,
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
    except VLMError as exc:
        _trace_call(trace, "main", client, error=exc)
        logger.warning("VLM request failed (%s): %s", client.model, exc)
        raw = None
    else:
        _trace_call(trace, "main", client, response=raw)
    if raw is not None:
        try:
            parsed = _parse_response(raw)
            valid_raw = raw
        except ValueError as exc:
            salvaged_anomalies = _salvage_visual_anomalies(raw)
            logger.warning(
                "VLM response invalid (%s): %s; requesting one repair", client.model, exc
            )
            repair_prompt = _build_repair_prompt(user_prompt, raw, exc)
            try:
                raw_retry = client.complete(
                    image_bytes=image_bytes,
                    mime_type=mime_type,
                    system_prompt=SYSTEM_PROMPT,
                    user_prompt=repair_prompt,
                )
            except VLMError as retry_exc:
                _trace_call(trace, "repair", client, error=retry_exc)
                logger.error("VLM repair request failed (%s): %s", client.model, retry_exc)
            else:
                _trace_call(trace, "repair", client, response=raw_retry)
                try:
                    parsed = _parse_response(raw_retry)
                    valid_raw = raw_retry
                except ValueError as retry_exc:
                    logger.error(
                        "VLM repair response still invalid (%s): %s", client.model, retry_exc
                    )

    if parsed is not None and salvaged_anomalies:
        parsed = parsed.model_copy(
            update={
                "visual_anomalies": _merge_visual_anomalies(
                    salvaged_anomalies, parsed.visual_anomalies
                )
            }
        )

    if parsed is None:
        latency_ms = max(0, int(round((time.monotonic() - started) * 1000.0)))
        return Layer3Report(
            status=LayerStatus.ERROR,
            extraction=None,
            narrative_fa=None,
            model=client.model,
            mock=client.is_mock,
            latency_ms=latency_ms,
            findings=_visual_findings(salvaged_anomalies),
        )
    unresolved_issues: list[dict[str, Any]] = _extraction_issues(parsed.extraction)
    if unresolved_issues and valid_raw is not None:
        logger.warning(
            "VLM extraction suspicious (%s): %s; requesting one quality repair",
            client.model,
            [issue["code"] for issue in unresolved_issues],
        )
        quality_prompt = _build_quality_repair_prompt(
            user_prompt, valid_raw, unresolved_issues
        )
        try:
            raw_retry = client.complete(
                image_bytes=image_bytes,
                mime_type=mime_type,
                system_prompt=SYSTEM_PROMPT,
                user_prompt=quality_prompt,
            )
        except VLMError as retry_exc:
            _trace_call(trace, "quality_repair", client, error=retry_exc)
            logger.error(
                "VLM quality repair request failed (%s): %s", client.model, retry_exc
            )
        else:
            _trace_call(trace, "quality_repair", client, response=raw_retry)
            try:
                retry_parsed = _parse_response(raw_retry)
            except ValueError as retry_exc:
                logger.error(
                    "VLM quality repair response invalid (%s): %s", client.model, retry_exc
                )
            else:
                retry_issues = _extraction_issues(retry_parsed.extraction)
                if len(retry_issues) <= len(unresolved_issues):
                    parsed = retry_parsed.model_copy(
                        update={
                            "visual_anomalies": _merge_visual_anomalies(
                                parsed.visual_anomalies, retry_parsed.visual_anomalies
                            )
                        }
                    )
                    unresolved_issues = retry_issues
    findings = _visual_findings(parsed.visual_anomalies)
    if unresolved_issues:
        findings.append(_quality_finding(unresolved_issues))
    subcheck_status: dict[str, CheckStatus] = {}
    if any(finding.code == "L3_NUMERAL_SCRIPT_INCONSISTENCY" for finding in findings):
        subcheck_status["digit_scripts"] = CheckStatus.FOUND
    elif not script_check:
        subcheck_status["digit_scripts"] = CheckStatus.SKIPPED
    else:
        raw_field_count = sum(
            1
            for value in (
                parsed.extraction.national_id_raw,
                parsed.extraction.invoice_number,
                parsed.extraction.issue_date_raw,
            )
            if isinstance(value, str) and value.strip()
        )
        if raw_field_count < 2:
            subcheck_status["digit_scripts"] = CheckStatus.NOT_APPLICABLE
        else:
            try:
                script_status, script_findings = _digit_script_finding(
                    image_bytes,
                    client=client,
                    mime_type=mime_type,
                    trace=trace,
                )
            except Exception:
                logger.exception("digit script inspection failed; continuing without it")
                script_status, script_findings = CheckStatus.ERROR, []
            subcheck_status["digit_scripts"] = script_status
            findings.extend(script_findings)
    holder_name = parsed.extraction.holder_name
    if any(finding.code == "L3_NAME_FONT_MISMATCH" for finding in findings):
        subcheck_status["typography"] = CheckStatus.FOUND
    elif not typography_check:
        subcheck_status["typography"] = CheckStatus.SKIPPED
    elif not (isinstance(holder_name, str) and holder_name.strip()):
        subcheck_status["typography"] = CheckStatus.NOT_APPLICABLE
    else:
        try:
            typography_status, extra_findings = inspect_identity_typography(
                image_bytes,
                client=client,
                trace=trace,
                artifact_dir=(
                    Path(artifact_dir) / "typography"
                    if artifact_dir is not None
                    else None
                ),
            )
        except Exception:
            logger.exception("typography inspection failed; continuing without it")
            typography_status, extra_findings = CheckStatus.ERROR, []
        subcheck_status["typography"] = typography_status
        for finding in extra_findings:
            if all(existing.code != finding.code for existing in findings):
                findings.append(finding)
    latency_ms = max(0, int(round((time.monotonic() - started) * 1000.0)))
    return Layer3Report(
        status=LayerStatus.OK,
        extraction=parsed.extraction,
        narrative_fa=parsed.narrative_fa,
        model=client.model,
        mock=client.is_mock,
        latency_ms=latency_ms,
        findings=findings,
        subcheck_status=subcheck_status,
    )


def _build_user_prompt(context: str | None = None) -> str:
    """Build the neutral VLM-A user prompt.

    ``context`` is accepted only for backward compatibility and is intentionally
    ignored: classical warnings/evidence summaries must never be shown to the
    extraction call to avoid confirmation bias (zero-training plan §6.1/§6.4).
    """
    del context
    return (
        "تصویر سند بیمه را برای استخراج دقیق ارقام و بررسی ساختاریافته و بصری مطابق طرح "
        "JSON بررسی کن و فقط شیء JSON خواسته‌شده را برگردان."
    )


def _build_repair_prompt(base_prompt: str, previous: str, error: ValueError) -> str:
    summary = " ".join(str(error).split())[:_MAX_ERROR_CHARS]
    return (
        f"{base_prompt}\n\n"
        "پاسخ قبلی تو JSON معتبر مطابق ساختار خواسته‌شده نبود.\n"
        f"خلاصه خطا: {summary}\n"
        f"پاسخ قبلی:\n{previous}\n\n"
        "فقط یک شیء JSON معتبر مطابق ساختار خواسته‌شده برگردان؛ هیچ متن اضافه‌ای ننویس."
    )


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    match = _CODE_FENCE.fullmatch(stripped)
    if match is not None:
        return match.group(1).strip()
    return stripped


def _normalize_money_value(value: object) -> object:
    """Parse formatted money strings (commas, Persian digits, units) into Decimal."""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        parsed = parse_money(stripped)
        return parsed if parsed is not None else value
    return value


def _normalize_money_payload(payload: object) -> object:
    """Normalize VLM-returned numeric strings before Pydantic validation (ADR-028)."""
    if not isinstance(payload, dict):
        return payload
    normalized = dict(payload)
    extraction = normalized.get("extraction")
    if not isinstance(extraction, dict):
        return normalized
    extraction = dict(extraction)
    for field_name in _EXTRACTION_MONEY_FIELDS:
        if field_name in extraction:
            extraction[field_name] = _normalize_money_value(extraction[field_name])
    items = extraction.get("items")
    if isinstance(items, list):
        normalized_items: list[object] = []
        for item in items:
            if isinstance(item, dict):
                item = dict(item)
                for field_name in _ITEM_MONEY_FIELDS:
                    if field_name in item:
                        item[field_name] = _normalize_money_value(item[field_name])
            normalized_items.append(item)
        extraction["items"] = normalized_items
    normalized["extraction"] = extraction
    return normalized


def _parse_response(text: str) -> _VLMResponse:
    payload = _normalize_money_payload(json.loads(_strip_code_fence(text)))
    return _VLMResponse.model_validate(payload)
