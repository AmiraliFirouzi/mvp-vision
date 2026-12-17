# پیشرفت پروژه

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| قدم فعال | Phase 1 تا Phase 6 (ADR-029..034) + **گام ۱ تا گام ۱۱ (ADR-035..046)** کامل؛ ۵۴۰ تست سبز (+۱ integration deselected)، `ruff check .` پاک |
| وضعیت کلی | ۵۴۰ تست سبز: Phase 1..6 (ADR-029..034) + گام ۱ (هویت خام/خط ارقام، ADR-035) + گام ۲ (کدهای بصری، ADR-036) + گام ۳ (تایپوگرافی نام، ADR-037) + گام ۴ (قرارداد ستون‌ها/ترمیم کیفیت، ADR-038) + گام ۵ (ممیزی پرداخت چندجزئی عمومی، ADR-039/040) + گام ۶ (آرشیو/تکرار claim-aware، ADR-041) + گام ۷ (ثبت پاسخ خام VLM در `vlm_raw.json` + ابزار مقایسه مدل‌ها `scripts/compare_vlm_models.py`؛ ADR-042) + گام ۸ (مدیریت نقش‌محور جابه‌جایی `insurance_share`/`patient_copay`؛ ADR-043) + گام ۹ (Golden Set چندنوعی + ارزیاب آفلاین `scripts/evaluate_golden_set.py`؛ ADR-044) + گام ۱۰ (Golden Set ۸ نمونه‌ای و نشانه‌های Paint.NET/Paint AI؛ ADR-045) + گام ۱۱ (حالت ارزیابی واقعی VLM در ارزیاب + خط پایه واقعی Gemini: ۵/۸ پاس، precision ۰٫۸۵۷۱، recall ۱٫۰؛ ADR-046)؛ `.env` محلی روی Gemini (`gemini-3.1-flash-lite`)؛ رجیستر کامل پیشنهادها و وضعیت‌ها در همین سند |

راهنما: ✅ Done · 🟡 In Progress · ⬜ Todo · ⛔ Blocked

## نمای کلی قدم‌ها

| قدم | عنوان | وضعیت | خروجی قابل تحویل |
|---|---|---|---|
| ۰ | اسکلت پروژه + ۴ سند زنده | ✅ | `insurance-fraud-mvp/docs/` |
| ۱ | اسکلت کد + لایه ۰ (کیفیت/تکرار) + لایه ۱ (EXIF/XMP) + تست | ✅ | `schemas.py`, `layer0`, `layer1`, ۷۱ تست سبز |
| ۲ | لایه ۲: ELA + SRM + heatmap + hotspot | ✅ | `pixel/`, `layer2_pixel.py`, overlay قرمز؛ ۱۳۰ تست سبز (مجموع) |
| ۳ | لایه ۳: کلاینت VLM + mock + گزارش فارسی | ✅ | `vlm/`, `layer3_vlm.py`, `.env.example` |
| ۴ | لایه ۴: ممیزی ریاضی/شمسی + امتیاز تطبیقی + Orchestrator | ✅ | `persian.py`, `scoring.py`, `report.py`, `pipeline.py`, تست E2E؛ ۳۳۷ تست سبز |
| ۵ | داشبورد Streamlit + ۳ نمونه دمو | 🟡 در جریان | `app.py` (J1 + J2 + J3 + ساده‌سازی/لاگ ADR-027 + سخت‌گیری/کالیبراسیون ADR-028)، `.streamlit/config.toml`، `logs.py`؛ بعدی: نمونه‌های دمو، README |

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

> **WIP limit = 1** (ADR-016): هر ویژگی جدا پیاده، تست و کامیت می‌شود؛ ویژگی بعدی فقط بعد از سبز شدن تست ویژگی فعلی شروع می‌شود.

| # | ویژگی | فایل‌ها | تست | وضعیت |
|---|---|---|---|---|
| F1 | اسکلت قابل نصب + `config.py` | `pyproject.toml`, `requirements.txt`, `src/fraudguard/__init__.py`, `config.py` | `test_smoke.py`, `test_config.py` — ۴ passed | ✅ |
| F2 | `schemas.py` مدل‌های لایه ۰ و ۱ | `src/fraudguard/schemas.py` | `test_schemas.py` — ۱۸ تست (مجموع ۲۲ passed) | ✅ |
| F3 | بارگذاری امن تصویر + pHash | `src/fraudguard/imaging.py` | `test_imaging.py` — ۱۷ تست (مجموع ۳۹ passed) | ✅ |
| F4 | آرشیو JSON اتمیک + فاصله همینگ | `src/fraudguard/archive.py` | `test_archive.py` — ۱۱ تست (مجموع ۵۰ passed) | ✅ |
| F5 | لایه ۰: تاری + pHash + تکراری | `layers/layer0_quality.py` | `test_layer0_quality.py` — ۷ تست (مجموع ۵۷ passed) | ✅ |
| F6 | لایه ۱: EXIF/XMP، امضای باینری، پیام‌رسان، زمان | `src/fraudguard/layers/layer1_metadata.py` | `test_layer1_metadata.py` — ۱۴ تست (مجموع ۷۱ passed) | ✅ |
| F7 | جمع‌بندی اسناد + بازبینی نهایی قدم ۱ | `docs/` | — (بدون کد جدید) | ✅ |

**تعریف انجام‌شده قدم:** `pytest -q` سبز، هیچ تستی شبکه نمی‌زند، `docs/` به‌روز، هیچ `TODO` باقی‌مانده در کد.

**یادداشت محیط (F1):** نصب از pypi روی این شبکه ناپایدار است؛ راه‌حل کارساز:
`pip install --no-cache-dir --timeout 60 wheel pydantic-settings pytest pytest-cov ruff` سپس
`pip install --no-build-isolation --no-deps -e .` (جزئیات در `HANDOFF.md` §۳).

## قدم ۲ — لایه ۲ (پیکسلی)

> **WIP limit = 1** (ADR-016). دستورالعمل دقیق هر ویژگی در `HANDOFF.md` §۶ است.

| # | ویژگی | فایل‌ها | تست | وضعیت |
|---|---|---|---|---|
| G1 | اسکیمای لایه ۲ (`Hotspot`, `Layer2Report`, `PixelForensicsResult`) | `schemas.py` | `test_schemas.py` — ۲۲ تست جدید (مجموع ۹۳ passed) | ✅ |
| G2 | قرارداد detector: `BasePixelForensicsDetector` (ABC) | `pixel/__init__.py`, `pixel/base.py` | `test_pixel.py` — ۳ تست (مجموع ۹۶ passed) | ✅ |
| G3 | detector ELA | `pixel/ela.py` | `test_pixel.py` — ۸ تست (مجموع ۱۰۴ passed) | ✅ |
| G4 | detector SRM | `pixel/srm.py`, helperهای مشترک در `pixel/base.py` | `test_pixel.py` — ۸ تست (مجموع ۱۱۲ passed) | ✅ |
| G5 | ادغام نقشه‌ها + استخراج hotspot (NMS) | `pixel/fusion.py` | `test_pixel.py` — ۷ تست (مجموع ۱۱۹ passed) | ✅ |
| G6 | لایه ۲: آرتیفکت‌ها + `Layer2Report` + یافته‌های `L2_*` | `layers/layer2_pixel.py`, `config.py` (`artifacts_dir`) | `test_layer2_pixel.py` — ۱۱ تست، `test_config.py` به‌روز (مجموع ۱۳۰ passed) | ✅ |
| G7 | جمع‌بندی اسناد و بستن قدم ۲ | `docs/` | — (بدون کد جدید) | ✅ |

**تعریف انجام‌شده قدم:** `pytest -q` سبز، هیچ تستی شبکه نمی‌زند و آرتیفکتی بیرون از `tmp_path` نوشته نمی‌شود، `docs/` به‌روز، هیچ `TODO` باقی‌مانده در کد.

## قدم ۳ — لایه ۳ (VLM)

> **WIP limit = 1** (ADR-016). دستورالعمل دقیق هر ویژگی در `HANDOFF.md` §۶ است.

| # | ویژگی | فایل‌ها | تست | وضعیت |
|---|---|---|---|---|
| H1 | اسکیمای لایه ۳ (`InvoiceItem`, `InvoiceExtraction`, `Layer3Report`) | `schemas.py` | `test_schemas.py` — ۱۴ تست (مجموع ۱۴۴ passed) | ✅ |
| H2 | قرارداد `VLMClient` (ABC) + `VLMError` + تنظیمات `vlm_*` | `vlm/__init__.py`, `vlm/base.py`, `config.py` | `test_vlm.py` — ۴ تست، `test_config.py` به‌روز (مجموع ۱۴۸ passed) | ✅ |
| H3 | کلاینت `MockVLMClient` قطعی با sidecar | `vlm/mock.py` | `test_vlm.py` — ۷ تست (مجموع ۱۵۵ passed) | ✅ |
| H4 | کلاینت `OpenAICompatibleVLMClient` + وابستگی `openai` + `.env` | `vlm/openai_compatible.py`, `config.py`, `pyproject.toml`, `requirements.txt` | `test_vlm.py` — ۹ تست + ۱ integration، `test_config.py` به‌روز (مجموع ۱۶۵ passed + ۱ integration passed) | ✅ |
| H5 | لایه ۳: prompt، ترمیم JSON، شکست نرم | `layers/layer3_vlm.py` | `test_layer3_vlm.py` — ۱۰ تست (مجموع ۱۷۵ passed) | ✅ |
| H6 | `.env.example` + جمع‌بندی اسناد قدم ۳ و نقشه قدم ۴ | `.env.example`, `docs/` | — (بدون کد جدید) | ✅ |

**تعریف انجام‌شده قدم:** `pytest -q` سبز، هیچ تستی شبکه نمی‌زند، `docs/` به‌روز، هیچ `TODO` باقی‌مانده در کد.

## قدم ۴ — لایه ۴ + Orchestrator

> **WIP limit = 1** (ADR-016). دستورالعمل هر ویژگی در `HANDOFF.md` §۶.۱ است.

| # | ویژگی | فایل‌ها | تست | وضعیت |
|---|---|---|---|---|
| I1 | `persian.py`: نرمال‌سازی ارقام/حروف، پارس مبلغ و تاریخ شمسی/میلادی | `persian.py`, `pyproject.toml`, `requirements.txt` | `test_persian.py` — ۴۸ تست (مجموع ۲۵۸ passed) | ✅ |
| I2 | قرارداد لایه ۴ و گزارش نهایی + تنظیمات وزن/آستانه | `schemas.py`, `config.py` | `test_schemas.py`, `test_config.py` — ۱۵ تست (مجموع ۲۱۵ passed) | ✅ |
| I3 | ممیزی ریاضی/شمسی-میلادی + یافته‌های `L4_*` | `layers/layer4_audit.py`, `config.py` | `test_layer4_audit.py` — ۲۰ تست (مجموع ۲۵۸ passed) | ✅ |
| I4 | امتیازدهی تطبیقی + سطح ریسک/تصمیم | `scoring.py` | `test_scoring.py` — ۳۰ تست (مجموع ۲۸۸ passed) | ✅ |
| I5 | گزارش فارسی قطعی (`ReportComposer`) | `report.py` | `test_report.py` — ۲۴ تست (مجموع ۳۱۲ passed) | ✅ |
| I6 | Orchestrator + تست E2E + جمع‌بندی اسناد | `pipeline.py` | `test_pipeline_e2e.py` — ۲۴ تست + ۱ تست گزارش خطای متادیتا (مجموع ۳۳۷ passed) | ✅ |

**تعریف انجام‌شده قدم:** `pytest -q` سبز، هیچ تستی شبکه نمی‌زند و آرتیفکتی بیرون از `tmp_path` نوشته نمی‌شود، `docs/` به‌روز، هیچ `TODO` باقی‌مانده در کد؛ `run_analysis` با mock کل مسیر لایه‌های ۰ تا ۴ تا `AnalysisReport` را می‌سازد.

## قدم ۵ — داشبورد و دمو

> **WIP limit = 1** (ADR-016). دستورالعمل هر ویژگی در `HANDOFF.md` §۶.۲ است.

| # | ویژگی | فایل‌ها | تست | وضعیت |
|---|---|---|---|---|
| J1 | اسکلت Streamlit + تم تیره/RTL/فونت + وابستگی `streamlit` | `app.py`, `.streamlit/config.toml`, `pyproject.toml`, `requirements.txt` | ۲ تست جدید در `test_config.py` (TOML تم، وابستگی) + `test_smoke.py` با AppTest (رندر RTL/فونت/هدر) — مجموع ۳۴۰ passed | ✅ |
| J2 | تب کارشناس: آپلود/نمونه، اجرای `run_analysis`، کارت تصمیم/امتیاز، خلاصه فارسی، ۳ یافته اصلی، overlay | `app.py` (helperهای خالص) | `test_app.py` — ۱۴ تست (۹ helper خالص + ۵ سناریوی AppTest با mock در `tmp_path`)؛ مجموع ۳۵۴ passed | ✅ |
| J3 | تب آزمایشگاه + سایدبار session-only + حذف اطلاعات ادعای اختیاری از UI + بازطراحی ظاهر (ADR-026): JSON خام، EXIF/XMP، heatmap، hotspot، وزن‌ها، مدل/زمان لایه‌ها، سوابق تکراری و آرشیو، تنظیم `mock_mode`/provider/مدل/کلید/آستانه‌ها | `app.py` | `test_app.py` — ۲۲ تست (۱۳ helper + ۹ سناریوی AppTest)؛ مجموع ۳۶۲ passed + ۱ deselected | ✅ |
| J3-fix | بازخورد کاربر (ADR-027): لاگ‌گیری چرخشی با redaction (`logs.py` + `Settings.log_dir`)، خواندن `.env` در داشبورد (`build_settings = Settings()`)، پیام دقیق متغیرهای غایب VLM، حذف کامل سایدبار/تنظیمات، نوار حالت فقط‌خواندنی، حکم صریح + همه دلایل، expander «لاگ سیستم»، تست‌های AppTest واقعی‌تر (EXIF ویرایش + VLM اسکریپت‌شده، آپلود تکراری، `.env` واقعی/ناقص، عدم درز کلید) | `src/fraudguard/logs.py`, `config.py`, `pipeline.py`, `layers/layer3_vlm.py`, `vlm/openai_compatible.py`, `app.py`, `.gitignore` | `test_logs.py` — ۴ تست؛ `test_app.py` — ۲۰ تست؛ مجموع ۳۶۶ passed + ۱ deselected | ✅ |
| J3-fix-2 | سخت‌گیری صنعت بیمه (ADR-028): کف حکم `REJECT` برای یافته‌های HIGH تناقض عددی (`L4_LINE_TOTAL_MISMATCH`/`L4_TOTAL_MISMATCH`/`L4_CLAIM_TOTAL_MISMATCH`) با حفظ امتیاز/سطح وزنی، برچسب «نشانه احتمال دست‌کاری مبلغ در سند» در detail و evidence، کالیبراسیون L2 (آستانه مطلق ۰٫۴۵، حداقل امتیاز ۴۰، سقف ۳ هات‌اسپات، حذف `p97`)، نرمال‌سازی مبالغ VLM با `parse_money` پیش از اعتبارسنجی، حذف جمله شمارشی «n ناحیه مشکوک» از context، ذخیره `artifacts/<run_id>/report.json` و لاگ شواهد (`pixel_risk`/hotspots/اعداد/یافته‌ها)، gitignore کردن `tdata/` | `scoring.py`, `layers/layer4_audit.py`, `layers/layer3_vlm.py`, `layers/layer2_pixel.py`, `pixel/fusion.py`, `pipeline.py`, `.gitignore` | `test_scoring.py`، `test_layer4_audit.py`، `test_layer3_vlm.py`، `test_pixel.py`، `test_layer2_pixel.py`، `test_pipeline_e2e.py` — مجموع ۳۷۸ passed + ۱ deselected | ✅ |
| J4 | ۴ نمونه دمو ساختگی + اسکریپت بازتولیدپذیر + sidecarهای mock (Phase 6، ADR-034) | `scripts/make_demo_samples.py`, `samples/` | `test_demo_samples.py` — ۵ تست (مجموع ۴۴۹ passed) | ✅ |
| J5 | `README.md` + اسکرین‌شات + دستور اجرا | `README.md` | — | 🟡 README عمومی اجرا (MVP Vision) نوشته شد؛ اسکرین‌شات باقی است |
| − | **بک‌لاگ اصلاحات این مرحله (قبل از J4):** P0 جلوگیری از approve اشتباه (`math_ok`/`date_valid`/استخراج ناقص → حداقل manual_review؛ `L4_EXTRACTION_INCOMPLETE`؛ جداسازی متن گزارش)، P1 تفکیک `subtotal`/`tax`/`payable_total`، P2 پاس دوم رونویسی دقیق ارقام و `L3_AMOUNT_DISAGREEMENT` | `docs/PENDING_FIXES.md` | تست‌ها طبق بک‌لاگ | ⬜ **اولویت بعدی** |
| J6 | جمع‌بندی اسناد قدم ۵ + کالیبراسیون آستانه‌ها + بازبینی نهایی (Phase 6، ADR-034؛ آستانه تاری ۱۰۰ و همینگ ۸ بدون تغییر ماند) | `docs/` | — | ✅ |

## برنامه بازطراحی ۶ فازی (`docs/PENDING_FIXES.md`)

> **WIP = 1**؛ هر فاز جداگانه کدنویسی، تست، مستندسازی و کامیت می‌شود.

| فاز | عنوان | فایل‌ها | تست | وضعیت |
|---|---|---|---|---|
| Phase 1 (P0) | کف حکم Fail-Safe + حذف جمع همه‌یا‌هیچ + متن دقیق گزارش (ADR-029) | `scoring.py`, `layers/layer4_audit.py`, `report.py` | +۱۴ تست در `test_scoring.py`, `test_layer4_audit.py`, `test_report.py`, `test_pipeline_e2e.py` — مجموع ۳۹۲ passed | ✅ Done |
| Phase 2 (P1) | اسناد متنوع بیمه (داروخانه/بیمارستان/تعمیرگاه/پلیس) + `DocumentType` + معادلات چندسطحی L4 (ADR-030) | `schemas.py`, `layers/layer4_audit.py`, `layers/layer3_vlm.py`, `vlm/mock.py`, `scoring.py` | +۱۹ تست در `test_schemas.py`, `test_layer4_audit.py`, `test_layer3_vlm.py`, `test_vlm.py`, `test_scoring.py`, `test_pipeline_e2e.py` — مجموع ۴۱۱ passed | ✅ Done |
| Phase 3 (P1) | VLM بازرس بصری: `VisualAnomaly`، context کامل L0+L1+L2، prompt ضدتصحیح، `vlm_max_tokens`/timeout (ADR-031) | `schemas.py`, `pipeline.py`, `layers/layer3_vlm.py`, `config.py`, `.env.example`, `vlm/openai_compatible.py`, `vlm/mock.py`, `scoring.py` | +۱۴ تست در `test_schemas.py`, `test_config.py`, `test_vlm.py`, `test_layer3_vlm.py`, `test_scoring.py`, `test_pipeline_e2e.py` و به‌روزرسانی `test_app.py` — مجموع ۴۲۵ passed | ✅ Done |
| Phase 4 (P2) | `DocumentErasureDetector` + fusion سه‌سیگناله + آستانه ۰٫۴۰ و فیلتر نسبت ابعاد (ADR-032) | `pixel/inpaint.py`, `pixel/fusion.py`, `layers/layer2_pixel.py` | +۱۵ تست در `test_pixel.py`, `test_layer2_pixel.py` — مجموع ۴۴۰ passed | ✅ Done |
| Phase 5 (P2) | EXIF Thumbnail Mismatch در L1 + expander اختیاری ادعای کاربر در UI (ADR-033) | `layers/layer1_metadata.py`, `app.py` | +۴ تست در `test_layer1_metadata.py`, `test_app.py` و به‌روزرسانی چیدمان اولیه — مجموع ۴۴۴ passed | ✅ Done |
| Phase 6 (J4+J6) | ۴ نمونه دمو واقع‌گرایانه + `scripts/make_demo_samples.py` + `test_demo_samples.py` + به‌روزرسانی اسناد (ADR-034) | `scripts/make_demo_samples.py`, `samples/`, `tests/test_demo_samples.py`, `pixel/inpaint.py`, `docs/` | +۵ تست در `test_demo_samples.py` (بازتولیدپذیری بایت‌به‌بایت + ۴ نمونه E2E) — مجموع ۴۴۹ passed | ✅ Done |

## ارتقای پس از ۶ فاز (WIP=1 — بر اساس گزارش اجرای واقعی `f85c88d2`)

> هر گام فقط یک ویژگی: پیاده‌سازی → تست → `ruff` → مستندسازی/ADR → کامیت جداگانه. مستندات فایل‌ها و روش‌ها در `ADR-035` و بخش‌های `ARCHITECTURE.md` ثبت می‌شود.

| گام | عنوان | فایل‌ها و روش‌ها | تست | وضعیت |
|---|---|---|---|---|
| گام ۱ | فیلدهای خام هویت + تشخیص قطعی ناهمگونی خط ارقام + اعتبارسنجی کد ملی ایران (ADR-035) | `schemas.py` (`holder_name`, `national_id_raw`)؛ `persian.py` (`DigitScript`, `detect_digit_scripts`)؛ `layers/layer4_audit.py` (`is_valid_iranian_national_id`, `_identity_findings` → `L4_NUMERAL_SCRIPT_MISMATCH`/`L4_NATIONAL_ID_INVALID`)؛ `scoring.py` (کف `manual_review`)؛ `layers/layer3_vlm.py` (طرح JSON و قاعده حفظ ارقام خام)؛ `vlm/mock.py` | +۲۱ تست در `test_persian.py`, `test_schemas.py`, `test_layer3_vlm.py`, `test_vlm.py`, `test_layer4_audit.py`, `test_scoring.py`, `test_pipeline_e2e.py` — مجموع ۴۷۰ passed + ۱ integration passed | ✅ Done |
| گام ۲ | کدهای بصری ناهمگونی فونت نام/کد ملی (`NAME_FONT_MISMATCH`) و ناهمگونی خط ارقام کل سند (`NUMERAL_SCRIPT_INCONSISTENCY`) + چک‌لیست prompt + کف `MANUAL_REVIEW` (ADR-036) | `schemas.py` (۲ کد جدید)؛ `layers/layer3_vlm.py` (JSON/code list و بندهای ۶ و ۷ چک‌لیست بصری)؛ `scoring.py` (`_L3_TAMPERING_CODES` و `_NON_FINANCIAL_FORGERY_CODES`) | +۹ تست در `test_schemas.py`, `test_layer3_vlm.py`, `test_scoring.py`, `test_pipeline_e2e.py` — مجموع ۴۷۹ passed + ۱ integration passed | ✅ Done |
| گام ۳ | بازرسی متمرکز تایپوگرافی نام/کد ملی: سگمنت خطوط، شیت شماره‌دار، کراپ هم‌مقیاس نام و مرجع، مقایسه VLM و یافته `L3_NAME_FONT_MISMATCH` (ADR-037) | `layers/typography.py` (`segment_text_lines`, `build_line_contact_sheet`, `build_pair_image`, `inspect_identity_typography`, `LOCATOR_PROMPT`, `COMPARATOR_PROMPT`)؛ `layers/layer3_vlm.py` (`typography_check`)؛ `config.py` (`vlm_typography_check=True`)؛ `pipeline.py` (پاس دادن تنظیم)؛ `.env.example` | +۱۱ تست در `tests/test_typography.py` + ۲ به‌روزرسانی `test_config.py` — مجموع ۴۹۰ passed + ۱ integration passed | ✅ Done |
| گام ۴ | قرارداد ستون‌های استخراج (null نه صفر) + تریگر بازخوانی/ترمیم الگوهای مشکوک (کمیت‌های متوالی ۱..۱۰، قیمت/جمع صفر، `line_total` برابر سهم بیمه، `L3_AMOUNT_DISAGREEMENT`) (ADR-038) | `layers/layer3_vlm.py` (`_extraction_issues`, `_quality_finding`, `_build_quality_repair_prompt`, تغییر `SYSTEM_PROMPT` و `analyze`), `scoring.py` (کف `L3_AMOUNT_DISAGREEMENT`) | +۷ تست در `test_layer3_vlm.py` و `test_scoring.py` — مجموع ۴۹۷ passed + ۱ integration passed | ✅ Done |
| گام ۵ | **ممیزی پرداخت چندجزئی عمومی (نقش‌محور)** برای همه انواع فاکتور: افزودن اجزای عمومی `patient_copay`/`non_covered_total`، معادلات چندکاندیدی (تجزیه `subtotal`، فرمول قابل پرداخت با/بدون بیمه/سهم بیمار/غیر بیمه‌ای، نبود subtotal) و بازنویسی نقش‌محور prompt + تست چندنوعی (ADR-039/040) | `schemas.py` (دو فیلد جدید)، `layers/layer4_audit.py` (معادلات عمومی)، `layers/layer3_vlm.py` (prompt نقش‌محور/نرمال‌سازی)، `vlm/mock.py` | +۱۰ تست در `test_schemas.py`, `test_layer3_vlm.py`, `test_vlm.py`, `test_layer4_audit.py` — مجموع ۵۰۷ passed + ۱ integration passed | ✅ Done |
| گام ۶ | سیاست آرشیو/تکرار: آرشیو فقط تحلیل موفق، `claim_id` در ArchiveEntry، حذف claim یکسان از تکراری‌ها، عدم انباشت ردیف `(phash, claim_id)` تکراری (ADR-041) | `schemas.py` (`ArchiveEntry.claim_id`), `archive.py` (`find_similar(..., exclude_claim_id=)`), `layers/layer0_quality.py` (`claim_id`, `record`), `pipeline.py` (`_record_archive_entry`, آرشیو پس از موفقیت) | +۸ تست در `test_archive.py`, `test_layer0_quality.py`, `test_pipeline_e2e.py` و به‌روزرسانی `test_app.py` — مجموع ۵۱۵ passed + ۱ integration | ✅ Done |
| گام ۷ | ذخیره پاسخ خام VLM (sanitized) در `artifacts/<run_id>/vlm_raw.json` + ابزار مقایسه مدل‌ها/Providerها با آرشیو ایزوله (ADR-042) | `layers/layer3_vlm.py` (`trace`/`_trace_call`), `layers/typography.py` (`trace`), `pipeline.py` (`_sanitize_vlm_trace`, `_write_vlm_raw_artifact`, `vlm_raw.json`), `scripts/compare_vlm_models.py` (جدید) | +۷ تست در `test_layer3_vlm.py`, `test_typography.py`, `test_pipeline_e2e.py`, `test_compare_models.py` (جدید) — مجموع ۵۲۲ passed + ۱ integration | ✅ Done |
| گام ۸ | مدیریت نقش‌محور جابه‌جایی سهم بیمه‌گر/سهم بیمار: تشخیص `PAYMENT_ROLE_SWAP_SUSPECTED` در L3 + بازخوانی نقش‌محور، ابهام‌سنجی قطعی L4 با `L4_PAYMENT_ROLE_SWAP_SUSPECTED` (MEDIUM، بدون بازنویسی extraction) و کف `MANUAL_REVIEW` (ADR-043) | `layers/layer3_vlm.py` (`_within_doc_tolerance`, `_payment_roles_appear_swapped`, `_extraction_issues`, `_build_quality_repair_prompt`), `layers/layer4_audit.py` (`_payment_role_swap_resolves`, `_payment_role_swap_finding`, شاخه‌های payable), `scoring.py` (`_REVIEW_FLOOR_CODES`) | +۶ تست در `test_layer3_vlm.py`, `test_layer4_audit.py`, `test_scoring.py` — مجموع ۵۲۹ passed + ۱ integration؛ probe واقعی `Copy`: `manual_review/medium/38.4` با `math_ok=True` | ✅ Done |
| گام ۹ | Golden Set شش‌نمونه‌ای چندنوعی/چندزبانه (افزودن فاکتور عمومی انگلیسی سالم + نمونه جابه‌جایی نقش‌ها) + ارزیاب آفلاین `scripts/evaluate_golden_set.py` با بررسی decision/document_type/یافته‌ها و precision/recall به‌ازای نوع سند (ADR-044) | `scripts/make_demo_samples.py` (دو builder جدید، اکنون ۶ نمونه/۶ سایدکار)، `samples/05...`/`06...` + سایدکارها، `scripts/evaluate_golden_set.py` (جدید)، `tests/test_demo_samples.py`، `tests/test_golden_set.py` (جدید) | +۴ تست (۲ در `test_golden_set.py`، ۲ در `test_demo_samples.py`) — مجموع ۵۳۳ passed + ۱ integration؛ ارزیاب: ۶/۶ پاس، precision=recall=1.0؛ probe واقعی ۰۵/۰۶ ثبت شد | ✅ Done |
| گام ۱۰ | Golden Set نسخه ۲: نمونه واتساپ/بدون EXIF با دست‌کاری رقم و ناسازگاری جمع + گواهی پزشکی غیرمالی با فونت نام ناهمگون (۸ نمونه/۸ مورد) + نشانه‌های ویرایشگر `Paint.NET` و `com.microsoft.invismark.1` (Windows Paint AI) در L1 (ADR-045) | `layers/layer1_metadata.py` (`_EDITOR_MARKERS`), `scripts/make_demo_samples.py` (۲ builder جدید: `_sample_whatsapp_digit_tamper`, `_sample_medical_certificate_font_mismatch`), `samples/07...`/`08...` + سایدکارها, `scripts/evaluate_golden_set.py` (۲ case جدید), `tests/test_layer1_metadata.py`, `tests/test_demo_samples.py`, `tests/test_golden_set.py` | +۵ تست (۳ در `test_layer1_metadata.py`، ۲ در `test_demo_samples.py`) و به‌روزرسانی `test_golden_set.py` — مجموع ۵۳۸ passed + ۱ integration؛ ارزیاب ۸/۸ پاس؛ probe واقعی ۰۷/۰۸ ثبت شد | ✅ Done |
| گام ۱۱ | حالت ارزیابی واقعی VLM (`--real`) در ارزیاب Golden Set با تنظیمات واقعی/آرتیفکت ماندگار/خطای ماسک‌شده + اجرای خط پایه روی هر ۸ نمونه با `gemini-3.1-flash-lite` (ADR-046) | `scripts/evaluate_golden_set.py` (`mode`, `settings`, `artifacts_dir`, `--real/--model/--artifacts`, `artifacts_dir` و `model` در خلاصه، `runner_error` ماسک‌شده), `tests/test_golden_set.py` (۲ تست جدید) | +۲ تست — مجموع ۵۴۰ passed + ۱ integration؛ ارزیاب mock ۸/۸؛ واقعی ۵/۸ (precision ۰٫۸۵۷۱، recall ۱٫۰) | ✅ Done |
| گام ۱۲ | بهبود نقش‌خوانی/کیفیت استخراج بر اساس خط پایه واقعی: جلوگیری از کپی `payable_total` در `patient_copay` وقتی ردیف مستقل «سهم بیمار» چاپ نشده (نمونه ۰۱) + تریگر بازخوانی/قاعده کیفیت متناظر و ارزیابی مجدد `--real`؛ بررسی `DIGIT_TAMPERING` بصری ازدست‌رفته در نمونه ۰۷ | خط پایه ADR-046 / ردیف 25 رجیستر | `layers/layer3_vlm.py` (`_extraction_issues`/prompt)، `scripts/evaluate_golden_set.py` | ⬜ **بعدی** |

## رجیستر وضعیت پیشنهادها (مرجع انتقال پروژه)

> این جدول تمام پیشنهادها/تصمیم‌های مطرح‌شده در گفتگو و مستندات را با وضعیت دقیق نگه می‌دارد: **✅ انجام‌شده**، **🟡 در جریان**، **⛔ بلاک‌شده**، **⬜ برنامه‌ریزی‌شده**، **➖ خارج از محدوده فعلی**. هر تغییر کد باید همراه تست، `ruff`، مستند در `DECISIONS.md`/`ARCHITECTURE.md`/`HANDOFF.md` و کامیت جداگانه باشد.

| # | پیشنهاد / ویژگی | مرحله / ADR | فایل‌ها و روش‌ها | وضعیت | توضیح / دلیل بلاک |
|---|---|---|---|---|---|
| 1 | جلوگیری از `approve` اشتباه در خطای لایه/VLM یا سند ناقص + حذف جمع همه‌یا‌هیچ + متن دقیق گزارش | Phase 1 / ADR-029 | `scoring.py` (`_REVIEW_FLOOR_CODES`), `layers/layer4_audit.py` (`L4_EXTRACTION_INCOMPLETE`, ردیف‌های همه-null), `report.py` (`_math_status`) | ✅ انجام‌شده | ۳۹۲ تست در آن فاز |
| 2 | پشتیبانی اسناد متنوع بیمه: `DocumentType`، فیلدهای مالی چندسطحی، سهم ردیف، معادله جایگزین، سند غیرمالی | Phase 2 / ADR-030 | `schemas.py`, `layers/layer4_audit.py`, `layers/layer3_vlm.py`, `vlm/mock.py`, `scoring.py` | ✅ انجام‌شده | شامل داروخانه/بیمارستان/تعمیرگاه/پلیس |
| 3 | VLM به‌عنوان بازرس بصری: `VisualAnomaly`، context کامل L0+L1+L2، prompt ضدتصحیح، `vlm_max_tokens=2048`/timeout 60 | Phase 3 / ADR-031 | `schemas.py`, `layers/layer3_vlm.py`, `pipeline.py`, `config.py`, `vlm/openai_compatible.py`, `.env.example` | ✅ انجام‌شده | — |
| 4 | `DocumentErasureDetector` وصله تخت Paint + fusion سه‌سیگناله + آستانه ۰٫۴۰ + فیلتر نسبت ابعاد | Phase 4 / ADR-032 | `pixel/inpaint.py`, `pixel/fusion.py`, `layers/layer2_pixel.py` | ✅ انجام‌شده | کرنل median در ADR-034 به ۵۱ رسید |
| 5 | ناهمخوانی EXIF Thumbnail + expander اختیاری مبلغ/تاریخ ادعای کاربر | Phase 5 / ADR-033 | `layers/layer1_metadata.py` (`L1_THUMBNAIL_MISMATCH`), `app.py` | ✅ انجام‌شده | — |
| 6 | چهار نمونه دمو بازتولیدپذیر + sidecar + `test_demo_samples.py` + اسناد نهایی | Phase 6 / ADR-034 | `scripts/make_demo_samples.py`, `samples/`, `tests/test_demo_samples.py` | ✅ انجام‌شده | — |
| 7 | سوئیچ به Gemini API + تست integration و probe واقعی | محیط گام ۱ | `.env` خصوصی (gitignored، بدون افشای کلید)، `.env.example` به `gemini-3.1-flash-lite` | ✅ انجام‌شده | `gemini-3.1-flash-lite` فعال و سالم؛ `gemini-2.5-flash` 404؛ `gemini-4-hydrogen` timeout/503؛ مدل‌های دیگر در ردیف 20 |
| 8 | فیلدهای خام `holder_name`/`national_id_raw` + تشخیص قطعی خط ارقام `detect_digit_scripts` + اعتبارسنجی کد ملی ایران + `L4_NUMERAL_SCRIPT_MISMATCH`/`L4_NATIONAL_ID_INVALID` + قاعده حفظ ارقام خام در prompt | گام ۱ ارتقا / ADR-035 | `schemas.py`, `persian.py`, `layers/layer4_audit.py` (`is_valid_iranian_national_id`, `_identity_findings`), `scoring.py`, `layers/layer3_vlm.py`, `vlm/mock.py` | ✅ انجام‌شده | روی اجرای واقعی `5040540c` هم L3 و هم L4 ناهمگونی کد ملی فارسی را HIGH گرفتند |
| 9 | کدهای بصری `NAME_FONT_MISMATCH` و `NUMERAL_SCRIPT_INCONSISTENCY` + چک‌لیست prompt + کف `MANUAL_REVIEW` برای ۵ کد HIGH لایه ۳ + رد سند غیرمالی با جعل HIGH | گام ۲ ارتقا / ADR-036 | `schemas.py` (`VisualAnomaly` ۹ کد), `layers/layer3_vlm.py`, `scoring.py` (`_L3_TAMPERING_CODES`, `_NON_FINANCIAL_FORGERY_CODES`) | ✅ انجام‌شده | خط ارقام در اجرای واقعی درست تشخیص داده شد |
| 10 | پاس دوم بازرسی متمرکز تایپوگرافی نام: سگمنت خطوط، شیت شماره‌دار، کراپ هم‌مقیاس نام/مرجع، مقایسه VLM و `L3_NAME_FONT_MISMATCH` + تنظیم `vlm_typography_check` | گام ۳ ارتقا / ADR-037 | `layers/typography.py`, `layers/layer3_vlm.py`, `config.py`, `pipeline.py`, `.env.example`, `tests/test_typography.py` | ✅ انجام‌شده | روی سند مصنوعی با تفاوت واضح فونت، Gemini واقعی یافته HIGH داد؛ روی تصویر کم‌کیفیت/ظریف `فریده شیری.jpg` هنوز مدل فونت را «یکسان» می‌بیند (بلاک ردیف 18) |
| 11 | قرارداد ستون‌های استخراج: `null` به‌جای `0` برای ستون ناموجود/ناخوانا؛ تفکیک `line_total` از `insurance_share`/`patient_share`؛ تشخیص و ترمیم الگوهای مشکوک (کمیت‌های متوالی ۱..۱۰، قیمت/جمع صفر، کپی ستون سهم در line_total، `L3_AMOUNT_DISAGREEMENT`) | گام ۴ / ADR-038 | `layers/layer3_vlm.py` (`SYSTEM_PROMPT`، `_extraction_issues`، `_build_quality_repair_prompt`، `_quality_finding`، `analyze`), `scoring.py` (کف `L3_AMOUNT_DISAGREEMENT`) | ✅ انجام‌شده | probe واقعی Gemini روی `Copy`: همه `unit_price/line_total`=`null`، سهم‌ها درست، `_extraction_issues=[]`، حذف ۱۴ line mismatch و non-positive |
| 12 | سیاست آرشیو/تکرار: آرشیو فقط تحلیل موفق (`layer3 != ERROR` و extraction موجود)، `claim_id` در ArchiveEntry، حذف claim یکسان از تکراری‌ها (بدون پنالتی)، عدم انباشت ردیف `(phash, claim_id)` تکراری؛ ارسال بدون claim_id همچنان کاندید تکراری (بدون انباشت) | گام ۶ / ADR-041 | `schemas.py` (`ArchiveEntry.claim_id`), `archive.py` (`find_similar(..., exclude_claim_id=)`), `layers/layer0_quality.py` (`claim_id`, `record`), `pipeline.py` (`_record_archive_entry` و بررسی موفقیت تحلیل) | ✅ انجام‌شده | ۵۱۵ تست سبز؛ در `f85c88d2`/`5040540c`/`6af297ff` انباشت تکراری و آرشیو اجرای ناموفق `ce7bdd69` رفع شد؛ UI فیلد claim_id ندارد (در ADR-041 ثبت شد) |
| 13 | ذخیره پاسخ خام VLM (sanitized، بدون کلید) در `artifacts/<run_id>/vlm_raw.json` (شامل main/repair/quality_repair/typography_locator/typography_comparator) + ابزار مقایسه provider/مدل با آرشیو ایزوله | گام ۷ / ADR-042 | `layers/layer3_vlm.py` (`trace`, `_trace_call`), `layers/typography.py` (`trace`), `pipeline.py` (`_sanitize_vlm_trace`, `_write_vlm_raw_artifact`), `scripts/compare_vlm_models.py` | ✅ انجام‌شده | ۵۲۲ تست سبز؛ خروجی خلاصه + آرتیفکت‌ها در `compare_results`؛ کلید API هیچ‌جا ذخیره نمی‌شود |
| 14 | تشخیص فونت/اندازه ظریف نام روی اسکن‌های کم‌کیفیت یا هم‌متریک (مثل `tdata/فریده شیری.jpg`) | گام ۳ / ADR-037 | `layers/typography.py`؛ نیاز به ورودی با کیفیت بالاتر/PDF، مدل قوی‌تر یا طبقه‌بند اختصاصی فونت/گلیف و/یا سند مرجع اصیل | ⛔ بلاک‌شده (محدودیت مدل/کیفیت ورودی) | `gemini-3.1-flash-lite` و `gemini-3.5-flash` روی تصویر کامل، کراپ متمرکز و مقایسه کنار هم همگی «یکسان» گفتند؛ مدل‌های قوی‌تر 503/تایم‌اوت/429 بودند |
| 15 | مقایسه با مدل‌های قوی‌تر Gemini (`gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.8-flash`, `gemini-flash-latest`, `gemini-3.1-pro-preview`, `gemini-4-hydrogen`) | گام ۳ / ADR-037 | `.env` (`FRAUDGUARD_VLM_MODEL`) | ⛔ بلاک‌شده موقت (سرویس/سهمیه) | 2026-12-17: `gemini-3.5-flash` فقط یک بار با ~60s پاسخ داد و در تست‌ها کند/ناپایدار بود؛ بقیه 503/timeout/429/404 |
| 16 | تشخیص‌های پیکسلی مکمل: Copy-Move، JPEG Ghost/DCT double compression، ناهمگونی نویز/واریانس محلی، بازبینی font embedding/PDF metadata (در صورت پشتیبانی PDF) | گام‌های بعد از ۶ | `pixel/` (هر کدام detector جدا با تست مصنوعی)؛ PDF خارج از محدوده فعلی (ADR-014) | ⬜ برنامه‌ریزی‌شده (PDF: ➖ خارج از محدوده MVP) | باید هر کدام `WIP=1` و با احتیاط false positive روی اسکن/پیام‌رسان اضافه شوند |
| 17 | مقایسه با قالب/سند مرجع فروشنده: فونت/لوگو/چیدمان/فیلدهای بانکی در برابر فاکتورهای اصیل قبلی همان فروشنده؛ price history و 3-way matching؛ vendor master/registration؛ split invoices، شماره‌های متوالی، تغییر ناگهانی بانک؛ Benford فقط سطح جمعیت | برنامه ریسرچ/گام‌های بعد | نیاز به پایگاه داده مرجع/تاریخچه/CRUD فروشنده (خارج از MVP تک‌سندی فعلی) | ⬜ برنامه‌ریزی‌شده (نیازمند داده/زیرساخت) | طبق منابع پژوهشی؛ برای MVP فعلی فقط قوانین درون‌سندی قابل اجراست |
| 18 | قوانین دامنه‌ای کامل داروخانه/بیمارستان (سقف تعرفه، upcoding/unbundling/duplicate service، تاریخ ویزیت/ترخیص، سازگاری دارو-تشخیص) و تعمیرگاه (ساعت×نرخ، شماره قطعه در برابر برآورد، VIN/پلاک با بیمه‌نامه، مجوز تعمیرگاه، تاریخ حادثه) | گام‌های بعد | `layers/layer4_audit.py` / ماژول قوانین دامنه‌ای + جداول مرجع | ⬜ برنامه‌ریزی‌شده (نیازمند داده مرجع) | پایه ریاضی/سهم بیمه در Phase 2 آمده |
| 19 | ماتریس/types سند و Golden Set: نمونه سالم و تقلب برای هر نوع سند و هر نوع خرابی (فونت، رقم، جمع، تکراری، اسکن، واتساپ، PDF، فارسی/انگلیسی) + ارزیابی precision/recall به‌ازای نوع سند | گام ۹/۱۰/۱۱ / ADR-044/045/046 | `scripts/make_demo_samples.py` (۸ نمونه)، `samples/`، `scripts/evaluate_golden_set.py` (حالت mock و `--real`)، `tests/test_golden_set.py`، `tests/test_demo_samples.py` | ✅ انجام‌شده (mock و real-mode پایه؛ PDF خارج از محدوده MVP) | ۵۴۰ تست سبز؛ ارزیاب آفلاین ۸/۸ پاس؛ خط پایه واقعی Gemini (`gemini-3.1-flash-lite`): ۵/۸ پاس، `flagged_precision=0.8571`، `flagged_recall=1.0` (۳ strict fail: کپی payable در patient_copay نمونه ۰۱، خواندن‌نشدن payable پوشانده‌شده نمونه ۰۳، نبود یافته بصری DIGIT_TAMPERING نمونه ۰۷) — بهبود در گام ۱۲ |
| 20 | سیاست امتیازدهی چندشواهدی/اطمینان: گروه‌های شواهد مستقل، آستانه شاهد برای `reject`، عدم قطعیت/confidence، کالیبراسیون per-type، human-in-the-loop و ثبت دلیل قابل حسابرسی | طراحی/گام‌های بعد | `scoring.py`, `report.py`, `app.py`, `docs/` | ⬜ برنامه‌ریزی‌شده (بخشی: کف‌های Fail-Safe و `L3_NAME_FONT_MISMATCH` اکنون پیاده شده) | نیازمند تصمیم کسب‌وکار درباره سیاست reject/manual و داده کالیبراسیون |
| 21 | OCR/تشخیص گلیف اختصاصی یا مدل فونت‌شناس (بدون آموزش در MVP؛ استفاده از سرویس/مدل آماده یا افزودن وابستگی) | آینده | — | ⬜ برنامه‌ریزی‌شده / نیازمند تصمیم وابستگی | برای تفاوت‌های ظریف فونت در اسکن کم‌کیفیت، مسیر مکمل VLM است؛ اکنون OCR نصب نیست و MVP بدون آموزش مدل است |
| 22 | رفع بلاک تست واقعی روی `tdata`: کاربر باید فایل بریده‌شده `فریده شیری.jpg` (۱۳۵٬۷۵۶ بایت) را آپلود کند نه `Copy` (۶۳۴٬۳۵۶ بایت)؛ آرشیو قدیمی حاوی ۴ ردیف هم‌phash از Copy بود | عملیاتی | `data/archive.json` (gitignored) | ✅ انجام‌شده (پاک‌سازی محلی) | آرشیو قدیمی ۹ ردیفی پیش از probe گام ۸ به `data/archive.backup-20261217.json` پشتیبان‌گیری و سپس خالی شد؛ هر دو فایل gitignored/خصوصی‌اند (الگوی `data/archive.backup-*.json` به `.gitignore` اضافه شد). UI هنوز فیلد `claim_id` ندارد (ADR-041) |
| 23 | ممیزی پرداخت چندجزئی **عمومی و نقش‌محور** برای همه انواع فاکتور: اجزای عمومی `patient_copay`/`non_covered_total` و پذیرش هر تجزیه معتبر (تجزیه subtotal؛ `patient_copay + non_covered_total + tax_and_fees = payable_total`؛ `subtotal - discount + tax_and_fees - insurance_share = payable_total` و...) بدون وابستگی به نام سند/ستون؛ مثال داروخانه فقط یک نمونه است | گام ۵ / ADR-039/040 | `schemas.py` (`patient_copay`, `non_covered_total`), `layers/layer4_audit.py` (معادلات عمومی), `layers/layer3_vlm.py` (prompt نقش‌محور/نرمال‌سازی), `vlm/mock.py` | ✅ انجام‌شده | ۵۰۷ تست سبز؛ ۵ تست پارامتری روی انواع سند؛ probe واقعی subtotal/tax/non_covered/payable را درست گرفت ولی برچسب سهم بیمار/سازمان را جابه‌جا کرد و L4 fail-safe تناقض را گرفت (ردیف 25) |
| 24 | ثبت اصل عمومی‌بودن و بازتعریف گام ۵ به‌صورت نقش‌محور/چندنوعی (نه داروخانه‌محور) | ADR-039 | `DECISIONS.md`, `PROGRESS.md`, `HANDOFF.md`, `ARCHITECTURE.md` | ✅ انجام‌شده | طبق تذکر کاربر؛ مثال داروخانه فقط یکی از حالت‌های معادلات عمومی است |
| 25 | مدیریت جابه‌جایی نقش‌های پرداخت توسط مدل: `gemini-3.1-flash-lite` در probe واقعی `Copy` برچسب‌های «سهم بیمار» (`patient_copay`) و «سهم سازمان» (`insurance_share`) را جابه‌جا می‌کند؛ اکنون L3 بازخوانی نقش‌محور می‌کند و L4 در صورت باقی‌ماندن جابه‌جایی، ابهام `L4_PAYMENT_ROLE_SWAP_SUSPECTED` MEDIUM + کف `MANUAL_REVIEW` صادر می‌کند (نه `L4_TOTAL_MISMATCH` HIGH) | گام ۸ / ADR-043 | `layers/layer3_vlm.py` (`_payment_roles_appear_swapped`, `_extraction_issues`, `_build_quality_repair_prompt`), `layers/layer4_audit.py` (`_payment_role_swap_resolves`, `_payment_role_swap_finding`), `scoring.py` (`_REVIEW_FLOOR_CODES`) | ✅ انجام‌شده (ترمیم مدل کافی نبود؛ ابهام‌سنجی قطعی L4 جایگزین شد) | probe واقعی: `quality_repair` اجرا شد ولی مدل نقش‌ها را جابه‌جا نگه داشت؛ L4 ابهام MEDIUM داد، `math_ok=True`، تصمیم `manual_review/medium/38.4` (قبلاً `reject/high/49.2`)؛ مقادیر خام بازنویسی نشدند. بهبود خودِ نقش‌خوانی مدل (یا مدل قوی‌تر) همچنان در گام ۱۱/مقایسه مدل‌ها دنبال می‌شود |
| 26 | تشخیص متادیتای ویرایشگرهای Paint: Paint.NET (`Software=Paint.NET v...` در EXIF/PNG tEXt/eXIf) و Windows Paint AI (`com.microsoft.invismark.1` در مانیفست C2PA/چانک caBX)؛ MS Paint کلاسیک نشانه متادیتایی اختصاصی ندارد | گام ۱۰ / ADR-045 | `layers/layer1_metadata.py` (`_EDITOR_MARKERS`), `tests/test_layer1_metadata.py` | ✅ انجام‌شده | ۳ تست جدید؛ `Paint` عمومی عمداً اضافه نشد (مثبت کاذب)؛ خروجی MS Paint کلاسیک همان `stripped_unknown`/`L1_METADATA_MISSING` را می‌گیرد |
| 27 | حالت ارزیابی واقعی VLM (`--real`) در ارزیاب Golden Set + آرتیفکت ماندگار (`artifacts/golden_set_artifacts/<case>/golden-<case>/`) + خطای ماسک‌شده و ثبت خط پایه واقعی Gemini روی ۸ نمونه | گام ۱۱ / ADR-046 | `scripts/evaluate_golden_set.py` (`mode`, `settings`, `artifacts_dir`, `--real/--model/--artifacts`, `runner_error` ماسک‌شده), `tests/test_golden_set.py` | ✅ انجام‌شده | ۵۴۰ تست سبز؛ mock ۸/۸؛ واقعی ۵/۸ با precision ۰٫۸۵۷۱ و recall ۱٫۰؛ خروجی `artifacts/golden_set_real_results.json` (gitignored)؛ `--real` بخشی از CI نیست |

## گزارش اجرای تست‌ها

| تاریخ | دستور | نتیجه | توضیح |
|---|---|---|---|
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **4 passed** in 5.75s | F1: smoke + config (defaults, env override, invalid value) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F1 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **22 passed** in 0.41s | F2: +۱۸ تست قرارداد (round-trip، strictness، validator‌ها) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F2 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **39 passed** in 1.82s | F3: +۱۷ تست imaging (بارگذاری، EXIF orientation، pHash، همینگ) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F3 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **50 passed** in 1.43s | F4: +۱۱ تست archive (اتمیک، خرابی، هم‌زمانی) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F4 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **57 passed** in 1.89s | F5: +۷ تست لایه ۰ (تاری، آرشیو، تکراری، آستانه) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F5 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **71 passed** in 1.98s | F6: +۱۴ تست لایه ۱ (EXIF/XMP، نشانه‌ها، پیام‌رسان، زمان) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F6 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **71 passed** in 1.81s | F7: بازبینی اسناد و بستن قدم ۱ (بدون کد جدید) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | F7 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **93 passed** in 1.76s | G1: +۲۲ تست قرارداد لایه ۲ (Hotspot، PixelForensicsResult، Layer2Report) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G1 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **96 passed** in 10.46s | G2: +۳ تست قرارداد detector (ABC، subclass ناقص، detector کامل) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G2 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **104 passed** in 1.77s | G3: +۸ تست ELA (heatmap، وصله دست‌کاری‌شده، قطعیت، تصویر یکنواخت، ورودی نامعتبر) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G3 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **112 passed** in 2.00s | G4: +۸ تست SRM (heatmap، وصله دست‌کاری‌شده، قطعیت، یکنواخت، ورودی نامعتبر) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G4 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **119 passed** in 1.83s | G5: +۷ تست fusion (دو قله، توافق detectorها، سقف ۵، NMS با IoU، مؤلفه ریز، صفر، عدم تطابق shape) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G5 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **130 passed** in 1.98s | G6: +۱۱ تست لایه ۲ (تصویر سالم، وصله دست‌کاری‌شده، overlay قرمز، run_id نامعتبر×۶، detector تزریقی MEDIUM، detector ناقص) + `artifacts_dir` در تست config |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G6 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **130 passed** in 1.88s | G7: بازبینی اسناد و بستن قدم ۲ (بدون کد جدید) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | G7 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **144 passed** in 1.86s | H1: +۱۴ تست قرارداد لایه ۳ (پیش‌فرض‌ها، round-trip با Decimal، strictness، Decimal نامعتبر، latency منفی، extraction=None برای ERROR) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | H1 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **148 passed** in 2.22s | H2: +۴ تست قرارداد VLM (ABC، subclass ناقص، subclass کامل، VLMError) + ۶ فیلد `vlm_*` در تست config |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | H2 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **155 passed** in 6.30s | H3: +۷ تست `MockVLMClient` (JSON معتبر، قطعیت، تمایز بایت‌ها، metadata، sidecar، خطای خواندن sidecar، سازگاری جمع/ضرب `Decimal`) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | H3 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **165 passed, 1 deselected** in 13.15s | H4: +۹ تست `OpenAICompatibleVLMClient` (درخواست/base64، content=None، خطای SDK، پارامتر خالی، ساخت SDK، همگام‌بودن requirements) + تست `.env` در config؛ تست integration به‌صورت پیش‌فرض deselected |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | H4 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -m integration -v` | **1 passed, 165 deselected** in 7.08s | H4: تست واقعی endpoint سازگار OpenAI در Gemini با مدل `gemini-4-hydrogen` از `.env` (کلید افشا نشد) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **175 passed, 1 deselected** in 4.41s | H5: +۱۰ تست لایه ۳ (موفق با mock، code fence، ترمیم JSON خراب، ترمیم نقض اسکیما، شکست ترمیم، `VLMError` بدون ترمیم، خطا در ترمیم، محتوای prompt/context، عدم context، bytes خالی) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | H5 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -m integration -v` | **1 skipped, 175 deselected** in 2.15s | تغییر `.env` محلی به Groq (`https://api.groq.com/openai/v1`، `qwen/qwen3.8-27b`، `vlm_mock_mode=false`)؛ بدون کلید API، تست integration طبق طراحی skip شد؛ ۱۷۵ تست عادی و ruff پاک ماندند |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -m integration -v` | **1 passed, 175 deselected** in 7.72s | H6: بازگشت `.env` به Gemini (`gemini-4-hydrogen`) و تست واقعی موفق endpoint سازگار OpenAI (کلید افشا نشد) |
| 2026-12-17 | probe دستی لایه ۳ روی JPEG فاکتورمانند ۶۰۰×۸۰۰ | `status=ok`، `latency_ms=6797` | H6: استخراج ۲ ردیف، `declared_total=348000`، تاریخ/مهر/دست‌نویس خوانده شد و روایت فارسی برگشت (بخشی از pytest نیست) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **200 passed, 1 deselected** in 3.19s | I1: +۲۵ تست `persian.py` (نرمال‌سازی ارقام/حروف، پارس مبلغ با جداکننده/واحد/ممیز، پارس تاریخ شمسی معتبر/نامعتبر، قالب‌بندی فارسی) + وابستگی `jdatetime 6.1.1` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | I1 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **215 passed, 1 deselected** in 11.83s | I2: +۱۵ تست قرارداد `Layer4Report`/`AnalysisReport`/`RiskLevel`/`Decision` و تنظیمات وزن/آستانه |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | I2 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **231 passed, 1 deselected** in 3.38s | I3: +۱۶ تست ممیزی لایه ۴ (سند سالم، ناسازگاری ردیف/جمع/ادعا، تلورانس، مقادیر غیرمثبت، تاریخ نامعتبر/آینده/قدیمی/ناهمخوان، SKIPPED، سریال‌سازی) + `max_invoice_age_days` در config |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | I3 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **258 passed, 1 deselected** in 3.42s | ADR-020: +۲۷ تست پشتیبانی جهانی (تاریخ میلادی/شمسی معادل، تشخیص تقویم، تاریخ میلادی آینده/نامعتبر/قدیمی، ارقام لاتین و واحدهای بین‌المللی؛ +۳ assert در prompt لایه ۳) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | ADR-020 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **288 passed, 1 deselected** in 3.42s | I4: +۳۰ تست `scoring.py` (وزن پایه/ویرایش‌شده/پاک‌شده، حذف و بازنرمال‌سازی لایه error/skipped، L1 ناموجود، پنالتی تکراری، تاری، همه لایه‌ها ناموجود، مرز آستانه‌ها، تنظیمات سفارشی، clamp ۱۰۰، حفظ فیلدهای ممیزی) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | I4 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **312 passed, 1 deselected** in 3.17s | I5: +۲۴ تست `ReportComposer` (گزارش سالم، ترتیب یافته‌ها، ناسازگاری/تاریخ، مقادیر انجام‌نشده، یادداشت خطای لایه، روایت VLM، برچسب‌های متادیتا/تصمیم/ریسک، قالب امتیاز، claim_id، قطعیت و عدم جهش ورودی) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | I5 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **337 passed, 1 deselected** in 4.62s | I6: +۲۴ تست `pipeline.run_analysis` (E2E سالم/تأیید، ورودی مسیر/بایت، ناسازگاری→بررسی دستی، تکراری→پنالتی+کف تصمیم، تاری→کف تصمیم، خطای VLM→بازنرمال‌سازی وزن، خطای ایزوله هر ۵ لایه، mock پیش‌فرض بدون شبکه، ساخت کلاینت واقعی از تنظیمات، خطای پیکربندی، context/mime، ورودی/run_id نامعتبر بدون اثر جانبی، تنظیمات امتیازدهی، آرشیو تزریقی) + ۱ تست گزارش برای خطای متادیتا |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | I6 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **340 passed, 1 deselected** in 19.60s | J1: +۲ تست config (تم تیره TOML، اعلام `streamlit>=1.40` در requirements/pyproject) + ۱ تست smoke با `AppTest` (اجرای `app.py` بدون exception، CSS RTL، فونت وزیرمتن/Tahoma و CDN، هدر «ابزار کمک‌تصمیم») |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | J1 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest tests/test_app.py -q` | **13 passed, 1 failed** | J2: اجرای اول تست‌های تب کارشناس؛ یک تست به‌دلیل تطبیق اشتباه رشته `fg-card` با CSS سراسری در assert شکست خورد (اصلاح assert به `class="fg-card`) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest` | **354 passed, 1 deselected** in 7.35s | J2: +۱۴ تست `test_app.py` (پارس مبلغ/تاریخ با ارقام فارسی/عربی/لاتین و شمسی/میلادی، `build_request`، فهرست نمونه‌ها، `build_settings` با نادیده‌گرفتن `.env`، کارت تصمیم برای هر ۴ تصمیم، سقف ۳ یافته و escape، مسیر overlay؛ و ۵ سناریوی `AppTest` با mock واقعی: آپلود کامل با اطلاعات ادعا، انتخاب نمونه، نبود نمونه، تصویر نامعتبر بدون اثر جانبی، مبلغ نامعتبر) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | J2 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest tests/test_app.py tests/test_smoke.py -q` | **24 passed** | J3: اجرای اول تست‌های به‌روزشده J2/J3 (۲۲ تست `test_app` + ۲ تست smoke) بدون خطا |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **362 passed, 1 deselected** in 9.19s | J3: +۸ تست جدید در `test_app.py` (حذف فیلدهای ادعا، provider/preset، `build_session_settings`، عدم افشای کلید، جدول‌های آزمایشگاه/آرشیو، سناریوهای AppTest: UI اولیه، آپلود کامل با تب آزمایشگاه و JSON بدون کلید، انتخاب نمونه + ماندگاری/پاک‌شدن نتیجه، حالت واقعی بدون کلید، کنترل‌های سایدبار، گزارش تزریقی آزمایشگاه، هشدار آرشیو خراب) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | J3 |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest tests/test_app.py -o addopts="-m 'not integration'" -q` | **18 passed, 2 failed** | J3-fix: اجرای اول تست‌های بازنویسی‌شده؛ دو assert فهرست کارت‌های یافته به‌جای `item.value` روی خود آبجکت `Markdown` بررسی می‌شد (اصلاح شد) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **366 passed, 1 deselected** in 9.64s | J3-fix (ADR-027): +۴ تست `test_logs.py`، بازنویسی `test_app.py` (۲۰ تست شامل سناریوی واقعی EXIF Photoshop + VLM اسکریپت‌شده، آپلود تکراری/آرشیو، `.env` واقعی و ناقص، عدم درز کلید، لاگ traceback)؛ +۱ تست config (`missing_vlm_fields` و `log_dir`)؛ +۱ تست vlm (پیام دقیق متغیرهای غایب)؛ به‌روزرسانی `test_pipeline_e2e.py`/`test_smoke.py` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | J3-fix |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **378 passed, 1 deselected** in 25.68s | J3-fix-2 (ADR-028): +۱۲ تست جدید/به‌روزشده — کف REJECT برای سه کد تناقض عددی، برچسب دست‌کاری در detail/evidence، کالیبراسیون fusion (آستانه مطلق ۰٫۴۵، حذف قله SRM-only، سقف ۳، NMS، حفظ پچ بازذخیره‌شده q90)، L2 تزریقی MEDIUM ۴۸، نرمال‌سازی مبالغ قالب‌دار L3 بدون ترمیم + ترمیم برای رشته نامعتبر، `report.json` منطبق و بدون کلید، context بدون شمارش ناحیه مشکوک، رگرسیون scripted شبیه `tdata` (مبالغ کامادار و صفر حذف‌شده → REJECT) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | J3-fix-2 (ADR-028) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -m integration -v` | **1 passed, 378 deselected** in 3.77s | J3-fix-2: تست واقعی provider سازگار OpenAI با Groq (`qwen/qwen3.8-27b`) از `.env` (کلید افشا نشد) |
| 2026-12-17 | probe دستی `run_analysis` روی `tdata/images (1).jpg` و `tdata/images (2).jpg` با Groq | تصویر ۱: `approve`/low/18.9؛ تصویر ۲: `reject`/medium/29.7؛ L2 هر دو `pixel_risk=0` بدون هات‌اسپات | J3-fix-2: اجرای واقعی (بخشی از pytest نیست؛ `tdata/` خصوصی و gitignored است)؛ مبالغ کامادار بدون ترمیم پارس شدند، تصویر ۲ با `L4_TOTAL_MISMATCH` و کف حکم رد شد؛ تصویر ۱ به‌خاطر خواندن VLM و ردیف بدون مقدار در جمع کل تأیید شد (محدودیت در ADR-028 ثبت شد) |
| 2026-12-17 | بازبینی `logs/fraudguard.log` و `artifacts/<run_id>/report.json` برای دو اجرای `tdata` | ریشه‌یابی شد | مستندسازی در `docs/PENDING_FIXES.md`: (۱) VLM ارقام را هم‌خوان/اشتباه خواند، (۲) ردیف null بررسی جمع را حذف کرد، (۳) `declared_total` قابل پرداخت با جمع اقلام قبل مالیات مقایسه می‌شود، (۴) `approve` با `math_ok=False` و گزارش «ناسازگار» ممکن است؛ برنامه P0/P1/P2 ثبت شد |
| 2026-12-17 | مستندسازی + README عمومی + انتشار GitHub | بدون کد جدید؛ ۳۷۸ تست سبز و ruff پاک حفظ شد | افزودن `README.md` با عنوان عمومی «MVP Vision» (فقط راهنمای اجرا روی سیستم دیگر) و `docs/PENDING_FIXES.md`؛ پوش به `https://github.com/AmiraliFirouzi/mvp-vision` (عمومی)؛ `tdata/`/`.env`/`logs/`/`artifacts/` خارج از گیت |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **392 passed, 1 deselected** in 11.81s | Phase 1 (P0، ADR-029): کف `manual_review` برای `layer3=error`/`layer4=skipped|error`/`math_ok|date_valid=False`/کدهای ناقص، ردیف توضیحی همه-null در جمع ۱۱ ردیف معتبر → `L4_TOTAL_MISMATCH`، `L4_EXTRACTION_INCOMPLETE` برای ردیف نیمه‌کاره/همه-خالی، متن دقیق گزارش برای مقدار صفر، E2E خطای ۴۲۹ → `manual_review` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | Phase 1 (ADR-029) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **411 passed, 1 deselected** in 9.78s | Phase 2 (P1، ADR-030): `DocumentType` و فیلدهای مالی چندسطحی، نسخه داروخانه سالم/دست‌کاری‌شده، فاکتور مالیات‌دار سالم، معادله جایگزین، ناسازگاری سهم ردیف، گزارش پلیس → `manual_review`، نرمال‌سازی مبالغ جدید L3، خروجی جدید Mock، کف حکم سند غیرمالی و رد با جعل HIGH |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | Phase 2 (ADR-030) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **425 passed, 1 deselected** in 10.08s | Phase 3 (P1، ADR-031): `VisualAnomaly` و تبدیل به `L3_*`، prompt ضدتصحیح و چک‌لیست بصری، context کامل L0+L1+L2 (EXIF/editor markers/پیام‌رسان/ناهنجاری زمانی + pixel_risk و موقعیت hotspot)، `vlm_max_tokens=2048`/timeout 60، اثر مستقیم L3 در امتیاز و کف `manual_review`، رگرسیون scripted لکه سفید Paint |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | Phase 3 (ADR-031) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **440 passed, 1 deselected** in 9.53s | Phase 4 (P2، ADR-032): `DocumentErasureDetector` روی کاغذ عکس‌برداری‌شده با وصله تخت ۲۰×۱۵ Paint، صفر ماندن روی سند دیجیتال/چاپی تمیز و کاغذ تمیز، ادغام سه‌سیگناله با `method="erasure"`، آستانه ۰٫۴۰ سخت‌گیرانه، فیلتر نوار باریک نسبت ابعاد > ۱۰ و عدم تطابق shape |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | Phase 4 (ADR-032) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **444 passed, 1 deselected** in 10.14s | Phase 5 (P2، ADR-033): `L1_THUMBNAIL_MISMATCH` (HIGH) برای thumbnail متفاوت EXIF و بدون یافته برای thumbnail یکسان؛ فیلدهای خالی پیش‌فرض ادعا + parse مبلغ/تاریخ در `app.py` + سناریوی AppTest مبلغ ادعای مغایر → `L4_CLAIM_TOTAL_MISMATCH`، `reject` و «مشکوک به تقلب» |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | Phase 5 (ADR-033) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **449 passed, 1 deselected** in 11.38s | Phase 6 (J4+J6، ADR-034): ۴ نمونه دمو + sidecar در `samples/`؛ `01` approve/risk 0، `02` reject (Photoshop + line mismatch)، `03` reject (erasure hotspot + `L3_WHITE_OUT_ERASE` + `L4_TOTAL_MISMATCH`؛ کرنل median ۵۱)، `04` manual_review (police_report)؛ بازتولیدپذیری بایت‌به‌بایت اسکریپت |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | Phase 6 (ADR-034) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **470 passed, 1 deselected** in 12.09s | گام ۱ ارتقا (ADR-035): `detect_digit_scripts` (۹ حالت)، فیلدهای خام `holder_name`/`national_id_raw` در schema/prompt/mock، `L4_NUMERAL_SCRIPT_MISMATCH` (HIGH) برای کد ملی فارسی در برابر تاریخ/شماره فاکتور لاتین و اختلاط در یک فیلد، `L4_NATIONAL_ID_INVALID` (MEDIUM) برای چهار حالت نامعتبر و کد ملی معتبر بدون یافته، کف `manual_review` در scoring، E2E scripted |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۱ ارتقا (ADR-035) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -m integration -v` | **1 passed, 470 deselected** in 4.00s | تست واقعی Gemini پس از سوئیچ `.env` به `gemini-3.1-flash-lite` (کلید افشا نشد)؛ مدل‌های `gemini-4-hydrogen` (timeout/503) و `gemini-2.5-flash` (404) روی این endpoint پاسخ ندادند |
| 2026-12-17 | probe واقعی `run_analysis` روی `samples/01_pharmacy_clean.jpg` با Gemini | `layer3.status=ok`، `model=gemini-3.1-flash-lite`، `latency_ms=2312`، `decision=approve`، `risk_score=0.0`، `findings=[]` | گام ۱ ارتقا (ADR-035): بخشی از pytest نیست؛ بررسی اتصال واقعی مدل و سلامت طرح JSON جدید |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **479 passed, 1 deselected** in 12.72s | گام ۲ ارتقا (ADR-036): پذیرش کدهای `NAME_FONT_MISMATCH`/`NUMERAL_SCRIPT_INCONSISTENCY`، تبدیل به `L3_*` HIGH، کف `MANUAL_REVIEW` برای ۵ کد بالای لایه ۳ و رد سند غیرمالی با جعل HIGH، رگرسیون scripted نام/کد ملی فارسی + دو anomaly بصری + جمع برابر → عدم `approve` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۲ ارتقا (ADR-036) |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`) روی `samples/01` و `samples/03` | ۰۱: `layer3 ok`، `approve`، `risk=9.0`، `L3_STAMP_SIGNATURE_SUSPICIOUS` medium؛ ۰۳: `layer3 ok`، `manual_review`، `risk=24.47`، `L2_SUSPICIOUS_REGION` high + `L3_WHITE_OUT_ERASE` high | گام ۲ (ADR-036): بخشی از pytest نیست؛ تأیید سلامت prompt/طرح JSON جدید با مدل واقعی |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **490 passed, 1 deselected** in 13.72s | گام ۳ ارتقا (ADR-037): ۱۱ تست `tests/test_typography.py` (سگمنت خطوط/حذف خطوط جدول، شیت/جفت PNG، تشخیص و رد حالت‌های نامعتبر/VLMError، پاس لایه ۳، یکپارچه pipeline) + ۲ به‌روزرسانی `test_config` برای `vlm_typography_check` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۳ ارتقا (ADR-037) |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`) — `inspect_identity_typography` روی سند مصنوعی با تفاوت واضح فونت | `L3_NAME_FONT_MISMATCH` HIGH: `holder_line=1`، `reference_line=2`، `same_size=False`، `same_weight=False`، `difference=multiple`، `confidence=1.0` | گام ۳ (ADR-037): بخشی از pytest نیست؛ تأیید عملکرد پاس متمرکز با مدل واقعی |
| 2026-12-17 | probe واقعی `run_analysis` روی `tdata/فریده شیری.jpg` با پاس تایپوگرافی فعال | `layer3 ok`، `latency_ms=46203`، `decision=manual_review`؛ یافته‌ها: `L3_NUMERAL_SCRIPT_INCONSISTENCY` high، `L3_FONT_MISMATCH` medium (تاریخ/ساعت)، `L1_METADATA_MISSING` medium، `L4_EXTRACTION_INCOMPLETE` medium، `L4_NATIONAL_ID_INVALID` medium؛ بدون `L3_NAME_FONT_MISMATCH` | گام ۳ (ADR-037): محدودیت مدل/کیفیت تصویر برای تفاوت ظریف فونت؛ بلاک در رجیستر وضعیت ثبت شد |
| 2026-12-17 | بررسی مدل‌های Gemini روی endpoint فعلی | `gemini-3.1-flash-lite` سالم و سریع؛ `gemini-3.5-flash` پاسخ کند (~37–60s)؛ `gemini-3.5-flash-lite`/`gemini-3.8-flash`/`gemini-flash-latest`/`gemini-flash-lite-latest` → 503؛ `gemini-4-hydrogen` → timeout/503؛ `gemini-2.5-flash`/`gemini-2.5-pro` → 404؛ `gemini-3.1-pro-preview` → 429 | بخشی از pytest نیست؛ مدل فعال `gemini-3.1-flash-lite` است |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **497 passed, 1 deselected** in 14.11s | گام ۴ ارتقا (ADR-038): ۷ تست جدید/به‌روزرسانی — عبارات قرارداد ستون‌ها/null در prompt، ترمیم موفق zero-price و کمیت متوالی، حفظ پاسخ معتبر در خطای VLM/JSON ترمیم کیفیت، یافته `L3_AMOUNT_DISAGREEMENT` در ترمیم ناموفق، تشخیص کپی ستون سهم در `line_total`، کف `MANUAL_REVIEW` در `scoring` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۴ ارتقا (ADR-038) |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، `vlm_typography_check=False`) روی `tdata/فریده شیری - Copy.jpg` | `layer3 ok`، `latency_ms≈8734`، `issues_remaining=[]`، هر ۱۰ ردیف `unit_price=None`/`line_total=None` و سهم‌ها در `insurance_share`/`patient_share`؛ یافته‌های L3: مهر مشکوک high + ناهمگونی خط ارقام high؛ فقط یک `L4_TOTAL_MISMATCH` باقی (شکاف فرمول سه‌جزئی داروخانه)، `decision=reject`، `risk=49.2` | گام ۴ (ADR-038): بخشی از pytest نیست؛ حذف ۱۴ یافته کاذب `L4_LINE_TOTAL_MISMATCH` و یافته‌های non-positive نسبت به اجرای قبل |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **507 passed, 1 deselected** in 13.95s | گام ۵ ارتقا (ADR-039/040): ۱۰ تست جدید/به‌روزرسانی — فیلدهای `patient_copay`/`non_covered_total` در schema/prompt/mock/normalization، تست پارامتری پرداخت چندجزئی سالم برای ۵ نوع سند، دست‌کاری payable/subtotal و بررسی فرمول بدون subtotal |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۵ ارتقا (ADR-040) |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، `vlm_typography_check=False`) روی `Copy` پس از گام ۵ | `layer3 ok`، `latency_ms≈5844`؛ `subtotal=85,979,300`، `tax=336,000`، `non_covered=43,559,400`، `declared=payable=55,926,847` درست؛ اما `insurance_share=12,031,447` و `patient_copay=30,388,453` جابه‌جا؛ `L4_TOTAL_MISMATCH` HIGH، `decision=reject`، `risk=49.2` | گام ۵ (ADR-040): بخشی از pytest نیست؛ معادلات عمومی سالم‌اند اما نقش‌خوانی مدل روی این سند نیازمند بهبود است (ردیف 25 رجیستر) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **515 passed, 1 deselected** in 12.87s | گام ۶ ارتقا (ADR-041): ۸ تست جدید/به‌روزرسانی — `claim_id` در آرشیو و سازگاری نسخه قدیمی، `exclude_claim_id` در `find_similar`، ثبت/عدم ثبت L0، تکرار claim متفاوت با پنالتی، ارسال مجدد همان claim بدون تکراری و با یک رکورد، ارسال بدون claim_id با یک کاندید و بدون انباشت، عدم آرشیو تحلیل ناموفق VLM، به‌روزرسانی تست اپ |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۶ ارتقا (ADR-041) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **522 passed, 1 deselected** in 14.67s | گام ۷ ارتقا (ADR-042): ۷ تست جدید — trace در L3 (main/quality_repair/error) و تایپوگرافی (locator/comparator)، آرتیفکت `vlm_raw.json` با ساختار کامل و ماسک سکرت/AIza/api_key=، ثبت error ماسک‌شده در خطای VLM، تست آفلاین `compare_vlm_models.py` (ایزوله‌بودن آرشیو، عدم درز کلید، ماسک خطا) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۷ ارتقا (ADR-042) |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **529 passed, 1 deselected** in 13.12s | گام ۸ ارتقا (ADR-043): ۶ تست جدید — ترمیم موفق/ناموفق جابه‌جایی نقش‌ها در L3 و بررسی prompt، نقش درست بدون ترمیم، سه تست L4 (ابهام با subtotal، شاخه split بدون subtotal، جابه‌جایی حل‌نشده → `L4_TOTAL_MISMATCH`)، کف `MANUAL_REVIEW` در scoring |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۸ ارتقا (ADR-043) |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، `vlm_typography_check=True`) روی `Copy` پس از گام ۸ (آرشیو موقت ایزوله) | `calls=[main, quality_repair, typography_locator, typography_comparator]`؛ مدل در بازخوانی هم `insurance_share=12,031,447`/`patient_copay=30,388,453` را جابه‌جا نگه داشت؛ یافته‌ها: `L3_STAMP_SIGNATURE_SUSPICIOUS` high، `L1_METADATA_MISSING` medium، `L3_AMOUNT_DISAGREEMENT` medium، `L4_PAYMENT_ROLE_SWAP_SUSPECTED` medium، `L4_NATIONAL_ID_INVALID` medium؛ `math_ok=True`؛ `decision=manual_review`، `risk_level=medium`، `risk_score=38.4` | گام ۸ (ADR-043): بخشی از pytest نیست؛ `L4_TOTAL_MISMATCH` HIGH حذف شد و به‌جای آن ابهام نقش شفاف گزارش شد؛ مقادیر استخراج‌شده تغییر نکردند |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **533 passed, 1 deselected** in 16.59s | گام ۹ ارتقا (ADR-044): ۴ تست جدید — `test_golden_set.py` (اجرای CLI/ارزیاب ۶/۶ پاس، متریک‌های by_document_type/precision/recall، نقش جابه‌جا بدون `L4_TOTAL_MISMATCH`، تشخیص مورد انتظار غلط با failures/metrics) و ۲ تست نمونه‌های انگلیسی در `test_demo_samples.py` |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۹ ارتقا (ADR-044) |
| 2026-12-17 | `.\.venv\Scripts\python.exe scripts\evaluate_golden_set.py` | `{"total": 6, "passed": 6, "pass_rate": 1.0, "flagged_precision": 1.0, "flagged_recall": 1.0}` | گام ۹ (ADR-044): ارزیاب آفلاین Golden Set روی ۶ نمونه؛ خروجی پیش‌فرض `artifacts/golden_set_results.json` (gitignored) |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، آرشیو موقت) روی `05_english_general_invoice_clean.jpg` | `document_type=general_invoice`؛ همه نقش‌ها/مبالغ درست (`700,000`/`300,000`/`400,000`/`760,000`)؛ `math_ok=True`؛ تنها یافته `L3_ALIGNMENT_ANOMALY` medium؛ `decision=approve`، `risk_level=low`، `risk_score=9.0` | گام ۹ (ADR-044): بخشی از pytest نیست؛ خوانش نقش‌محور انگلیسی/میلادی سالم بود |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، آرشیو موقت) روی `06_english_invoice_roles_swapped.jpg` | مدل مقادیر چاپی را خواند (`insurance_share=300,000`، `patient_copay=700,000`)؛ بازخوانی کیفیت اجرا شد و مقادیر حفظ شدند؛ یافته‌ها `L3_STAMP_SIGNATURE_SUSPICIOUS` high، `L3_AMOUNT_DISAGREEMENT` medium، `L4_PAYMENT_ROLE_SWAP_SUSPECTED` medium؛ `math_ok=True`؛ `decision=manual_review`، `risk_level=medium`، `risk_score=30.75` | گام ۹ (ADR-044): بخشی از pytest نیست؛ مسیر ابهام نقش (ADR-043) روی سند انگلیسی واقعی هم بدون `L4_TOTAL_MISMATCH` عمل کرد |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **538 passed, 1 deselected** in 17.94s | گام ۱۰ ارتقا (ADR-045): ۵ تست جدید — نشانه‌های Paint.NET (EXIF/PNG) و `com.microsoft.invismark.1` در `test_layer1_metadata.py`؛ نمونه‌های واتساپ/دست‌کاری رقم و گواهی پزشکی با فونت ناهمگون در `test_demo_samples.py`؛ به‌روزرسانی `test_golden_set.py` به ۸ مورد |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۱۰ ارتقا (ADR-045) |
| 2026-12-17 | `.\.venv\Scripts\python.exe scripts\evaluate_golden_set.py` | `{"total": 8, "passed": 8, "pass_rate": 1.0, "flagged_precision": 1.0, "flagged_recall": 1.0}` | گام ۱۰ (ADR-045): ارزیاب آفلاین Golden Set، ۸ نمونه/۸ مورد با نوع سند جدید `medical_certificate` |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، آرشیو موقت) روی `07_whatsapp_pharmacy_digit_tamper.jpg` | `metadata_state=stripped_messenger`، `document_type=medical_prescription`، `math_ok=False`؛ یافته‌ها `L4_TOTAL_MISMATCH` high، `L3_PRICE_UNREALISTIC` medium، `L1_METADATA_STRIPPED_MESSENGER` low؛ `decision=reject`، `risk_level=medium`، `risk_score=39.6` | گام ۱۰ (ADR-045): بخشی از pytest نیست؛ مدل در این probe `DIGIT_TAMPERING` بصری را اعلام نکرد ولی ناسازگاری جمع و نشانه واتساپ درست تشخیص داده شد |
| 2026-12-17 | probe واقعی Gemini (`gemini-3.1-flash-lite`، آرشیو موقت) روی `08_medical_certificate_font_mismatch.jpg` | `metadata_state=intact`، `document_type=medical_certificate`، `math_ok=True`؛ یافته‌ها `L3_STAMP_SIGNATURE_SUSPICIOUS` high، `L3_NAME_FONT_MISMATCH` high، `L4_NON_FINANCIAL_DOCUMENT` info؛ `decision=reject`، `risk_level=low`، `risk_score=15.0` | گام ۱۰ (ADR-045): بخشی از pytest نیست؛ مدل فونت نام ناهمگون و سند غیرمالی را روی نمونه واقعی تشخیص داد و قاعده رد سند غیرمالی با جعل HIGH اعمال شد |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m pytest -o addopts="-m 'not integration'" -q` | **540 passed, 1 deselected** in 18.37s | گام ۱۱ ارتقا (ADR-046): ۲ تست جدید در `test_golden_set.py` — حالت real با runner جعلی (تنظیمات واقعی، `client=None`، آرتیفکت ماندگار، آرشیو ایزوله) و ماسک‌شدن خطای runner/عدم درز سکرت |
| 2026-12-17 | `.\.venv\Scripts\python.exe -m ruff check .` | All checks passed | گام ۱۱ ارتقا (ADR-046) |
| 2026-12-17 | `.\.venv\Scripts\python.exe scripts\evaluate_golden_set.py --real --output artifacts\golden_set_real_results.json` | `{"mode":"real","model":"gemini-3.1-flash-lite","total":8,"passed":5,"pass_rate":0.625,"flagged_precision":0.8571,"flagged_recall":1.0}` (exit 1) | گام ۱۱ (ADR-046): خط پایه واقعی؛ پاس‌ها: auto_repair 58.5 reject، police manual_review، english clean approve 9.0، english role_swap manual_review 30.75، medical_certificate reject 15.0؛ ناموفق‌ها: pharmacy_clean (کپی payable در patient_copay → L4_TOTAL_MISMATCH، reject 26.25)، hospital_paint (payable پوشانده‌شده را نخواند → manual_review 24.47 بدون L4_TOTAL_MISMATCH)، whatsapp_pharmacy (یافته بصری DIGIT_TAMPERING را نداد ولی L4_TOTAL_MISMATCH گرفت → reject 39.6)؛ آرتیفکت‌ها در `artifacts/golden_set_artifacts/` (gitignored) |

> پس از هر قدم، یک ردیف جدید با خروجی خلاصه pytest اضافه شود (تعداد passed/failed و زمان).
