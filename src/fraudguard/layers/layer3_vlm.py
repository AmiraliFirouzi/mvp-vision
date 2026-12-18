"""Layer 3: VLM-A extraction-only pass (updated zero-training plan §6.2).

VLM-A only extracts the structured claim fields and per-field read metadata
(``field_metadata``). Visual anomaly analysis, typography/font judgement,
stamp/signature interpretation and the analytical narrative belong to VLM-B.
Every calculation is left to layer 4; JSON/schema failures trigger at most one
repair request and client/parsing failures degrade to ``LayerStatus.ERROR``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from fraudguard.persian import parse_money
from fraudguard.schemas import (
    VLM_A_LINEAGE_ID,
    AuditCheck,
    CheckStatus,
    ExtractedField,
    Finding,
    InvoiceExtraction,
    Layer3Report,
    LayerStatus,
    ReadStatus,
    Severity,
    StrictModel,
)
from fraudguard.vlm.base import VLMClient, VLMError

logger = logging.getLogger(__name__)

SCHEMA_REPAIR_LINEAGE_ID = "vlm-a-schema-repair"
QUALITY_REPAIR_LINEAGE_ID = "vlm-a-quality-repair"
CROP_REREAD_LINEAGE_ID = "vlm-a-crop-reread"
REREAD_REASON_AMBIGUOUS = "ambiguous_read"
REREAD_REASON_UNREADABLE = "unreadable_read"
REREAD_REASON_CONTRADICTION = "financial_contradiction"
PII_REREAD_FIELDS = frozenset({"holder_name", "national_id_raw", "invoice_number"})
CROP_REREAD_PADDING_RATIO = 0.5
CROP_REREAD_MIN_PADDING = 32

SYSTEM_PROMPT = """تو فقط استخراج‌کنندهٔ دقیق اطلاعات اسناد بیمه هستی؛ نه بازرس جعل، نه تحلیل‌گر بصری
و نه تایپیست اصلاح‌گر. تصویر سند را فقط برای خواندن و استخراج ساختاریافتهٔ متن و ارقام بررسی کن
و فقط یک شیء JSON معتبر برگردان؛ هیچ متن دیگری ننویس. هیچ تحلیل جعل، روایت، تفسیر مهر/امضا یا
حکم بصری تولید نکن.

قاعده طلایی ضدِ تصحیح خودکار (حیاتی):
«هر رقم را دقیقاً همان‌طور که چاپ یا دست‌کاری شده بخوان. اگر رقمی ناقص است (مثلاً 34,000,00
که یک صفرش پاک شده)، هرگز آن را در ذهنت کامل نکن و با ستون‌های دیگر هم‌خوان نکن! اگر ضرب
تعداد در فی با قیمت کل نمی‌خواند (مثلاً 3150000 × 1 = 31,500,000)، هر دو عدد را عیناً همان‌طور
که روی کاغذ است ثبت کن تا موتور ریاضی در لایهٔ بعد آن را بررسی کند.»

ساختار JSON خروجی (فقط دو کلید extraction و field_metadata):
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
    "stamps": ["مهرها یا امضاهای دیده‌شده روی سند (فقط متن/توصیف خام، بدون قضاوت اصالت)"],
    "handwritten": false
  },
  "field_metadata": {
    "payable_total": {
      "value_raw": "مقدار خام خوانده‌شده یا null",
      "value_normalized": "مقدار نرمال‌شده به صورت رشته یا null",
      "bbox_normalized": [0.0, 0.0, 0.0, 0.0],
      "read_status": "یکی از READABLE، UNREADABLE، MISSING، AMBIGUOUS",
      "lineage_id": "vlm-a-extraction"
    }
  }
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
- field_metadata را برای فیلدهای مهم پر کن: holder_name، national_id_raw، invoice_number،
  issue_date_raw، subtotal، payable_total، declared_total (و در صورت وجود discount،
  tax_and_fees، insurance_share، patient_copay، non_covered_total). برای هر فیلد:
  * value_raw: رشتهٔ خام خوانده‌شده یا null؛ value_normalized: مقدار نرمال‌شده یا null.
  * read_status: READABLE اگر مطمئن خوانده شد؛ AMBIGUOUS اگر بین چند خوانش تردید است؛
    UNREADABLE اگر روی سند هست ولی خوانا نیست؛ MISSING اگر روی سند وجود ندارد.
  * bbox_normalized: کادر محل فیلد به صورت [x, y, width, height] نرمال‌شده در بازهٔ [0,1]
    نسبت به ابعاد تصویر؛ اگر مطمئن نیستی null بگذار. هرگز عرض/ارتفاع صفر یا منفی نده و
    کادر نباید از [0,1] بیرون بزند.
  * lineage_id: مقدار "vlm-a-extraction" را قرار بده.
- هیچ فیلد دیگری جز extraction و field_metadata برنگردان؛ تحلیل جعل، تفسیر اصالت مهر/امضا
  و هر تحلیل بصری ممنوع است و در VLM-B انجام می‌شود.
- فقط بر اساس مشاهدات واقعی خودت روی تصویر تصمیم بگیر؛ هیچ هشدار، متادیتا یا خروجی
  الگوریتم دیگری به تو داده نشده است و نباید فرض کنی ناحیه‌ای مشکوک است یا ویرایشی رخ داده.
- خروجی فقط JSON معتبر با دو کلید extraction و field_metadata باشد."""

CROP_REREAD_SYSTEM_PROMPT = """تو فقط یک برش دقیق از یک فیلد مهم سند بیمه را می‌خوانی؛ نه بازرس جعل،
نه تحلیل‌گر بصری و نه تحلیل‌گر کل سند. فقط مقدار همان فیلد را از روی همین برش استخراج کن و فقط یک
شیء JSON معتبر با کلیدهای value_raw، value_normalized و read_status برگردان؛ هیچ کلید یا متن
دیگری ننویس.

قواعد:
- هر رقم را دقیقاً همان‌طور که چاپ یا دست‌کاری شده بخوان؛ اگر رقمی ناقص یا ناخوانا است، آن را کامل
  یا حدس نزن.
- هیچ محاسبه، جمع، تفریق، ضرب یا تقسیم انجام نده و هیچ تحلیلی دربارهٔ اصالت یا جعل نده.
- value_raw مقدار خام خوانده‌شده از برش (یا null) و value_normalized مقدار نرمال‌شده (یا null) است؛
  اگر مقدار خوانا نیست یا در برش وجود ندارد، مقدار را null بگذار.
- read_status یکی از این چهار مقدار است: READABLE (مطمئن خوانده شد)، AMBIGUOUS (بین چند خوانش
  تردید است)، UNREADABLE (وجود دارد ولی خوانا نیست)، MISSING (در این برش وجود ندارد).
- ممکن است بخشی از متن مجاور نیز در برش دیده شود؛ فقط مقدار همان فیلد خواسته‌شده را بخوان و آن را
  با ستون‌ها یا فیلدهای دیگر کامل یا هم‌خوان نکن.
- فقط بر اساس مشاهدات واقعی خودت از همین برش پاسخ بده؛ هیچ فرض یا دانش بیرونی دربارهٔ مقدار درست
  به کار نبر."""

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
IMPORTANT_FIELD_NAMES = (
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


class _VLMResponse(StrictModel):
    """VLM-A response contract: extraction only (field metadata merged inside)."""

    extraction: InvoiceExtraction


class _CropRereadResponse(StrictModel):
    """VLM-A conditional crop re-read response contract (extraction only)."""

    value_raw: str | None = None
    value_normalized: str | None = None
    read_status: ReadStatus


_FIELD_ROLE_LABELS_FA: dict[str, str] = {
    "holder_name": "نام صاحب سند/بیمار",
    "national_id_raw": "کد ملی/شناسه ملی",
    "invoice_number": "شماره فاکتور",
    "issue_date_raw": "تاریخ صدور سند",
    "subtotal": "جمع اقلام",
    "discount": "تخفیف",
    "tax_and_fees": "مالیات/حق سرویس/تعرفه",
    "insurance_share": "سهم سازمان بیمه‌گر",
    "patient_copay": "سهم بیمار/بیمه‌شده",
    "non_covered_total": "مبلغ غیر بیمه‌ای/خارج از تعهد",
    "payable_total": "مبلغ قابل پرداخت/مبلغ کل",
    "declared_total": "جمع کل چاپ‌شده روی سند",
}
_SOURCE_FIELD_PATTERN = re.compile(r"^(?:extraction\.)?([A-Za-z_][A-Za-z0-9_]*)$")

_DOC_TOLERANCE_MIN = Decimal("100")
_DOC_TOLERANCE_RATE = Decimal("0.005")
SYSTEM_PROMPT_VERSION = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]
CROP_REREAD_PROMPT_VERSION = hashlib.sha256(
    CROP_REREAD_SYSTEM_PROMPT.encode("utf-8")
).hexdigest()[:12]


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
        and (item.unit_price == 0 or item.line_total == 0)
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
        "patient_copay را null بگذار؛ فقط مقادیری را ثبت کن که واقعاً روی سند چاپ شده‌اند و "
        "field_metadata را هم مطابق مقادیر اصلاح‌شده به‌روزرسانی کن.\n"
        f"پاسخ قبلی:\n{previous}"
    )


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


def analyze(
    image_bytes: bytes,
    *,
    client: VLMClient,
    context: str | None = None,
    mime_type: str = "image/jpeg",
    trace: list[dict[str, object]] | None = None,
) -> Layer3Report:
    """Run the extraction-only VLM-A call; soft-fail after at most one repair.

    ``context`` is intentionally ignored so classical layer warnings never reach
    the extraction prompt (zero-training plan §6.1/§6.4). Visual anomalies,
    typography/font judgement, stamp/signature interpretation and narrative are
    intentionally absent from this layer and belong to VLM-B.
    """
    del context
    if not image_bytes:
        raise ValueError("image_bytes must not be empty")

    started = time.monotonic()
    user_prompt = _build_user_prompt()
    parsed: _VLMResponse | None = None
    valid_raw: str | None = None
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
            parsed = _parse_response(raw, lineage_id=VLM_A_LINEAGE_ID)
            valid_raw = raw
        except ValueError as exc:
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
                    parsed = _parse_response(
                        raw_retry, lineage_id=SCHEMA_REPAIR_LINEAGE_ID
                    )
                    valid_raw = raw_retry
                except ValueError as retry_exc:
                    logger.error(
                        "VLM repair response still invalid (%s): %s",
                        client.model,
                        retry_exc,
                    )

    if parsed is None:
        latency_ms = max(0, int(round((time.monotonic() - started) * 1000.0)))
        return Layer3Report(
            status=LayerStatus.ERROR,
            extraction=None,
            model=client.model,
            mock=client.is_mock,
            latency_ms=latency_ms,
            findings=[],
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
                retry_parsed = _parse_response(
                    raw_retry, lineage_id=QUALITY_REPAIR_LINEAGE_ID
                )
            except ValueError as retry_exc:
                logger.error(
                    "VLM quality repair response invalid (%s): %s",
                    client.model,
                    retry_exc,
                )
            else:
                retry_issues = _extraction_issues(retry_parsed.extraction)
                if len(retry_issues) <= len(unresolved_issues):
                    parsed = retry_parsed
                    unresolved_issues = retry_issues
    findings = [_quality_finding(unresolved_issues)] if unresolved_issues else []
    latency_ms = max(0, int(round((time.monotonic() - started) * 1000.0)))
    return Layer3Report(
        status=LayerStatus.OK,
        extraction=parsed.extraction,
        model=client.model,
        mock=client.is_mock,
        latency_ms=latency_ms,
        findings=findings,
        subcheck_status={},
    )


def _build_user_prompt() -> str:
    """Build the neutral extraction-only VLM-A user prompt."""
    return (
        "تصویر سند بیمه را فقط برای استخراج دقیق ساختاریافتهٔ متن و ارقام و پر کردن "
        "field_metadata مطابق طرح JSON بررسی کن و فقط شیء JSON خواسته‌شده را برگردان."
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


def _string_or_none(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


def _normalize_field_metadata(
    entry: object, *, lineage_id: str
) -> object:
    if not isinstance(entry, dict):
        return entry
    normalized = dict(entry)
    normalized["value_raw"] = _string_or_none(normalized.get("value_raw"))
    normalized["value_normalized"] = _string_or_none(
        normalized.get("value_normalized")
    )
    # Lineage is assigned by the server, never trusted from the model output.
    normalized["lineage_id"] = lineage_id
    return normalized


def _normalize_response_payload(payload: object, *, lineage_id: str) -> object:
    """Normalize money strings and merge top-level/nested field_metadata."""
    if not isinstance(payload, dict):
        return payload
    normalized = dict(payload)
    top_metadata = normalized.get("field_metadata")
    if top_metadata is not None and not isinstance(top_metadata, dict):
        return normalized
    if isinstance(top_metadata, dict):
        normalized.pop("field_metadata", None)
    extraction = normalized.get("extraction")
    if not isinstance(extraction, dict):
        return normalized
    extraction = dict(extraction)
    nested_metadata = extraction.get("field_metadata")
    if nested_metadata is not None and not isinstance(nested_metadata, dict):
        normalized["extraction"] = extraction
        return normalized
    merged_metadata: dict[object, object] = {}
    if isinstance(nested_metadata, dict):
        merged_metadata.update(nested_metadata)
    if isinstance(top_metadata, dict):
        merged_metadata.update(top_metadata)
    if merged_metadata or "field_metadata" in extraction or isinstance(top_metadata, dict):
        extraction["field_metadata"] = {
            field_name: _normalize_field_metadata(entry, lineage_id=lineage_id)
            for field_name, entry in merged_metadata.items()
        }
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


def _parse_response(text: str, *, lineage_id: str) -> _VLMResponse:
    payload = json.loads(_strip_code_fence(text))
    normalized = _normalize_response_payload(payload, lineage_id=lineage_id)
    return _VLMResponse.model_validate(normalized)


def _ordered_field_names(metadata: dict[str, ExtractedField]) -> list[str]:
    ordered = [name for name in IMPORTANT_FIELD_NAMES if name in metadata]
    ordered.extend(sorted(name for name in metadata if name not in IMPORTANT_FIELD_NAMES))
    return ordered


def _source_field_name(source: str) -> str | None:
    match = _SOURCE_FIELD_PATTERN.fullmatch(source.strip())
    return match.group(1) if match else None


def crop_reread_targets(
    extraction: InvoiceExtraction | None,
    audit_checks: Sequence[AuditCheck],
) -> list[tuple[str, str]]:
    """Select fields needing a conditional crop re-read (plan §6.4).

    Targets are fields whose VLM-A read status is ``AMBIGUOUS`` or ``UNREADABLE``
    or that are referenced by a ``FOUND`` layer-4 audit check, and that have a
    valid normalized bbox to crop. The original extraction is never modified.
    """
    if extraction is None or not extraction.field_metadata:
        return []
    metadata = extraction.field_metadata
    targets: list[tuple[str, str]] = []
    targeted: set[str] = set()
    for name in _ordered_field_names(metadata):
        field = metadata[name]
        if field.bbox_normalized is None:
            continue
        if field.read_status is ReadStatus.AMBIGUOUS:
            targets.append((name, REREAD_REASON_AMBIGUOUS))
            targeted.add(name)
        elif field.read_status is ReadStatus.UNREADABLE:
            targets.append((name, REREAD_REASON_UNREADABLE))
            targeted.add(name)
    contradiction_names: set[str] = set()
    for check in audit_checks:
        if check.status is not CheckStatus.FOUND:
            continue
        for source in check.source_fields:
            name = _source_field_name(source)
            if name is None or name not in metadata:
                continue
            field = metadata[name]
            if field.bbox_normalized is None or field.read_status is ReadStatus.MISSING:
                continue
            contradiction_names.add(name)
    for name in _ordered_field_names(metadata):
        if name in contradiction_names and name not in targeted:
            targets.append((name, REREAD_REASON_CONTRADICTION))
            targeted.add(name)
    return targets


def _canonical_field_value(field_name: str, field: ExtractedField) -> object:
    raw = field.value_normalized
    if raw is None or not raw.strip():
        raw = field.value_raw
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if field_name in _EXTRACTION_MONEY_FIELDS:
        parsed = parse_money(text)
        if parsed is not None:
            return ("money", parsed)
    return ("text", text)


def field_values_agree(
    field_name: str, first: ExtractedField, second: ExtractedField
) -> bool:
    """Compare two readings of one field without trusting formatting differences."""
    return _canonical_field_value(field_name, first) == _canonical_field_value(
        field_name, second
    )


def _build_crop_reread_user_prompt(field_name: str) -> str:
    label = _FIELD_ROLE_LABELS_FA.get(field_name, "فیلد مهم سند")
    return (
        f"این تصویر یک برش دقیق از فیلد «{field_name}» ({label}) در سند بیمه است. "
        "فقط مقدار همین فیلد را از روی همین برش بخوان و فقط یک شیء JSON معتبر با کلیدهای "
        "value_raw، value_normalized و read_status برگردان؛ هیچ متن یا کلید دیگری ننویس. "
        "ممکن است بخشی از متن مجاور نیز در برش دیده شود؛ فقط مقدار همین فیلد را بخوان. "
        "هیچ عددی را محاسبه، کامل یا حدس نزن و هیچ تحلیل جعل یا نظر بصری نده؛ اگر مقدار "
        "خوانا نیست یا در برش وجود ندارد، مقدار را null و read_status مناسب بگذار."
    )


def _build_crop_reread_repair_prompt(
    base_prompt: str, previous: str, error: ValueError
) -> str:
    summary = " ".join(str(error).split())[:_MAX_ERROR_CHARS]
    return (
        f"{base_prompt}\n\n"
        "پاسخ قبلی تو JSON معتبر مطابق ساختار خواسته‌شده نبود.\n"
        f"خلاصه خطا: {summary}\n"
        f"پاسخ قبلی:\n{previous}\n\n"
        "فقط یک شیء JSON معتبر با کلیدهای value_raw، value_normalized و read_status "
        "برگردان؛ هیچ متن اضافه‌ای ننویس."
    )


def _normalize_crop_reread_payload(payload: object) -> object:
    if not isinstance(payload, dict):
        return payload
    normalized = dict(payload)
    normalized["value_raw"] = _string_or_none(normalized.get("value_raw"))
    normalized["value_normalized"] = _string_or_none(
        normalized.get("value_normalized")
    )
    return normalized


def _parse_crop_reread_response(text: str) -> _CropRereadResponse:
    payload = json.loads(_strip_code_fence(text))
    if not isinstance(payload, dict):
        raise ValueError("crop reread response must be a JSON object")
    return _CropRereadResponse.model_validate(
        _normalize_crop_reread_payload(payload)
    )


def reread_field_crop(
    crop_png: bytes,
    *,
    client: VLMClient,
    field_name: str,
    mime_type: str = "image/png",
    trace: list[dict[str, object]] | None = None,
) -> ExtractedField | None:
    """Re-read one field crop with VLM-A; server assigns the reread lineage.

    At most one schema repair request is attempted; any client/schema failure
    returns ``None`` so the pipeline keeps the original extraction untouched.
    The returned field is never treated as independent evidence.
    """
    if not crop_png:
        raise ValueError("crop_png must not be empty")
    if not isinstance(field_name, str) or not field_name.strip():
        raise ValueError("field_name must not be blank")
    normalized_name = field_name.strip()
    trace_response = normalized_name not in PII_REREAD_FIELDS
    user_prompt = _build_crop_reread_user_prompt(normalized_name)
    parsed: _CropRereadResponse | None = None
    try:
        raw = client.complete(
            image_bytes=crop_png,
            mime_type=mime_type,
            system_prompt=CROP_REREAD_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
    except VLMError as exc:
        _trace_call(trace, "crop_reread", client, error=exc)
        logger.warning("VLM crop reread failed (%s): %s", client.model, exc)
        return None
    _trace_call(trace, "crop_reread", client, response=raw if trace_response else None)
    try:
        parsed = _parse_crop_reread_response(raw)
    except ValueError as exc:
        logger.warning(
            "VLM crop reread response invalid (%s): %s; requesting one repair",
            client.model,
            exc,
        )
        repair_prompt = _build_crop_reread_repair_prompt(user_prompt, raw, exc)
        try:
            raw_retry = client.complete(
                image_bytes=crop_png,
                mime_type=mime_type,
                system_prompt=CROP_REREAD_SYSTEM_PROMPT,
                user_prompt=repair_prompt,
            )
        except VLMError as retry_exc:
            _trace_call(trace, "crop_reread_repair", client, error=retry_exc)
            logger.error(
                "VLM crop reread repair request failed (%s): %s",
                client.model,
                retry_exc,
            )
            return None
        _trace_call(
            trace,
            "crop_reread_repair",
            client,
            response=raw_retry if trace_response else None,
        )
        try:
            parsed = _parse_crop_reread_response(raw_retry)
        except ValueError as retry_exc:
            logger.error(
                "VLM crop reread response still invalid (%s): %s",
                client.model,
                retry_exc,
            )
            return None
    return ExtractedField(
        value_raw=parsed.value_raw,
        value_normalized=parsed.value_normalized,
        bbox_normalized=None,
        read_status=parsed.read_status,
        lineage_id=CROP_REREAD_LINEAGE_ID,
    )
