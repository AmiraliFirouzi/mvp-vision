# پیشرفت پروژه

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| قدم فعال | قدم ۰ (تکمیل شد) — آماده برای قدم ۱ |
| وضعیت کلی | اسکلت و مستندات آماده؛ هنوز کد پایتون نوشته نشده |

راهنما: ✅ Done · 🟡 In Progress · ⬜ Todo · ⛔ Blocked

## نمای کلی قدم‌ها

| قدم | عنوان | وضعیت | خروجی قابل تحویل |
|---|---|---|---|
| ۰ | اسکلت پروژه + ۴ سند زنده | ✅ | `insurance-fraud-mvp/docs/` |
| ۱ | اسکلت کد + لایه ۰ (کیفیت/تکرار) + لایه ۱ (EXIF/XMP) + تست | ⬜ | `schemas.py`, `layer0`, `layer1`, تست‌های سبز |
| ۲ | لایه ۲: ELA + SRM + heatmap + hotspot | ⬜ | `pixel/`, `layer2_pixel.py`, overlay قرمز |
| ۳ | لایه ۳: کلاینت VLM + mock + گزارش فارسی | ⬜ | `vlm/`, `layer3_vlm.py` |
| ۴ | لایه ۴: ممیزی ریاضی/شمسی + امتیاز تطبیقی + Orchestrator | ⬜ | `scoring.py`, `pipeline.py`, تست E2E |
| ۵ | داشبورد Streamlit + ۳ نمونه دمو | ⬜ | `app.py`, `scripts/make_demo_samples.py`, `README.md` |

## قدم ۰ — اسکلت و مستندات

- [x] ساخت پوشه `insurance-fraud-mvp/`
- [x] `git init` روی شاخه `main` + `.gitignore` + کامیت اولیه
- [x] ساخت پوشه `docs/`
- [x] نسخه اولیه `ARCHITECTURE.md` (جریان داده، لایه‌ها، قراردادها، امتیازدهی)
- [x] نسخه اولیه `PROGRESS.md`
- [x] نسخه اولیه `DECISIONS.md` (ADR-001 تا ADR-014)
- [x] نسخه اولیه `HANDOFF.md`
- [x] ثبت فرض‌ها و پرسش‌های باز در `HANDOFF.md`

**تعریف انجام‌شده:** چهار سند موجود، با هم سازگار، و شامل نقشه کامل ۵ قدم. ✅

## قدم ۱ — اسکلت کد + لایه ۰ + لایه ۱

- [ ] `pyproject.toml` (پکیج `fraudguard`، requires-python، تنظیمات pytest/ruff) + `requirements.txt` + `.gitignore`
- [ ] `src/fraudguard/__init__.py` و `config.py` (آستانه‌ها: تاری، همینگ، مسیر آرشیو)
- [ ] `schemas.py`: `LayerStatus`, `Severity`, `Finding`, `AnalysisRequest`, `ImageInfo`, `Layer0Report`, `Layer1Report`, `MetadataState`, `ArchiveEntry`
- [ ] `imaging.py`: بارگذاری امن تصویر، اعتبارسنجی فرمت/ابعاد، محاسبه pHash با DCT
- [ ] `archive.py`: خواندن/نوشتن اتمیک `data/archive.json` + جست‌وجوی تکراری با فاصله همینگ
- [ ] `layers/layer0_quality.py`: تاری + pHash + تکراری
- [ ] `layers/layer1_metadata.py`: EXIF/XMP، اسکن باینری امضاها، هیوریستیک پیام‌رسان، ناهنجاری زمانی
- [ ] `tests/conftest.py` + `test_layer0_quality.py` + `test_layer1_metadata.py` (حداقل ۱۲ تست، بدون شبکه)
- [ ] به‌روزرسانی ۴ سند + ثبت نتیجه pytest

**تعریف انجام‌شده:** `pytest -q` سبز، هیچ تستی شبکه نمی‌زند، `docs/` به‌روز، هیچ `TODO` باقی‌مانده در کد.

## قدم ۲ — لایه ۲ (پیکسلی)

- [ ] `pixel/base.py`: `BasePixelForensicsDetector` (ABC) + `PixelForensicsResult`
- [ ] `pixel/ela.py`: ELA با کیفیت ۹۰، تقویت و آستانه صدکی
- [ ] `pixel/srm.py`: فیلترهای بالاگذر و نقشه باقی‌مانده
- [ ] `pixel/fusion.py`: ادغام، مؤلفه‌های متصل، NMS، حداکثر ۵ hotspot
- [ ] `layers/layer2_pixel.py`: ذخیره `heatmap.png` و `overlay.png` زیر `artifacts/{run_id}/`
- [ ] تست‌ها: قرارداد ABC، ELA روی تصویر دست‌کاری‌شده مصنوعی، پایداری خروجی با seed ثابت
- [ ] به‌روزرسانی اسناد

## قدم ۳ — لایه ۳ (VLM)

- [ ] `vlm/base.py`: `VLMClient` (ABC)
- [ ] `vlm/openai_compatible.py`: `base_url`/`model`/`timeout`/retry، `json_object`، ترمیم JSON
- [ ] `vlm/mock.py`: خروجی قطعی از sidecar یا seed هش فایل
- [ ] `layers/layer3_vlm.py`: `InvoiceExtraction` + روایت فارسی + شکست نرم
- [ ] تست‌ها: mock، ترمیم JSON خراب، timeout → `status=error`
- [ ] به‌روزرسانی اسناد

## قدم ۴ — لایه ۴ + Orchestrator

- [ ] `persian.py`: نرمال‌سازی ارقام/حروف، پارس تاریخ شمسی با `jdatetime`
- [ ] `layers/layer4_audit.py`: `Decimal`، تلورانس، ناسازگاری‌ها، تاریخ
- [ ] `scoring.py`: وزن تطبیقی، پنالتی لایه ۰، آستانه تصمیم
- [ ] `pipeline.py`: اجرای ترتیبی، شکست نرم، `ReportComposer` فارسی قطعی
- [ ] `test_layer4_audit.py` + `test_pipeline_e2e.py`
- [ ] به‌روزرسانی اسناد

## قدم ۵ — داشبورد و دمو

- [ ] `app.py` با دو تب (کارشناس/آزمایشگاه)، RTL و تم تیره
- [ ] `.streamlit/config.toml`
- [ ] `scripts/make_demo_samples.py`: سالم، ادیت‌شده با فتوشاپ، ردشده از واتساپ
- [ ] `README.md` با اسکرین‌شات و دستور اجرا
- [ ] به‌روزرسانی نهایی اسناد

## گزارش اجرای تست‌ها

| تاریخ | دستور | نتیجه | توضیح |
|---|---|---|---|
| 2026-12-17 | — | — | هنوز کدی وجود ندارد؛ اولین اجرای pytest در قدم ۱ ثبت می‌شود |

> پس از هر قدم، یک ردیف جدید با خروجی خلاصه pytest اضافه شود (تعداد passed/failed و زمان).
