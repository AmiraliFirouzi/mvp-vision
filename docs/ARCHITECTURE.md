# معماری سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه

| | |
|---|---|
| نسخه سند | `0.55` — مهاجرت به طرح جدید بدون آموزش (ADR-050..078: … + API عمومی/داخلی، ذخیرهٔ سند و بازخورد تیم + افزونهٔ اختیاری DocTamper/DTD با ارزیابی منفی و پیش‌فرض خاموش + بازطراحی داشبورد سه‌تبی مشتری/کارشناس/فنی)؛ تاریخچهٔ معماری پیاده‌شده تا گام ۱۴ (ADR-049) |
| آخرین به‌روزرسانی | 2026-12-18 |
| وضعیت پیاده‌سازی | [`PROGRESS.md`](./PROGRESS.md) |
| تصمیم‌های معماری | [`DECISIONS.md`](./DECISIONS.md) |
| سند تحویل سشن | [`HANDOFF.md`](./HANDOFF.md) |

> این سند **نقشه** است، نه گزارش پیشرفت. اگر این سند با `PROGRESS.md` تناقض داشت، `PROGRESS.md` وضعیت واقعی را نشان می‌دهد و این سند باید اصلاح شود.
>
> **به‌روزرسانی 2026-12-18 (ADR-050):** سند `insurance-fraud-zero-training-mvp-plan.md` (محیط محلی: `C:\Users\ASUS\.opencode\plan\`) مرجع اصلی طرح جدید است: سامانهٔ آنلاین بلادرنگ بدون آموزش با ترتیب کلاسیک‌ها ← VLM-A (استخراج خنثی) ← ممیزی پایتون ← `EvidencePackage` ← VLM-B (تحلیل جامع) ← موتور سیاست (`policy.py`) ← `PublicResult` + `InternalResult`. بخش‌های زیر معماری پیاده‌سازی‌شدهٔ فعلی را توصیف می‌کنند که مرحله‌به‌مرحله به معماری هدف مهاجرت می‌کند؛ وضعیت مرحله‌ها در `PROGRESS.md` بخش «طرح جدید تشخیص تقلب بدون آموزش» ثبت می‌شود.

## ۱. هدف

بررسی خودکار فاکتورهای بیمه (داروخانه، بیمارستان، آزمایشگاه، تعمیرات و قطعات خودرو) که ممکن است چاپی، حرارتی، دست‌نویس یا سند رسمی ممهور باشند. سامانه سه منبع شواهد مستقل را ترکیب می‌کند:

1. **شواهد قطعی:** جمع اقلام، اختلاف مبالغ، اعتبار تاریخ شمسی — فقط در پایتون.
2. **شواهد جرم‌شناسی فایل و تصویر:** متادیتای EXIF/XMP، امضای باینری نرم‌افزارهای ویرایش، ELA و فیلترهای SRM.
3. **شواهد معنایی:** استخراج ساختاریافته و روایت یک VLM دربارهٔ محتوای سند (مهر، دست‌نویس، تناقض ظاهری).

خروجی نهایی `AnalysisReport` است: امتیاز ریسک ۰–۱۰۰، سطح ریسک، تصمیم پیشنهادی، یافته‌های مستند، نقشه حرارتی نواحی مشکوک و گزارش فارسی ساده برای کارشناس غیرفنی.

**سامانه ابزار کمک‌تصمیم است، نه جایگزین کارشناس.** این جمله در UI و در گزارش نهایی نمایش داده می‌شود.

## ۲. اصول طراحی

| اصل | معنا در این پروژه |
|---|---|
| تفکیک قطعی از احتمالی | جمع اقلام، اختلاف مبالغ و اعتبار تاریخ شمسی فقط با `Decimal` و `jdatetime` در پایتون محاسبه می‌شود. VLM هیچ محاسبه‌ای انجام نمی‌دهد؛ خروجی عددی آن «ادعا» است که لایه ۴ آن را بررسی می‌کند. |
| عمومی‌بودن و نقش‌محوری (ADR-039) | قوانین پایه برای همه انواع فاکتور (پزشکی/داروخانه/بیمارستان/تعمیرگاه/پلیس/عمومی/انگلیسی/فارسی) یکسان‌اند و به نام سند یا عنوان ستون وابسته نیستند؛ نگاشت ستون‌ها بر اساس نقش معنایی انجام می‌شود و `DocumentType` فقط برای قوانین اختیاری/اضافی و زمینه استفاده می‌شود. |
| قرارداد تایپ‌شده | همه ورودی/خروجی بین لایه‌ها در `schemas.py` با Pydantic v2 تعریف می‌شود. بین لایه‌ها `dict` خام رد و بدل نمی‌شود. |
| استقلال لایه‌ها | لایه‌ها به هم import نمی‌کنند؛ تنها نقطه اتصال `pipeline.py` است. هر لایه جداگانه قابل تست است. |
| شکست نرم | خطای یک لایه (مثلاً timeout در VLM) کل تحلیل را از کار نمی‌اندازد: آن لایه `status=error` می‌گیرد و امتیازدهی وزنش را بازتوزیع می‌کند. تنها استثنای سخت، فایل غیرقابل خواندن است. |
| آفلاین کامل | با `mock_mode=True` هیچ درخواست شبکه‌ای زده نمی‌شود و کل تست‌ها بدون API key اجرا می‌شوند. |
| قابلیت تعویض | لایه ۲ پشت `BasePixelForensicsDetector` و لایه ۳ پشت `VLMClient` پنهان است تا در نسخه تولیدی CNNهای Forensic (ADCD-Net/FFDN) یا provider دیگر بدون تغییر بقیه کد جایگزین شوند. |
| بدون آموزش مدل در MVP | هیچ مدلی در این ریپو آموزش نمی‌بیند؛ فقط الگوریتم‌های کلاسیک تصویر + فراخوانی VLM آماده. |
| حداقل وابستگی | هر وابستگی باید توجیه داشته باشد و در `DECISIONS.md` ثبت شود. |

## ۳. جریان داده

```
ورودی کاربر: فایل فاکتور + ادعاهای بیمه‌شده (اختیاری)
        │
        ▼
┌──────────────────────── FraudAnalysisPipeline ────────────────────────┐
│                                                                       │
│  L0 کیفیت/تکرار ──► L1 متادیتا ──► L2 پیکسلی ──► L3 VLM ──► L4 ممیزی │
│  (تاری، pHash)      (EXIF/XMP،      (ELA+SRM،      (استخراج      (ریاضی،  │
│                      امضای باینری)   heatmap)       ساختاریافته)   تاریخ)  │
│        │                 │               │              │             │
│        └─────────────────┴───────┬───────┴──────────────┴─────────────┘
│                                  ▼                                    │
│                 AdaptiveScorer (وزن تطبیقی + امتیاز)                  │
│                                  ▼                                    │
│                 ReportComposer (گزارش فارسی قطعی + روایت VLM)         │
└──────────────────────────────────┬────────────────────────────────────┘
                                   ▼
                        AnalysisReport (Pydantic → JSON)
                                   │
                    ┌──────────────┴───────────────┐
                    ▼                              ▼
        تب کارشناس (خلاصه فارسی)        تب آزمایشگاه (JSON خام، heatmap)
```

ترتیب اجرا اجباری است: لایه ۰ قبل از بقیه، چون اگر فایل خوانده نشود هیچ لایه‌ای معنا ندارد. لایه ۴ همیشه آخر، چون به خروجی لایه‌های ۱ و ۳ نیاز دارد.

### قراردادهای داده

| قرارداد | تولیدکننده | مصرف‌کننده | توضیح |
|---|---|---|---|
| `AnalysisRequest` | UI / CLI | Pipeline | مسیر یا بایت فایل + ادعاهای بیمه‌شده + شناسه پرونده |
| `ImageInfo` | Pipeline (`imaging.load_image`) | L0, L2 | ابعاد، مود، هش بایت، تعداد پیکسل (آرایه RGB جدا در tuple برمی‌گردد) |
| `Layer0Report` | L0 | Pipeline | امتیاز تاری، pHash، فهرست اسناد تکراری |
| `Layer1Report` | L1 | Pipeline | EXIF/XMP، امضاهای باینری، وضعیت متادیتا، ناهنجاری زمانی |
| `Layer2Report` | L2 | Pipeline | مسیر heatmap/overlay، `hotspots`، امتیاز پیکسلی |
| `Layer3Report` | L3 | Pipeline | `InvoiceExtraction` + روایت فارسی + وضعیت مدل |
| `Layer4Report` | L4 | Pipeline | نتیجه ممیزی ریاضی/تاریخ، وزن‌های استفاده‌شده، امتیاز و تصمیم |
| `AnalysisReport` | Pipeline | UI / JSON | ادغام همه موارد بالا + `findings` + `plain_report_fa` |

## ۴. ساختار پروژه

ساختار نهایی زیر است. در هر قدم فقط فایل‌های همان قدم ساخته می‌شوند؛ برچسب `[قدم N]` نقطه ساخت را نشان می‌دهد و ✅ یعنی ساخته و تست‌شده تا پایان قدم ۴.

```
insurance-fraud-mvp/
├── app.py                          # ✅ J1..UI-1/ADR-078: داشبورد سه‌تبی Streamlit (ثبت و پیگیری سند / بررسی کارشناس / جزئیات فنی و لاگ‌ها) با CSS بازطراحی‌شده، نمایش خروجی عمومی/داخلی، VLM-B، شواهد، امتیاز تحلیل‌گرها، اقلام/ممیزی، متادیتا/آرشیو/JSON/لاگ و پیش‌نمایش سند؛ فقط ابزار تست محلی
├── api.py                          # ✅ ADR-076: entrypoint ASGI برای `uvicorn api:app` (Settings + configure_logging + create_app)
├── pyproject.toml                  # ✅ متادیتا، وابستگی‌ها، تنظیمات pytest/ruff
├── requirements.txt                # ✅ وابستگی‌های اجرا (منبع deploy)
├── README.md                       # ✅ راهنمای عمومی اجرا روی سیستم دیگر (عنوان MVP Vision)
├── .gitignore                      # ✅ (+ logs/ از J3-fix، + tdata/ خصوصی از ADR-028)
├── .env.example                    # ✅ نمونه متغیرهای VLM (پیش‌فرض mock؛ نمونه Gemini/Groq)
├── .streamlit/config.toml          # ✅ J1: تم تیره + غیرفعال‌کردن gatherUsageStats
├── docs/                           # ✅ ARCHITECTURE, PROGRESS, DECISIONS, HANDOFF, PENDING_FIXES (بک‌لاگ P0/P1/P2)
├── data/archive.json               # ✅ آرشیو pHash (runtime، gitignore)
├── data/reviews.json               # ✅ ADR-076: ذخیرهٔ اتمیک بازخورد/بررسی تیم (runtime، gitignore)
├── artifacts/                      # ✅ خروجی runtime: {run_id}/heatmap.png و overlay.png (L2) + {run_id}/report.json (ADR-028) + {run_id}/vlm_raw.json (پاسخ خام sanitized VLM، ADR-042؛ gitignore) + {run_id}/document.{jpg|png} (سند اصلی برای بررسی داخلی، ADR-076؛ gitignore)
├── scripts/
│   ├── make_demo_samples.py        # ✅ J4/ADR-034 + ADR-044/045: تولید بازتولیدپذیر ۸ نمونه دمو (انگلیسی سالم/جابه‌جایی نقش، واتساپ+دست‌کاری رقم، گواهی پزشکی+فونت ناهمگون) + sidecarهای mock
│   ├── compare_vlm_models.py       # ✅ ADR-042: ابزار مقایسه provider/مدل روی تصاویر با آرشیو ایزوله و خلاصه sanitized
│   └── evaluate_golden_set.py      # ✅ ADR-044/045/046: ارزیاب Golden Set هشت‌موردی (mock آفلاین یا --real با VLM واقعی/آرتیفکت ماندگار/ماسک خطا) با precision/recall به‌ازای نوع سند و خروجی JSON
├── logs/fraudguard.log             # ✅ J3-fix: لاگ چرخشی runtime با redaction سکرت‌ها (gitignore)
├── samples/                        # ✅ J4/ADR-034 + ADR-044/045: ۸ نمونه دمو (داروخانه سالم، تعمیرگاه ویرایش‌شده، بیمارستان با وصله Paint، گزارش پلیس، فاکتور عمومی انگلیسی سالم، فاکتور انگلیسی با جابه‌جایی نقش پرداخت، واتساپ+دست‌کاری رقم، گواهی پزشکی+فونت ناهمگون) + ۸ sidecar با نام {sha256}.mock.json
├── src/fraudguard/
│   ├── __init__.py                 # ✅
│   ├── config.py                   # ✅ تنظیمات و آستانه‌ها (Pydantic Settings) + ADR-076: `reviews_path`، `internal_api_token`، `cors_allowed_origins`، `max_upload_bytes`، `rate_limit_requests`/`window_seconds`، `store_source_document` + ADR-077: `doctamper_enabled=False`، `doctamper_model_dir`، `doctamper_worker_python`، `doctamper_worker_script`، `doctamper_timeout_seconds`، `doctamper_min_component_area`
│   ├── schemas.py                  # ✅ لایه‌های ۰ تا ۴ + AnalysisReport (Pydantic v2) + ADR-076: فیلدهای `source_document_id`/`vlm_review_model`/`vlm_review_mock`/`prompt_versions`/`policy_version` در `AnalysisReport`
│   ├── imaging.py                  # ✅ بارگذاری امن، pHash، همینگ
│   ├── archive.py                  # ✅ آرشیو JSON با نوشتن اتمیک
│   ├── persian.py                  # ✅ نرمال‌سازی ارقام/حروف، پارس مبلغ بین‌المللی و تاریخ شمسی/میلادی
│   ├── scoring.py                  # ✅ I4 + ADR-028: score() وزن تطبیقی + پنالتی + سطح ریسک/تصمیم + کف REJECT برای تناقض عددی HIGH
│   ├── report.py                   # ✅ I5: ReportComposer گزارش فارسی قطعی بدون محاسبه
│   ├── pipeline.py                 # ✅ I6 + J3-fix + ADR-028 + 058/063/064/065: run_analysis() لایه‌های ۰ تا ۴، EvidencePackage، ورودی/VLM-B، ارزیابی سیاست و PublicResult/InternalResult، خطای نرم، آرشیو، آرتیفکت‌ها + ADR-076: ذخیرهٔ سند اصلی (`document.{jpg|png}`) و ثبت مدل/نسخه‌های Prompt/سیاست/شناسهٔ سند + ADR-077: عبور `source_bytes` به L2 و مسیر `doctamper_mask.png` به VLM-B
│   ├── policy.py                   # ✅ ADR-065: validate_vlm_review + evaluate_policy (خالص)؛ قواعد Fallback بخش ۱۱/۴.۴ و پیام‌های عمومی ثابت + ADR-076: `POLICY_VERSION="policy-v1"`
│   ├── api.py                      # ✅ ADR-076: FastAPI؛ POST /v1/analyses، GET /v1/analyses/{id}/public، مسیرهای /internal/v1 (Bearer): گزارش، سند، ثبت بازخورد؛ Magic Bytes/حجم/پیکسل/Rate Limit/CORS
│   ├── reviews.py                  # ✅ ADR-076: ReviewInput/ReviewRecord/DocumentVerdict/FraudVerdict، build_review_record، ReviewStore اتمیک (data/reviews.json)
│   ├── logs.py                     # ✅ J3-fix: configure_logging() چرخشی UTF-8، RedactingFormatter، register_secret، read_log_tail
│   ├── layers/
│   │   ├── __init__.py             # ✅
│   │   ├── layer0_quality.py       # ✅
│   │   ├── layer1_metadata.py      # ✅
│   │   ├── layer2_pixel.py         # ✅ analyze(): ELA+SRM+fusion کالیبره‌شده (ADR-028)، آرتیفکت‌ها، یافته L2_SUSPICIOUS_REGION + ADR-077: افزودن اختیاری detector `doctamper` فقط با `settings.doctamper_enabled` و `source_bytes`
│   │   ├── layer3_vlm.py           # ✅ analyze(): prompt فارسی، نرمال‌سازی مبالغ با parse_money (ADR-028)، حذف code fence، ترمیم یک‌باره JSON/کیفیت، شکست نرم + پاس اختیاری تایپوگرافی (ADR-037) + تشخیص جابه‌جایی نقش‌های پرداخت (ADR-043) + پاس مستقل بازبینی خط ارقام (ADR-047)
│   │   ├── typography.py           # ✅ ADR-037: segment_text_lines، build_line_contact_sheet، build_pair_image هم‌مقیاس، inspect_identity_typography
│   │   └── layer4_audit.py         # ✅ I3 + ADR-028: audit() ممیزی Decimal + تاریخ شمسی/میلادی، یافته‌های L4_* + برچسب صریح دست‌کاری + ابهام‌سنجی جابه‌جایی نقش‌ها (ADR-043)
│   ├── pixel/
│   │   ├── __init__.py             # ✅
│   │   ├── base.py                 # ✅ ABC + helperهای مشترک (validate_rgb, block_mean, tail_score)
│   │   ├── ela.py                  # ✅ ADR-069: ELADetector چندکیفیتی (پیش‌فرض ۷۵/۸۵/۹۰/۹۵)، تقویت ۲۰×، بلوک ۱۶×۱۶، تجمیع میانه، آمار مستقل کانال‌ها/صدک‌ها
│   │   ├── srm.py                  # ✅ ADR-070: SRMDetector (پنج کرنل ۳×۳/۵×۵، نرمال‌سازی صدک ۹۹، آمار هر کرنل/انحراف Median-MAD/نویز بلوکی ۳۲-۶۴)
│   │   ├── inpaint.py              # ✅ ADR-032: DocumentErasureDetector (وصله تخت/پاک‌کن روی کاغذ نویزدار)
│   │   ├── statistics.py           # ✅ ADR-071: LocalResidualStatisticsDetector (Kurtosis/Skewness/Variance محلی روی باقی‌ماندهٔ بالاگذر، detector کمکی)
│   │   ├── color.py                # ✅ ADR-072: ColorChannelDetector (تفاوت‌های RGB/YCbCr جوهر، پس‌زمینهٔ محلی، مقایسه با مرجع سند؛ detector کمکی)
│   │   ├── copy_move.py            # ✅ ADR-074: CopyMoveDetector (SIFT/FLANN/Ratio/RANSAC، خوشه‌بندی جابه‌جایی، نوع ناحیه و bbox مبدأ/مقصد؛ detector کمکی)
│   │   ├── resampling.py           # ✅ ADR-075: ResamplingDetector (همسایه‌های متناوب + EM، نقشهٔ احتمال، تناوب/بلوک/ناحیه؛ detector کمکی)
│   │   ├── doctamper_detector.py  # ✅ ADR-077: DocTamperDetector اختیاری (worker جدا، ماسک/bbox/آمار، soft-fail، auxiliary، score=0؛ پیش‌فرض خاموش)
│   │   └── fusion.py               # ✅ ADR-028: fuse(): ادغام ۰٫۶/۰٫۴، آستانه مطلق ۰٫۴۵، حداقل امتیاز ۴۰، NMS با IoU 0.3، حداکثر ۳ hotspot
│   └── vlm/
│       ├── __init__.py             # ✅
│       ├── base.py                 # ✅ VLMClient (ABC) + VLMError
│       ├── factory.py              # ✅ ADR-051/068: build_vlm_client/build_vlm_clients نقش‌محور مشترک pipeline/UI/ارزیاب
│       ├── review_input.py         # ✅ ADR-063: ساخت ورودی کامل VLM-B (متن EvidencePackage + برگهٔ PNG پنل‌ها/برش‌ها) + ADR-077: پنل اختیاری `doctamper_mask`
│       ├── reviewer.py             # ✅ ADR-064: VLM-B (۱۰ قاعدهٔ بخش ۸.۳، پارس/ترمیم VLMReviewResult، شکست نرم)
│       ├── openai_compatible.py    # ✅ OpenAICompatibleVLMClient (SDK openai، JSON mode، دما صفر)
│       └── mock.py                 # ✅ MockVLMClient فقط‌سایدکار (بازخوانی {sha256}.mock.json)
└── tests/
    ├── test_smoke.py               # ✅ J1: نسخه + رندر app.py با AppTest (RTL/هدر/فونت) بدون شبکه، ایزوله از .env
    ├── test_config.py              # ✅ J1: + تم TOML و وابستگی streamlit + J3-fix: log_dir و missing_vlm_fields
    ├── test_app.py                 # ✅ J2/J3/J3-fix: helperهای خالص (settings از .env، نوار حالت، حکم/کارت/جدول‌ها، آرشیو) + سناریوهای AppTest واقعی‌تر (EXIF Photoshop + VLM اسکریپت‌شده، آپلود تکراری/آرشیو، .env واقعی/ناقص، عدم درز کلید، لاگ traceback)
    ├── test_logs.py                # ✅ J3-fix: idempotence، redaction سکرت/الگوها/traceback، read_log_tail، لاگ خطای لایه در pipeline
    ├── test_schemas.py             # ✅
    ├── test_imaging.py             # ✅
    ├── test_archive.py             # ✅
    ├── test_layer0_quality.py      # ✅
    ├── test_layer1_metadata.py     # ✅
    ├── test_pixel.py               # ✅ قرارداد detector + ELA + SRM + fusion
    ├── test_layer2_pixel.py        # ✅ آرتیفکت‌ها، hotspot/یافته، overlay، run_id
    ├── test_vlm.py                 # ✅ قرارداد VLM + MockVLMClient + OpenAICompatibleVLMClient (+ تست integration)
    ├── test_layer3_vlm.py          # ✅ H5: prompt/context، code fence، ترمیم JSON، شکست نرم
    ├── test_persian.py             # ✅ I1: نرمال‌سازی، پارس مبلغ/تاریخ شمسی و میلادی
    ├── test_layer4_audit.py        # ✅ I3: تلورانس، ردیف/جمع/ادعا، تاریخ‌ها، SKIPPED
    ├── test_scoring.py             # ✅ I4: وزن‌ها، بازنرمال‌سازی، پنالتی، آستانه‌ها، تصمیم
    ├── test_report.py              # ✅ I5: بخش‌ها، ترتیب یافته‌ها، قالب اعداد، روایت VLM، خطای لایه
    ├── test_pipeline_e2e.py        # ✅ I6: E2E با mock/scripted، خطای نرم هر لایه، آرشیو/آرتیفکت، دوباره‌کاری، وزن‌ها
    ├── test_demo_samples.py        # ✅ J4/ADR-034 + ADR-044/045: بازتولیدپذیری اسکریپت + E2E هشت نمونه دمو با sidecar mock (شامل انگلیسی، واتساپ/رقم و گواهی پزشکی/فونت)
    ├── test_typography.py          # ✅ ADR-037: سگمنت خطوط، شیت/جفت PNG، پاس تایپوگرافی نام با client اسکریپت‌شده و pipeline
    ├── test_compare_models.py      # ✅ ADR-042: تست آفلاین ابزار مقایسه مدل‌ها (runner جعلی، آرشیو ایزوله، ماسک کلید/خطا)
    ├── test_api.py                 # ✅ ADR-076: API عمومی/داخلی، Magic Bytes/حجم/پیکسل/Rate Limit/CORS، توکن، سند ذخیره‌شده، ثبت بازخورد
    ├── test_reviews.py             # ✅ ADR-076: ReviewInput/ReviewRecord/ReviewStore اتمیک، اعتبارسنجی شاهد/برچسب/Data Leakage
    ├── test_doctamper.py           # ✅ ADR-077: افزونهٔ DocTamper اختیاری/خطاهای نرم/worker جعلی/لایه ۲ بدون تغییر fusion/پنل ماسک/environment جدا
    └── test_golden_set.py          # ✅ ADR-044..049: تست آفلاین ارزیاب Golden Set (۸/۸ پاس mock، متریک‌های precision/recall، حالت real با runner جعلی/ماسک خطا، تکرار/پایداری)
```

## ۵. لایه‌ها

### لایه ۰ — کیفیت تصویر و تکراری‌یابی

| | |
|---|---|
| فایل | `layers/layer0_quality.py` + `imaging.py` + `archive.py` |
| ورودی | `rgb: np.ndarray` (uint8 RGB)، `archive: PhashArchive`، `settings: Settings`، `doc_id`، `filename`، `source="ui"` |
| خروجی | `Layer0Report` |
| امضا | `layer0_quality.analyze(rgb, archive, settings, *, doc_id, filename, source="ui")` |

- **تاری:** تبدیل به خاکستری، واریانس لاپلاسین (`cv2.Laplacian(gray, cv2.CV_64F).var()`). آستانه پیش‌فرض `100.0` و قابل تنظیم در `config.py`. یافته `L0_BLURRY` (شدت `MEDIUM`) اگر امتیاز کمتر از آستانه باشد.
- **pHash:** کوچک‌سازی به ۳۲×۳۲ خاکستری، DCT، نگه‌داشتن ۸×۸ بالا-چپ، آستانه میانه روی ۶۳ ضریب AC → عدد ۶۴ بیتی هگز (`imaging.compute_phash`). فاصله همینگ ≤ `8` (یا `settings.phash_duplicate_distance`) یعنی کاندید تکراری.
- **جست‌وجوی تکراری:** `archive.find_similar(phash_hex, max_distance, *, exclude_claim_id=claim_id)` **قبل از** ثبت رکورد جدید و با حذف رکوردهای همان `claim_id` صدا زده می‌شود تا سند هرگز با خودش/همان claim تطبیق پیدا نکند (ADR-041). برای هر کاندید یک یافته `L0_DUPLICATE_CANDIDATE` (شدت `HIGH`، evidence شامل `doc_id`، `filename`، `hamming_distance`). `layer0_quality.analyze(..., claim_id=None, record=True)`؛ `pipeline` با `record=False` صدا می‌زند و آرشیو فقط پس از تحلیل موفق (`layer0 != ERROR`، `layer3.status == OK` و extraction موجود، `layer4 != ERROR`) از طریق `pipeline._record_archive_entry` انجام می‌شود؛ ردیف تکراری با همان `(phash_hex, claim_id)` نوشته نمی‌شود.
- **آرشیو:** `data/archive.json` با ساختار `{"version": 1, "entries": [...]}`. نوشتن اتمیک (فایل موقت + `os.replace` + `fsync`) و قفل در سطح ماژول (درون‌فرآیندی). رکورد جدید: `ArchiveEntry(doc_id, phash_hex, filename, created_at=UTC now, source, claim_id=None)`؛ فیلد `claim_id` اختیاری و سازگار با آرشیو قدیمی است (ADR-041). آرشیو فقط برای تحلیل موفق به‌روزرسانی می‌شود و ردیف هم‌`(phash_hex, claim_id)` تکراری نوشته نمی‌شود. برای MVP فرض تک‌نویسنده است (ADR-008).
- **وضعیت:** `WARNING` اگر یافته‌ای وجود داشته باشد، وگرنه `OK`.
- **خطا:** فایل غیرقابل دیکد → `UnreadableImageError` و توقف کل تحلیل. تاری و تکراری فقط سیگنال‌اند، نه توقف.

### لایه ۱ — جرم‌شناسی فایل خام

| | |
|---|---|
| فایل | `layers/layer1_metadata.py` |
| ورودی | `raw: bytes`، `filename: str | None = None` |
| خروجی | `Layer1Report` |
| امضا | `layer1_metadata.analyze(raw, *, filename=None)` |

سه بررسی مستقل:

1. **EXIF/XMP:** با Pillow (`Image.getexif()` و IFD0 + Exif IFD `0x8769`). تگ‌های استخراج‌شده: `ImageDescription`, `Make`, `Model`, `Software`, `DateTime`, `Artist`, `HostComputer`, `DateTimeOriginal`, `DateTimeDigitized`. XMP از `img.info["xmp"]` یا `img.text` (PNG) خوانده و با `xml.etree.ElementTree` پارس می‌شود؛ نگاشت namespace به prefix: `xmp`, `xmpMM`, `stEvt`, `photoshop`, `crs` (هم attribute و هم متن عنصر). وجود GPS پیاده نشده است. **مقایسه thumbnail داخلی EXIF (ADR-033):** بایت‌های thumbnail از IFD1 (`0x0201`/`0x0202`) استخراج و pHash آن با pHash تصویر اصلی مقایسه می‌شود؛ فاصله همینگ `> 12` → یافته `L1_THUMBNAIL_MISMATCH` (HIGH، `layer=1`، evidence شامل `hamming_distance`/`main_phash`/`thumbnail_phash`).
2. **اسکن باینری امضاها (case-insensitive روی بایت خام):** نشانه‌های ویرایش: `Adobe Photoshop`, `Photoshop 3.0`, `8BIM`, `Adobe_CM`, `GIMP`, `Canva`, `Photopea`, `Pixlr`, `Snapseed`, `PicsArt`, `Lightroom`, `Windows Photo`, `Paint.NET` (تگ `Software`/چانک متنی)، `com.microsoft.invismark.1` (مانیفست C2PA تصاویر AI در Paint جدید ویندوز؛ ADR-045). MS Paint کلاسیک نشانه متادیتایی اختصاصی ندارد و فقط با `stripped_unknown`/`L1_METADATA_MISSING` دیده می‌شود. نشانه‌های پیام‌رسان: بایت `WhatsApp`، الگوی نام فایل `IMG-*-WA\d*` (واتساپ) و `photo_YYYY-MM-DD*` (تلگرام).
3. **ناهنجاری زمانی:** ثابت‌های ماژول `MAX_TIMESTAMP_DELTA = 24h` و `MIN_YEAR = 2000`. موارد ثبت‌شده در `timestamp_anomalies`: اختلاف `DateTime` با `DateTimeOriginal` بیش از ۲۴ ساعت، هر زمان در آینده، هر زمان با سال کمتر از ۲۰۰۰. تاریخ‌های غیرقابل پارس نادیده گرفته می‌شوند. اختلاف فایل‌سیستم با EXIF فعلاً بررسی نمی‌شود.

**وضعیت متادیتا (`MetadataState`)** — ورودی اصلی وزن‌دهی تطبیقی:

| مقدار | شرط تقریبی | تفسیر |
|---|---|---|
| `intact` | تگ دوربین (Make/Model) دارد و نشانه ویرایش ندارد | متادیتا سالم |
| `edited` | نشانه نرم‌افزار ویرایش در باینری/EXIF/XMP | شاهد قوی جعل |
| `stripped_messenger` | EXIF دوربین ندارد + نشانه/الگوی پیام‌رسان | حذف متادیتا توجیه‌پذیر |
| `stripped_unknown` | EXIF ندارد و نشانه پیام‌رسان هم ندارد | حذف متادیتا بی‌توضیح |

این طبقه‌بندی **هیوریستیک** است و ممکن است خطای مثبت/منفی داشته باشد؛ به همین دلیل «حذف EXIF» به‌تنهایی هرگز حکم جعل نیست. (نشانه `8BIM` در برخی JPEGهای سالم هم دیده می‌شود و در وزن‌دهی لایه ۱ لحاظ می‌شود.)

**یافته‌ها:**

| کد | شدت | شرط |
|---|---|---|
| `L1_EDITOR_MARKERS` | `HIGH` | حداقل یک نشانه نرم‌افزار ویرایش |
| `L1_METADATA_STRIPPED_MESSENGER` | `LOW` | وضعیت `stripped_messenger` |
| `L1_METADATA_MISSING` | `MEDIUM` | وضعیت `stripped_unknown` |
| `L1_TIMESTAMP_ANOMALY` | `MEDIUM` | هر مورد در `timestamp_anomalies` (یک یافته به ازای هر مورد) |
| `L1_THUMBNAIL_MISMATCH` | `HIGH` | thumbnail داخل EXIF IFD1 با تصویر اصلی هماهنگ نیست (فاصله همینگ pHash > ۱۲) — ADR-033 |

- **وضعیت:** `WARNING` اگر یافته‌ای وجود داشته باشد، وگرنه `OK`.
- **خطا:** تصویر غیرقابل باز شدن → `UnreadableImageError`.

### لایه ۲ — جرم‌شناسی پیکسلی (بدون آموزش)

| | |
|---|---|
| فایل | `layers/layer2_pixel.py` + `pixel/` |
| ورودی | `rgb: np.ndarray` (uint8 RGB)، `settings: Settings` (شامل `artifacts_dir`)، `run_id: str` (`[A-Za-z0-9_-]+`)، `detectors` اختیاری |
| امضا | `layer2_pixel.analyze(rgb, settings, *, run_id, detectors=None)` |
| خروجی | `Layer2Report` |

قرارداد تعویض:

```python
class BasePixelForensicsDetector(ABC):
    name: str
    @abstractmethod
    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult: ...
```

- **ELA (ADR-069):** ✅ `ELADetector(qualities=...)` با پیش‌فرض `(75, 85, 90, 95)` (اعتبارسنجی ۱..۱۰۰/یکتاسازی؛ `Settings.ela_qualities` با env `FRAUDGUARD_ELA_QUALITIES` و استفاده در detector پیش‌فرض L2). برای هر کیفیت: بازفشرده‌سازی JPEG در حافظه و اختلاف مطلق خام کانال‌های R/G/B (۰..۲۵۵) → آمار مستقل هر کانال (`mean` و `p50/p95/p99/p99.5`) پیش از میانگین‌گیری؛ میانگین اختلاف کانال‌ها ×۲۰ (clip به ۲۵۵ و ÷۲۵۵)، میانگین بلوک‌های ۱۶×۱۶ → نقشهٔ نرمال‌شدهٔ هر کیفیت با `tail_score` و صدک‌های `p50/p95/p99/p99.5` در `quality_results`. نقشهٔ بلوکی نهایی **میانهٔ عنصر‌به‌عنصر** نقشه‌های کیفیت‌هاست (مقاوم به کیفیت پرنویز/بیش‌تقویت‌شده؛ میانگین روی نمونهٔ دمو ۰۸ hotspot کاذب می‌ساخت)؛ `heatmap` با `cv2.resize` به ابعاد ورودی و clip به `[0,1]` و `score = tail_score` روی نقشهٔ نهایی. `raw_metrics` شامل `qualities`، `tail_score`، `percentiles` و `quality_results` (شامل کانال‌ها) است و از طریق `EvidenceItem.raw_metrics` به VLM-B می‌رسد؛ نقشه‌های خام کامل ذخیره نمی‌شوند و محدودیت ELA (PNG/اسکن مجدد/پیام‌رسان) حفظ شده است.
- **SRM (ADR-070):** ✅ پنج کرنل بالاگذر ۳×۳ و ۵×۵ مرتبه اول (`laplacian_3x3`, `srm_3x3`, `sobel_x_3x3`, `sobel_y_3x3`, `srm_5x5`) با `cv2.filter2D` روی خاکستری float32؛ قدرمطلق پاسخ هر کرنل جداگانه محاسبه و آمار هر کرنل (`mean`, `std`, `p50`, `p95`, `p99`, `p99.5`) در `raw_metrics["kernels"]` و آمار پاسخ ترکیبی در `response_stats` ذخیره می‌شود. میانگین پاسخ‌ها = باقی‌ماندهٔ خام؛ نرمال‌سازی با صدک ۹۹ به `[0,1]` (`normalization`) و `heatmap` همان نقشهٔ نرمال‌شده است؛ `coarse` میانگین بلوک‌های ۱۶×۱۶ و `score = tail_score(coarse)` (بدون تغییر برای حفظ کالیبراسیون/fusion). تشخیص‌های تکمیلی: `local_deviation` از Median/MAD روی `coarse` (z مقاوم با scale=1.4826×MAD، نقشهٔ انحراف با سقف z=6، صدک‌های z، `max_z` و `high_deviation_fraction` برای z≥۳٫۵) و `local_noise` در بلوک‌های ۳۲×۳۲ و ۶۴×۶۴ (میانه و MAD درون هر بلوک، توزیع `block_median`/`block_mad` با p50/p95/max و `high_noise_fraction`؛ محاسبهٔ برداری با padding لبه). استفاده از میانه/MAD در سطح بلوک اثر لبه‌های کم‌پوشش جدول/متن را در آمار نویز محلی کاهش می‌دهد. تصویر تخت (`p99 <= 1e-6`) مثل قبل `applicable=False` با دلیل `FLAT_IMAGE_REASON_FA`، heatmap صفر و `raw_metrics` کامل/صفر می‌دهد. `raw_metrics` از طریق `EvidenceItem.raw_metrics` به VLM-B می‌رسد.
- **پاک‌کن سند (ADR-032/034):** ✅ `pixel/inpaint.py` → `DocumentErasureDetector` (`name="erasure"`): واریانس محلی ۷×۷؛ اگر میانه واریانس کل تصویر `< 0.15` (سند دیجیتال خالص) نقشه صفر؛ وگرنه `flat_mask = variance < 0.05`، پس‌زمینه محلی با `medianBlur` ۵۱×۵۱ هر کانال (محدود به ابعاد تصویر؛ ADR-034 برای وصله‌های بزرگ‌تر)، فاصله رنگی RGB پیکسل‌های تخت از پس‌زمینه با مقیاس `/24` در `[0,1]` و امتیاز `tail_score` روی بلوک‌های ۱۶×۱۶. detectorهای پیش‌فرض L2: `ELADetector`, `SRMDetector`, `DocumentErasureDetector`, `LocalResidualStatisticsDetector` (کمکی، ADR-071)، `ColorChannelDetector` (کمکی، ADR-072)، `CopyMoveDetector` (کمکی، ADR-074)، `ResamplingDetector` (کمکی، ADR-075).
- **آمار محلی باقی‌مانده (ADR-071):** ✅ `pixel/statistics.py` → `LocalResidualStatisticsDetector` (`name="residual_stats"`, `auxiliary=True`, `block_size=32` قابل تنظیم ≥۱۶): باقی‌ماندهٔ بالاگذر `gray - GaussianBlur(gray, sigma=1.2)` (نه شدت خام)؛ روی بلوک‌های غیرهم‌پوشان محاسبه و بلوک‌های کم‌نمونه (<۲۵۶px)، پرگرادیان (میانگین گرادیان سوبل > `max(40.0, 3×median_block_gradient)`) و ثابت/کم‌واریانس (واریانس <۰٫۲۵) حذف می‌شوند؛ حداقل ۲ بلوک معتبر لازم است وگرنه `applicable=False` با دلیل. برای بلوک‌های معتبر Kurtosis اضافی Fisher، Skewness و Variance محاسبه و در `raw_metrics` با خلاصهٔ `mean/std/p50/p95/min/max` برای هر ویژگی + `blocks_total`/`blocks_valid`/شمارش حذف‌ها/`valid_sample_count`/`gradient` ذخیره می‌شود. این detector کمکی است: `score=0.0` و heatmap صفر دارد و در `fuse`/hotspot/امتیاز شرکت نمی‌کند؛ `layer2_pixel` آن را به‌صورت `EvidenceItem` با `source="pixel_residual_stats"`، `status=PASSED`/`severity=INFO` (یا `NOT_APPLICABLE` با دلیل) و متن «آستانهٔ جعل نیست» در `detector_evidence`/`classical_evidence` قرار می‌دهد و `detector_scores["residual_stats"]=0.0` را ثبت می‌کند. فعلاً ورودی تصمیم/سیاست نیست و فقط ویژگی کمکی VLM-B است.
- **تحلیل کمکی رنگ جوهر (ADR-072):** ✅ `pixel/color.py` → `ColorChannelDetector` (`name="color_channels"`, `auxiliary=True`, `block_size=32` قابل تنظیم ≥۱۶): پس‌زمینهٔ روشنایی محلی با closing مورفولوژیک ۱۵×۱۵؛ جوهر با کنتراست >۲۵؛ بلوک‌های کم‌نمونه (<۲۵۶px)، رنگی (chroma>۳۰ و سهم >۲۵٪: مهر/لوگو/کاغذ رنگی)، کم‌جوهر (<۲۴px)، پرتراکم (>۵۰٪) و بدون پس‌زمینهٔ کافی حذف/شمارش می‌شوند؛ حداقل ۲ ناحیهٔ معتبر وگرنه `applicable=False` با دلیل. برای پیکسل‌های جوهر معتبر `r_minus_g`/`g_minus_b`/`r_minus_b`، YCbCr (`y`/`cb`/`cr`) و قدرمطلق اختلاف با پس‌زمینهٔ محلی (`delta_r/g/b/y/cb/cr`) با `median`/`mad`/`p95`، همبستگی کانال‌ها (`r_g`, `g_b`, `r_b`, `y_cb`, `y_cr`, `cb_cr`)، میانهٔ مرجع همهٔ نواحی معتبر و انحراف هر ناحیه (`region_reference_deviation` با `p50/p95/max`) در `raw_metrics` ثبت می‌شود. این detector کمکی `score=0.0` و heatmap صفر دارد و در `layer2_pixel` به‌صورت `EvidenceItem` با `source="pixel_color_channels"`، `status=PASSED`/`severity=INFO` (یا `NOT_APPLICABLE` با دلیل) و محدودیت صریح «مهر، لوگو، کاغذ رنگی و نور نامتقارن نباید به‌عنوان جعل تفسیر شوند؛ فقط مکمل» در `detector_evidence`/`classical_evidence` قرار می‌گیرد؛ `detector_scores["color_channels"]=0.0` نیز ثبت می‌شود و ورودی تصمیم/سیاست نیست.
- **تشخیص کمکی Copy-Move (ADR-074):** ✅ `pixel/copy_move.py` → `CopyMoveDetector` (`name="copy_move"`, `auxiliary=True`, `max_features=3000`): SIFT (یا ORB fallback) + FLANN KD-tree k=3 (حذف خودی) + Lowe Ratio 0.75؛ حذف تطبیق‌های نزدیک (<۲۰px) و خوشه‌بندی بردار جابه‌جایی (تلورانس ۸px)؛ RANSAC با `estimateAffinePartial2D` (آستانه ۴px، حداقل ۸ inlier، مقیاس ۰٫۵..۲٫۰، چرخش ≤۴۵°)؛ فیلترهای اندازه/مساحت (≥۱۵۰۰px²)/نسبت ابعاد/PCA؛ `_classify_region` نوع ناحیه (`colored_stamp_or_logo`, `table_line_or_grid`, `flat_or_low_detail`, `text_like_ink`, `textured_background` + برچسب فارسی) و حذف تکرار طبیعی خط جدول/ناحیهٔ تخت؛ اعتبارسنجی شباهت پچ (`edge_f1≥0.85`, `ncc≥0.85`, `mae≤18`)؛ `cv2.setRNGSeed(12345)` برای قطعی‌بودن. `raw_metrics` شامل `keypoints`, `ratio_matches`, `matches_after_near_filter`, `suspicious_clusters` (bbox مبدأ/مقصد، translation، inlier_count، match_count، scale/rotation، patch_similarity، نوع ناحیه/برچسب فارسی) و `rejected_clusters`/`rejected_counts`. `score=0`/heatmap صفر و بدون اثر fusion/سیاست؛ در `layer2_pixel` detector پیش‌فرض ششم است و در `_detector_evidence_item` برای خوشهٔ مشکوک `status=FOUND`/`severity=MEDIUM` (کمکی) با خلاصهٔ inlier/bbox/نوع ناحیه و «آستانهٔ قطعی جعل نیست»، وگرنه `PASSED/INFO` یا `NOT_APPLICABLE` با دلیل می‌سازد؛ `detector_scores["copy_move"]=0.0`.
- **تشخیص کمکی Resampling (ADR-075):** ✅ `pixel/resampling.py` → `ResamplingDetector` (`name="resampling"`, `auxiliary=True`, `block_size=32`≥۱۶, `scales=(1,2)`، `em_iterations=12`): gate قابلیت اجرا (ابعاد <۶۴، std<۲ یا میانهٔ std بلوک‌های کامل <۱٫۵ → `applicable=False` با دلیل تخت/دیجیتال)؛ باقی‌ماندهٔ `|center-0.5*(minus+plus)|` در چهار جهت (افقی/عمودی/قطری/ضدقطری) و دو مقیاس؛ برازش EM مخلوط گاوسی دو‌مؤلفه‌ای روی قدرمطلق باقی‌مانده (حداکثر ۶۰k نمونه، مؤلفهٔ کم‌میانگین = همبسته) و نقشهٔ احتمال posterior؛ ذخیرهٔ پارامترهای EM (`pi/mu/sigma/iterations/converged`) و آمار احتمال هر ترکیب + خلاصهٔ نقشهٔ احتمال ترکیبی؛ تحلیل تناوب بلوک‌های کامل ۳۲×۳۲ با پنجرهٔ Hann و FFT دوبعدی (حذف فرکانس‌های دورهٔ >۴٫۵px)، پذیرش بلوک با `mean_probability≥0.6`، `peak_ratio≥11`، `peak_energy_ratio≥0.042` و کیفیت `high/medium/low`؛ گروه‌بندی ۸-همسایگی بلوک‌ها به نواحی با bbox/block_count/دورهٔ غالب/کیفیت. خروجی `score=0.0`/heatmap صفر و بدون اثر fusion/سیاست؛ در `layer2_pixel` detector پیش‌فرض هفتم است و EvidenceItem کمکی `PASSED/INFO` با خلاصهٔ کاندیدها (یا نبود تناوب) و متن «کمکی و نه آستانهٔ قطعی جعل» می‌سازد؛ `detector_scores["resampling"]=0.0`.
- **ادغام:** ✅ `fuse(ela, srm, erasure=None)` (ADR-032) — بدون erasure: `heat = clip(0.6·ELA + 0.4·SRM, 0, 1)`؛ با erasure: `heat = max(0.6·ELA + 0.4·SRM, 0.85·erasure)` clip به `[0,1]`؛ ماسک آستانه مطلق `heat > 0.40 + 1e-6` (سخت‌گیرانه تا قله صرفاً SRM با سقف ۰٫۴ رد شود؛ بدون صدک نسبی)؛ `cv2.connectedComponentsWithStats`؛ حذف مؤلفه‌های کوچک‌تر از `max(64, 0.0005·H·W)`، hotspotهای با `score < 40` و کادرهای با نسبت ابعاد `> 10`؛ هر hotspot: `bbox=(x,y,w,h)`، `score = 100·min(1, mean(heat[bbox]))`، `method` = `"erasure"` اگر سیگنال erasure غالب و میانگین آن ≥ ۰٫۵، `"fusion"` اگر میانگین ELA و SRM در bbox هر دو ≥ ۰٫۵ وگرنه بیشترین (`"ela"`/`"srm"`)؛ NMS با `IoU > 0.3` و حداکثر ۳ hotspot؛ `pixel_risk = 100·clip(0.5·(top score/100) + 0.5·mean(heat), 0, 1)` یا ۰ بدون hotspot.
- **آرتیفکت‌ها:** ✅ `artifacts_dir/{run_id}/heatmap.png` (رنگ JET) و `overlay.png` (کادر قرمز + برچسب امتیاز)؛ `report.json` کامل گزارش نیز در همین پوشه توسط `pipeline.run_analysis` نوشته می‌شود (ADR-028). گزارش لایه ۲ فقط مسیر نسبی POSIX را نگه می‌دارد (`artifacts/{run_id}/...`؛ اگر `artifacts_dir` مطلق باشد زیر نام همان پوشه) تا JSON سبک بماند.؛ ADR-076: `document.{jpg|png}` (سند اصلی برای بررسی داخلی) و `data/reviews.json` (بازخورد تیم، خارج از artifacts)
- **یافته‌ها:** ✅ هر hotspot یک `L2_SUSPICIOUS_REGION` با `severity=HIGH` اگر `score >= 60` وگرنه `MEDIUM`، `layer=2`، `evidence={"bbox": list(bbox), "score": score, "method": method}`؛ `status=WARNING` در صورت وجود یافته وگرنه `OK`.
- **تعویض با CNN:** کلاس آینده `CNNBackedDetector` همان `analyze` و همان `PixelForensicsResult` را برمی‌گرداند؛ انتخاب با `PIXEL_DETECTOR` در `config.py`.

### لایه ۳ — بازرس چندوجهی (VLM)

| | |
|---|---|
| فایل | `layers/layer3_vlm.py` + `vlm/` |
| ورودی (ADR-062) | `image_bytes: bytes`، `client: VLMClient`، `mime_type: str = "image/jpeg"`؛ پارامتر `context` فقط برای سازگاری پذیرفته می‌شود و **نادیده گرفته می‌شود** (هشدارهای کلاسیک/خلاصهٔ لایه‌های ۰ تا ۲ هرگز به VLM-A نمی‌رسند) |
| امضا | `layer3_vlm.analyze(image_bytes, *, client, context=None, mime_type="image/jpeg", typography_check=False, script_check=False, trace=None, artifact_dir=None)` — `context` بی‌اثر است؛ `artifact_dir` مسیر آرتیفکت‌های دیباگ تایپوگرافی (`typography/`) را تعیین می‌کند (ADR-067). |
| خروجی | `Layer3Report` (`extraction=None` و `narrative_fa=None` در `status=ERROR`) |

- **کلاینت:** قرارداد `VLMClient(ABC)` با `complete()` و `VLMError` ✅؛ `OpenAICompatibleVLMClient` ✅ با `base_url`, `api_key`, `model`, `timeout=60.0`, `max_retries=1`, `max_tokens=2048` (SDK `openai`، `response_format={"type":"json_object"}`، `temperature=0`، ارسال `max_tokens`) برای OpenAI، Groq (`https://api.groq.com/openai/v1`، مدل بینایی رایگان `qwen/qwen3.8-27b`)، Gemini (endpoint سازگار OpenAI: `https://generativelanguage.googleapis.com/v1beta/openai/`)، OpenRouter و vLLM/Ollama محلی؛ خطای SDK/محتوای خالی → `VLMError`. حالت پیش‌فرض `vlm_mock_mode=True` (کلیدهای `FRAUDGUARD_VLM_*` در `config.py` یا فایل محلی `.env` که gitignore است). پیکربندی محلی فعلی Groq با مدل `qwen/qwen3.8-27b` است (کلید Gemini به‌صورت کامنت در `.env`) و تست واقعی لایه ۳ با هر دو provider موفق شد. نمونه متغیرها در `.env.example` است.
- **خروجی ساختاریافته (ADR-053):** ✅ درخواست با `response_format={"type": "json_object"}` و طرح JSON در prompt؛ حذف code fence اختیاری، `json.loads`؛ نرمال‌سازی مبالغ پیش از اعتبارسنجی (ADR-028): رشته خالی → `None` و رشته‌های قالب‌دار مانند `"17,000,000"` یا ارقام فارسی/واحددار با `parse_money` → `Decimal` در فیلدهای `declared_total` و `quantity`/`unit_price`/`line_total` هر ردیف؛ رشته نامعتبر دست‌نخورده می‌ماند؛ سپس اعتبارسنجی با مدل خصوصی `_VLMResponse(StrictModel)` (`extraction`, `narrative_fa`)؛ در صورت خرابی (`ValueError` شامل JSON/اعتبارسنجی) حداکثر یک تلاش ترمیم با prompt + خلاصه خطا + پاسخ قبلی؛ `VLMError` بدون ترمیم؛ در نهایت شکست نرم (`status=ERROR`، `extraction=None`، `narrative_fa=None`)؛ `latency_ms >= 0` با `time.monotonic()`. **حفظ شواهد بصری (ADR-053):** پاسخ ترمیم فقط extraction/narrative را جایگزین می‌کند؛ `_merge_visual_anomalies` یافته‌های بصری پاسخ قبلی را نگه می‌دارد و موارد جدید را بر اساس کلید `(code, location_hint)` اضافه می‌کند (تکراری‌ها مشاهدهٔ اولیه را حفظ می‌کنند). اگر پاسخ اولیه از نظر اسکیما نامعتبر ولی JSON قابل پارس باشد، `_salvage_visual_anomalies` آیتم‌های معتبر `visual_anomalies` را جداگانه اعتبارسنجی و نجات می‌دهد؛ در شکست ترمیم همان یافته‌ها در `Layer3Report(status=ERROR, findings=...)` باقی می‌مانند تا شواهد در مسیر خطا بی‌صدا حذف نشوند.
- **پاس مستقل بازبینی خط ارقام و کیفیت نقش‌های پرداخت (ADR-047/054):** ✅ در `layer3_vlm.py`: `_digit_script_finding(image_bytes, *, client, mime_type, trace)` یک فراخوانی VLM مجزا (`stage="digit_scripts"`) با پرامپت «هیچ رقمی را به خط دیگری تبدیل نکن» برای خواندن خام `national_id_raw`/`invoice_number`/`issue_date_raw` انجام می‌دهد و `(CheckStatus, list[Finding])` برمی‌گرداند؛ خطوط با `persian.detect_digit_scripts` روی رشته‌های بازگشتی قطعی تشخیص داده می‌شوند و اگر بیش از یک خط باشد یافته `L3_NUMERAL_SCRIPT_INCONSISTENCY` (HIGH، `layer=3`، `evidence={"source":"digit_script_pass","field_scripts":...,"fields":...,"scripts":...}`) با وضعیت `found` صادر می‌شود؛ اگر هیچ فیلد رقمی خوانده نشود `not_applicable`، اگر یک خط باشد `passed`، و خطای VLM/JSON `error` ثبت می‌شود (بدون شکستن تحلیل). `extraction` بازنویسی نمی‌شود. `analyze(..., script_check=False)` آن را فقط با فعال‌بودن فلگ، وجود ≥۲ فیلد خام و نبود یافته `L3_NUMERAL_SCRIPT_INCONSISTENCY` اجرا می‌کند؛ در غیر این صورت وضعیت `skipped`/`not_applicable`/`found` در `subcheck_status["digit_scripts"]` ثبت می‌شود؛ `Settings.vlm_script_check=True` (env `FRAUDGUARD_VLM_SCRIPT_CHECK`) و `pipeline` آن را پاس می‌دهد. همچنین `_extraction_issues` کد `PAYABLE_COPIED_INTO_PATIENT_COPAY` را وقتی `patient_copay == payable_total`، `insurance_share>0`، `subtotal` موجود و `insurance_share + patient_copay > subtotal` باشد برمی‌گرداند و پرامپت اصلی/ترمیم صریحاً از کپی `payable_total` در `patient_copay` نهی می‌کند (در نبود ردیف سهم بیمار، `patient_copay=null`). این پاس از یکدست‌سازی ارقام خام توسط مدل جلوگیری می‌کند و در probe واقعی روی `Copy` یافته خط ارقام را صادر کرد.
- **مدیریت جابه‌جایی نقش‌های پرداخت (ADR-043):** ✅ در `layers/layer3_vlm.py`: `_payment_roles_appear_swapped(extraction)` وقتی `insurance_share`/`patient_copay`/`subtotal`/`payable_total` موجود و نابرابر باشند و تخصیص فعلی معادله‌های وابسته به نقش (`subtotal - discount + tax - insurance_share` و `patient_copay + non_covered_total + tax`) را نقض کند ولی جابه‌جایی دو نقش دست‌کم یکی را برقرار کند؛ `_extraction_issues` کد `PAYMENT_ROLE_SWAP_SUSPECTED` را برمی‌گرداند و `analyze` حداکثر یک بازخوانی با `_build_quality_repair_prompt` (تأکید بر خواندن برچسب‌ها و عدم جابه‌جایی نقش‌ها؛ در صورت چاپ جابه‌جا توسط خود سند، ثبت عین مقادیر) انجام می‌دهد؛ مشکل باقی‌مانده یافته `L3_AMOUNT_DISAGREEMENT` (MEDIUM) می‌سازد. در `layers/layer4_audit.py`: `_payment_role_swap_resolves(extraction, payable)` همان شرط را قطعی می‌سنجد؛ اگر معادله قابل پرداخت با نقش‌های فعلی برقرار نباشد ولی با جابه‌جایی برقرار شود، به‌جای `L4_TOTAL_MISMATCH` (HIGH) یافته `L4_PAYMENT_ROLE_SWAP_SUSPECTED` (MEDIUM) صادر می‌شود، `math_ok` به‌خاطر آن False نمی‌شود و `extraction` هرگز بازنویسی نمی‌شود (evidence شامل `insurance_share`/`patient_copay`/`payable_total` و مقادیر swapped و در صورت وجود `subtotal`). اگر جابه‌جایی هم معادله را برقرار نکند یا مقدارها برابر باشند، `L4_TOTAL_MISMATCH` HIGH مثل قبل صادر می‌شود. `scoring.py`: `L4_PAYMENT_ROLE_SWAP_SUSPECTED` در `_REVIEW_FLOOR_CODES` است (کف `MANUAL_REVIEW`).
- **ممیزی پرداخت چندجزئی عمومی (ADR-039/040):** فیلدهای عمومی `patient_copay` و `non_covered_total` در `schemas.py`؛ در `layer4_audit.audit`: (۱) مجموع ردیف‌ها ↔ `subtotal`؛ (۲) اگر `subtotal` و ≥۲ جزء از `{insurance_share, patient_copay, non_covered_total}` موجود باشند، تطابق `subtotal` (یا `subtotal - discount`) با مجموع اجزا → در نقض `L4_TOTAL_MISMATCH` با `source="extraction.subtotal_split"`؛ (۳) در صورت وجود `subtotal` و `payable_total`، پذیرش هر یک از کاندیدهای `subtotal - discount + tax - insurance`، `subtotal - discount + tax`، `subtotal + tax` و (با وجود اجزای split) `patient_copay + non_covered_total + tax` با تلورانس `max(100, 0.5%)` و در غیر این صورت `L4_TOTAL_MISMATCH`؛ (۴) در نبود `subtotal` با وجود اجزای split و `payable_total`، تطابق `payable_total ≈ patient_copay + non_covered_total + tax`. `SYSTEM_PROMPT` این نقش‌ها را به‌صورت عمومی/نقش‌محور برای هر نوع سند و نام ستون توضیح می‌دهد (مثال داروخانه فقط نمونه است) و `_EXTRACTION_MONEY_FIELDS` هر دو فیلد جدید را با `parse_money` نرمال می‌کند.
- **قرارداد ستون‌ها و ترمیم کیفیت استخراج (ADR-038):** ✅ `SYSTEM_PROMPT` صریحاً می‌گوید `null` به‌جای `0` برای ستون ناموجود/ناخوانا، شماره ردیف/رد هرگز `quantity` نیست، `unit_price`/`line_total` فقط از ستون‌های صریح قیمت واحد/جمع ردیف (نه کپی از سهم بیمه/بیمار)، و در جدول‌های داروخانه «مبلغ بیمه‌ای»→`insurance_share` و «غیر بیمه‌ای»→`patient_share` با `unit_price`/`line_total`=`null` اگر ستون جدا ندارند. `_extraction_issues(extraction)` الگوهای مشکوک `SEQUENTIAL_QUANTITIES` (≥۴ ردیف با quantity دقیقاً 1..n)، `ZERO_PRICE_OR_TOTAL` (quantity نامشخص یا >۰ با unit_price/line_total صفر) و `SHARE_COPIED_INTO_LINE_TOTAL` (line_total==insurance_share>0 با patient_share None/0 و quantity>1) را برمی‌گرداند. در `layer3_vlm.analyze` اگر پاسخ اسکیما-معتبر باشد ولی مشکل وجود داشته باشد، `_build_quality_repair_prompt` حداکثر یک بازخوانی انجام می‌دهد؛ پاسخ ترمیم فقط اگر معتبر و با تعداد مشکل ≤ قبل باشد جایگزین می‌شود، وگرنه پاسخ معتبر قبلی حفظ می‌شود. مشکلات باقی‌مانده یافته `L3_AMOUNT_DISAGREEMENT` (MEDIUM، `layer=3`، `evidence={"issues":[...]}`) می‌سازند و `scoring.py` وجود آن را کف `MANUAL_REVIEW` می‌کند.
- **پاس دوم بازرسی متمرکز تایپوگرافی (ADR-037/054/067):** ✅ ماژول `layers/typography.py`: `segment_text_lines(rgb, max_lines=24)` با حذف خطوط جدول مورفولوژیک (عمودی ۱×۳۵، افقی ۱۲۰×۱)، آستانه ۱۶۵ و باندبندی سطری، خطوط متن (ارتفاع ۸..۱۴۰، حداقل ۲۵ پیکسل جوهر) را برمی‌گرداند؛ `build_line_contact_sheet` شیت PNG با برچسب `L1..Ln` برای انتخاب شماره خط مقدار نام و خط مرجع می‌سازد؛ `build_comparison_image` نوار نام (`A`) و یک یا دو خط مرجع (`B`/`C`) را با مقیاس مشترک (۲..۴×، سقف عرض ۱۶۰۰) و برچسب قرمز روی هم قرار می‌دهد (`build_pair_image` تک‌مرجعی برای سازگاری حفظ شده)؛ `inspect_identity_typography(image_bytes, *, client, trace=None, artifact_dir=None)` با دو فراخوانی VLM (locator + comparator) تفاوت فونت/اندازه/ضخامت را می‌سنجد و `(CheckStatus, list[Finding])` برمی‌گرداند. locator فهرست یک یا دو `reference_lines` می‌خواهد و پارسر هم `reference_lines` و هم `reference_line` قدیمی را می‌پذیرد؛ `_reference_indices` کاندیدهای با نسبت ارتفاع خارج از `0.6..1.5` به خط نام (مثل خطوط ادغام‌شدهٔ جدول) را حذف می‌کند. comparator با برچسب‌های `A/B/C` و فیلد اختیاری `differing_lines` کار می‌کند؛ mismatch با false شدن هر یک از `same_*`، `difference` در `{font,size,weight,multiple}` یا نام‌بردن نوار مرجع در `differing_lines` تعیین می‌شود (آستانهٔ اطمینان ≥۰٫۵؛ `HIGH` برای ≥۰٫۶). یافته `L3_NAME_FONT_MISMATCH` (`layer=3`) evidence شامل `source="typography_pass"`، `holder_line`، `reference_line`/`reference_lines`، `same_*`، `difference`، `confidence`، `differing_lines` (در صورت وجود)، `location_hint` و `deterministic_metrics` (ویژگی‌های قطعی خط و نسبت‌های holder/مرجع، فقط تشخیصی و بدون آستانهٔ هشدار خودکار) است؛ وضعیت‌ها: `found`، `passed` (تفاوت کم‌اطمینان/یکسان)، `not_applicable` (کمتر از دو خط یا نبود مرجع هم‌ارتفاع/معتبر)، `error` (تصویر خراب/JSON نامعتبر/`VLMError`) با شکست نرم. در `layer3_vlm.analyze(..., typography_check=False)` وضعیت در `subcheck_status["typography"]` ثبت می‌شود و `pipeline.run_analysis` مقدار `Settings.vlm_typography_check` (پیش‌فرض `True`، env `FRAUDGUARD_VLM_TYPOGRAPHY_CHECK`) را پاس می‌دهد. **آرتیفکت‌های دیباگ (ADR-067):** اگر `artifact_dir` داده شود (در pipeline: `artifacts/<run_id>/typography/`)، فایل‌های `contact_sheet.png`، `pair.png` و `typography_debug.json` (bbox خطوط، پاسخ خام/پارس‌شدهٔ locator/comparator، `deterministic_metrics`، وضعیت) نوشته می‌شوند و خطای نوشتن نرم است؛ این تصاویر حاوی PII هستند و فقط محلی/با retention ۳۰ روزه می‌مانند. ویژگی‌های قطعی `_line_metrics`: `line_width/height`، `ink_density`، `mean_ink_intensity`، `stroke_width_median` (قله‌های محلی Distance Transform)، `glyph_height/width_median` (مؤلفه‌های متصل)، `edge_energy_p95` (سوبل)، `mean_saturation` و `component_count`. محدودیت شناخته‌شده (تست دستی ۲۰۲۶-۱۲-۱۸): `gemini-3.1-flash-lite` حتی با دو مرجع و متن جدید comparator تفاوت فونت نام سند تقلبی `tdata/فریده شیری - Copy.jpg` را ندید (`passed`)؛ مدل قوی‌تر/provider جداگانه یا روش قطعی مطمئن‌تر در لیست بررسی بعدی است.
- **بازرس بصری و یافته‌های L3 (ADR-031/036):** `VisualAnomaly` در `schemas.py` (۹ کد `DIGIT_TAMPERING`, `WHITE_OUT_ERASE`, `FONT_MISMATCH`, `NAME_FONT_MISMATCH`, `NUMERAL_SCRIPT_INCONSISTENCY`, `ALIGNMENT_ANOMALY`, `HANDWRITTEN_ALTERATION`, `STAMP_SIGNATURE_SUSPICIOUS`, `PRICE_UNREALISTIC`؛ شدت فقط `low|medium|high`)؛ پاسخ VLM شامل `visual_anomalies` است و هر مورد به `Finding` با کد `L3_<CODE>`، `layer=3` و `evidence` شامل `anomaly_code`/`location_hint` تبدیل می‌شود. یافته HIGH با هر یک از کدهای `L3_DIGIT_TAMPERING`، `L3_WHITE_OUT_ERASE`، `L3_FONT_MISMATCH`، `L3_NAME_FONT_MISMATCH` یا `L3_NUMERAL_SCRIPT_INCONSISTENCY` در `scoring.py` کف حکم `manual_review` می‌سازد. چک‌لیست بصری (ADR-036) شامل بررسی ناهمگونی فونت/وزن/اندازه/تراز نام صاحب سند/بیمه‌شده/کد ملی (`NAME_FONT_MISMATCH`) و یکدستی خط ارقام در کل سند شامل مبالغ/تعدادها (`NUMERAL_SCRIPT_INCONSISTENCY` با `location_hint` دقیق) است.
- **قواعد prompt:** ✅ `SYSTEM_PROMPT` فارسی، VLM را صریحاً از جمع/ضرب/تفریق/تقسیم و هر محاسبه‌ای منع می‌کند، خروجی فقط `declared_total` چاپ‌شده روی سند را می‌خواند، قاعده ضدِ تصحیح خودکار ارقام دست‌کاری‌شده را الزامی می‌کند و فهرست بازرسی بصری اجباری (لکه سفید Paint، اختلاف فونت/تراز، دست‌نویس، قیمت نامعقول، مهر/امضای مشکوک) را برای `visual_anomalies` تعریف می‌کند. هر عدد محاسبه‌شده در گزارش نهایی از لایه ۴ می‌آید. مدل مطلع می‌شود که تاریخ ممکن است شمسی یا میلادی و اعداد/زبان سند فارسی یا انگلیسی باشد؛ `issue_date_raw` عیناً ثبت می‌شود و فیلدهای عددی با ارقام انگلیسی و بدون جداکننده هزارگان نوشته می‌شوند.
- **روایت فارسی:** VLM فقط دربارهٔ مشاهدات بصری/سندی می‌نویسد (مهر نامرتب، بازنویسی تاریخ، تناقض نام فروشنده). گزارش عددی نهایی با قالب قطعی در `ReportComposer` ساخته می‌شود.
- **Mock (ADR-051):** ✅ `MockVLMClient` فقط سایدکار `{sha256(image_bytes)}.mock.json` را از `sidecar_dir` برمی‌گرداند؛ نبود پوشه/سایدکار یا خطای خواندن → `VLMError` (هیچ دادهٔ مالی ساختگی ساخته نمی‌شود) و لایه ۳ نرم `ERROR` می‌شود. ساخت کلاینت فقط از `vlm/factory.py::build_vlm_client(settings)` انجام می‌شود و `Settings.vlm_mock_sidecar_dir` (env: `FRAUDGUARD_VLM_MOCK_SIDECAR_DIR`، پیش‌فرض `samples`) مسیر سایدکارها را تعیین می‌کند؛ ارزیاب Golden Set هم در حالت Mock از همین factory استفاده می‌کند. در نبود سایدکار، لایه ۴ `SKIPPED` و امتیازدهی حداقل `MANUAL_REVIEW` می‌دهد (نه `approve`). همیشه `mock=True` در گزارش ثبت می‌شود. تست‌ها فقط از mock/sidecar یا کلاینت اسکریپت‌شده استفاده می‌کنند.

### لایه ۴ — ممیزی ریاضی قطعی و امتیازدهی تطبیقی

| | |
|---|---|
| فایل | `layers/layer4_audit.py` + `scoring.py` + `persian.py` |
| ورودی | `InvoiceExtraction`، ادعاهای بیمه‌شده، گزارش لایه ۱ |
| خروجی | `Layer4Report` |

- **پول (ADR-052):** ✅ همه محاسبات با `Decimal` (I3). جمع ردیف‌ها از `line_total` یا `quantity × unit_price`؛ مقایسه با `declared_total` (سند یا ادعا) با تلورانس `max(1 واحد پول, 0.5% × |مرجع|)`؛ اختلاف هر بررسی جداگانه در فیلد خودش ثبت می‌شود: `items_subtotal_diff` (جمع ردیف‌ها در برابر جمع اقلام/جمع مرجع)، `subtotal_payable_diff` (مبلغ قابل پرداخت در برابر مقدار مورد انتظار از جمع/اجزا) و `claim_document_diff` (جمع سند در برابر مبلغ ادعاشده). هر فیلد فقط وقتی آن بررسی از تلورانس عبور کند پر می‌شود (وگرنه `None`) و یافته متناظر نیز `diff` دقیق را در `evidence` دارد؛ مقادیر صفر/منفی یافته می‌سازند. **رکورد ممیزی‌ها (ADR-057):** `audit` برای هر بررسی عددی انجام‌شده یک `AuditCheck` با `check_name` (`item_line_total[i]`، `item_shares_total[i]`، `items_subtotal`، `subtotal_split`، `subtotal_payable`، `items_total`، `split_payable`، `claim_document`)، `actual_value`، `expected_value`، `difference = actual - expected`، `tolerance` (از همان فرمول‌های تلورانس)، `source_fields`، `status` (`passed`/`found`) و `formula` ثبت می‌کند؛ حتی بررسی‌های PASSED با اختلاف صفر/داخل تلورانس هم رکورد دارند، ولی سه فیلد اختلاف سطح گزارش فقط در نقض تلورانس پر می‌شوند. `scoring.score` لیست `audit_checks` را بدون تغییر منتقل می‌کند.
- **تاریخ:** ✅ شمسی یا میلادی (سال‌اول: `YYYY/MM/DD`، `YYYY-MM-DD`، `YYYY.MM.DD`؛ ارقام فارسی/عربی/لاتین)؛ تقویم از بازه سال تشخیص داده می‌شود (جلالی ۱۲۰۰–۱۶۹۹، میلادی ۱۷۰۰–۲۲۰۰، فرمت مبهم → نامعتبر)؛ اعتبارسنجی با `jdatetime`/`datetime` (روز معتبر، سال کبیسه)، مقایسه روی خط زمانی میلادی، رد تاریخ آینده و تاریخ قدیمی‌تر از `max_invoice_age_days` (پیش‌فرض ۷۳۰)؛ `1405/09/26` و `2026-12-17` معادل‌اند و تفاوت تاریخ سند و ادعا (پس تبدیل) یافته MEDIUM است (ADR-020).
- **ناسازگاری‌ها:** ✅ اقلام با تعداد/مبلغ صفر یا منفی، `line_total ≠ quantity × unit_price`، جمع ردیف‌ها ≠ جمع اظهارشده، ادعای بیمه ≠ جمع سند، تاریخ نامعتبر/آینده/قدیمی/ناهمخوان (`L4_*`، I3). سه یافته تناقض عددی `L4_LINE_TOTAL_MISMATCH`/`L4_TOTAL_MISMATCH`/`L4_CLAIM_TOTAL_MISMATCH` (HIGH) برچسب صریح `TAMPERING_LABEL_FA = "نشانه احتمال دست‌کاری مبلغ در سند"` را در `detail_fa` و `evidence["fraud_label"]` دارند (ADR-028).
- **هویت و خط ارقام (ADR-035):** ✅ `persian.detect_digit_scripts(text)` مجموعه خطوط ارقام `persian`/`arabic`/`latin` را تشخیص می‌دهد. `layer4_audit._identity_findings(extraction)` روی فیلدهای خام `national_id_raw`، `invoice_number`، `issue_date_raw` اجرا می‌شود: ناهمگونی خط ارقام (بین فیلدها یا داخل یک فیلد) → `L4_NUMERAL_SCRIPT_MISMATCH` (HIGH، `layer=4`، evidence شامل `field_scripts`/`fields`/`scripts`)؛ کد ملی خام موجود با قالب یا رقم کنترل نامعتبر (تابع `is_valid_iranian_national_id`) → `L4_NATIONAL_ID_INVALID` (MEDIUM). این بررسی برای همه انواع سند حتی غیرمالی اجرا می‌شود و `math_ok`/تاریخ را تغییر نمی‌دهد.
- **امتیاز تطبیقی:** جزئیات در بخش ۷.
- **اسناد چندسطحی و غیرمالی (ADR-030):** `DocumentType` در `schemas.py`؛ در L4 اگر `subtotal` موجود باشد `sum(items)` با آن و تلورانس `max(100, 0.5%)` سنجیده می‌شود؛ اگر `subtotal` و `payable_total` هر دو موجود باشند `expected_payable = subtotal - discount + tax_and_fees - insurance_share` (یا معادله جایگزین `subtotal + tax_and_fees = payable_total`) و نقض هر معادله → `L4_TOTAL_MISMATCH` (HIGH با برچسب دست‌کاری)؛ در نبود `subtotal` و کسورات صفر، مقایسه قبلی `sum(items)` با `payable_total`/`declared_total`؛ ادعای درخواست با `payable_total` (یا `declared_total`) سنجیده می‌شود. ستون‌های `insurance_share`/`patient_share` ردیف با `line_total` کنترل می‌شوند. اسناد `police_report`/`medical_certificate` بدون مبلغ → یافته `L4_NON_FINANCIAL_DOCUMENT` (INFO) و کف حکم `manual_review` (در صورت یافته HIGH جعل → `reject`).
- **قطعیت:** این لایه تابع خالص است (بدون I/O) و خروجی‌اش با ورودی یکسان همیشه یکی است.

### Orchestrator (`pipeline.py`)

`pipeline.py` تنها جایی است که لایه‌ها را می‌شناسد و ADR-023 را پیاده می‌کند:

- **امضا:** `run_analysis(request: AnalysisRequest, *, settings: Settings, archive: PhashArchive | None = None, client: VLMClient | None = None, run_id: str | None = None, today: date | None = None) -> AnalysisReport`.
- **اعتبارسنجی سخت ورودی (پیش از هر اثر جانبی):** فایل ناموجود، `run_id` نامعتبر (الگوی `^[A-Za-z0-9_-]+$`؛ پیش‌فرض `uuid4().hex`)، تصویر غیرقابل خواندن (`load_image` → `UnreadableImageError`) و پیکربندی ناقص VLM در حالت غیر mock (`ValueError`). `run_id` هم پوشه آرتیفکت لایه ۲ و هم `doc_id` آرشیو است؛ `filename` برای مسیر فایل نام فایل و برای بایت‌ها `"upload"`.
- **کلاینت VLM:** تزریقی در اولویت؛ در غیر این صورت `vlm_mock_mode=True` → `MockVLMClient()` (بدون شبکه) و `False` → `OpenAICompatibleVLMClient` با `vlm_*` تنظیمات. کلاینت قبل از اجرای لایه‌ها ساخته می‌شود.
- **اجرای ترتیبی با خطای نرم:** لایه‌های ۰ تا ۴ با `time.perf_counter()` زمان‌گیری می‌شوند (`durations_ms` با کلیدهای `layer0..layer4`، اعداد صحیح نامنفی). هر خطای غیرمنتظره یک گزارش جایگزین معتبر با `status=error` می‌سازد (L0: `blur_score=0`، `phash_hex="0"*16`، `is_blurry=False`؛ L1: `metadata_state=stripped_unknown`؛ L2: `pixel_risk=0`؛ L3: بدون extraction/narrative با `model`/`mock` کلاینت؛ L4: خالی) و بقیه لایه‌ها ادامه می‌دهند؛ امتیازدهی طبق ADR-021 وزن لایه خطادار را حذف می‌کند.
- **زمینه لایه ۳ (ADR-062):** `pipeline.run_analysis` دیگر خلاصهٔ لایه‌های ۰ تا ۲ را به VLM-A نمی‌فرستد و `context` در `layer3_vlm.analyze` نادیده گرفته می‌شود (حذف Confirmation Bias طبق §۶.۱/§۶.۴ سند جدید). تابع `_build_layer3_context` (شامل وضعیت متادیتا/EXIF/hotspotها و بدون افشای عبارت «ناحیه مشکوک») برای ورودی VLM-B در مرحلهٔ ۳ (۳.۲/۳.۳) حفظ شده است.
- **آرشیو و آرتیفکت‌ها (ADR-028/055/067):** آرشیو فقط با `layer0_quality.analyze` (جست‌وجوی تکراری قبل از ثبت) به‌روزرسانی می‌شود؛ آرتیفکت‌ها فقط در `artifacts_dir / run_id /`: `heatmap.png`/`overlay.png` از L2، `report.json` از pipeline و در صورت اجرای پاس تایپوگرافی `typography/{contact_sheet.png,pair.png,typography_debug.json}` (حاوی تصویر/نام و کد ملی؛ محلی و مشمول retention)؛ نسخهٔ ذخیره‌شدهٔ گزارش با `privacy.sanitize_artifact_payload` ماسک می‌شود (نام‌ها/vendor، کد ملی، توضیح اقلام/مهر/روایت و بخش روایتِ `plain_report_fa` با `***`/ماسک رقم؛ در حالی که `AnalysisReport` برگشتی در حافظه کامل است). خطای `OSError` نوشتن گزارش لاگ می‌شود و تحلیل را نمی‌شکند. در خطای لایه ۰ آرشیو دست‌نخورده می‌ماند. در پایان هر تحلیل `retention.prune_old_artifacts(settings.artifacts_dir, settings.artifact_retention_days)` (پیش‌فرض ۳۰ روز) ورودی‌های کهنه‌تر را حذف می‌کند.
- **ترکیب خروجی:** `scoring.score` روی خروجی ممیزی L4 اجرا و گزارش امتیازدهی‌شده در `AnalysisReport.layer4` می‌نشیند؛ `AnalysisReport.findings` تجمیع یافته‌های پنج لایه با ترتیب شدت نزولی سپس لایه صعودی (پایدار) است؛ `plain_report_fa` از `ReportComposer` ساخته می‌شود؛ `risk_score`/`risk_level`/`decision` از L4 امتیازدهی‌شده کپی می‌شوند و `created_at` UTC است.
- **پاسخ خام VLM و ابزار مقایسه (ADR-042/055):** `layer3_vlm.analyze(..., trace=list)` و `inspect_identity_typography(..., trace=list)` هر فراخوانی را با `stage` (`main`/`repair`/`quality_repair`/`typography_locator`/`typography_comparator`/`digit_scripts`)، `model`، `mock` و `response_text` یا `error` در trace ثبت می‌کنند. `pipeline.run_analysis` پس از نوشتن `report.json` فقط وقتی `Settings.store_raw_vlm=True` باشد فایل `artifacts/<run_id>/vlm_raw.json` را با `run_id`، `created_at` (UTC ISO)، `model`، `mock`، `latency_ms` و `calls` می‌نویسد (پیش‌فرض `False`؛ بدون فایل خام)؛ رشته‌ها با `logs.redact_secrets` و `privacy.sanitize_vlm_response_text` (ماسک نام/کد ملی/نarrative/description/stamps) پاک‌سازی می‌شوند و خطای `OSError` نرم است. `scripts/compare_vlm_models.py` با `compare_models(...)`/CLI برای هر (مدل، تصویر) یک `Settings(vlm_mock_mode=False)` و آرشیو موقت ایزوله می‌سازد و خلاصه sanitized (`decision`، `risk_score`، `findings`، `layer3_latency_ms`، `vlm_raw_path` فقط در صورت وجود فایل، `error`) را در `comparison.json` ذخیره می‌کند؛ ذخیرهٔ raw فقط با `--store-raw-vlm`/`store_raw_vlm=True` است و کلید API هرگز در خروجی/آرتیفکت نوشته نمی‌شود. لاگ‌های pipeline هیچ PII استخراجی (نام/کد ملی/شرح اقلام/روایت) ندارند و نام فایل در لاگ به `file-<hash8><ext>` هش می‌شود.
- **ورودی VLM-B (ADR-063):** پس از ساخت `evidence_package`، `pipeline.run_analysis` تابع `vlm.review_input.prepare_vlm_review_input(package=..., rgb=..., heatmap_file=artifacts/<run_id>/heatmap.png, overlay_file=.../overlay.png)` را صدا می‌زند (خطا نرم و لاگ می‌شود) و لاگ `vlm review input prepared run_id=... panels=... crops=... review_text_chars=...` را ثبت می‌کند. خروجی شامل `review_text` (JSON کامل `EvidencePackage` با `audit_checks`، `classical_evidence` دارای `applicable`/`limitations_fa`، `missing_checks`، `archive_matches`)، `sheet_png` (برگهٔ برچسب‌دار ORIGINAL/OVERLAY/HEATMAP/CROP با مقیاس حداکثر عرض ۴۸۰ پیکسل برای هر پنل)، `panels` و `crops` (حداکثر ۴ برش clamp/یکتا از bbox شواهد کلاسیک) است. فایل‌های `heatmap.png`/`overlay.png` در صورت وجود خوانده و در `evidence_package.image_quality["heatmap_path"/"overlay_path"]` هم ارجاع داده می‌شوند؛ فایل غایب/خراب نادیده گرفته می‌شود. هنوز فراخوانی VLM-B (مرحلهٔ ۳.۳) انجام نمی‌شود؛ برش‌های ناحیهٔ مبلغ/تاریخ بر اساس bbox فیلدهای VLM-A پس از افزودن `ExtractedField` (بخش ۵.۳/۶.۳) تکمیل خواهند شد.
- **اجرای VLM-B (ADR-064):** اگر `Settings.vlm_review_enabled=True` (پیش‌فرض؛ env `FRAUDGUARD_VLM_REVIEW_ENABLED`) و `review_input` آماده باشد، `pipeline.run_analysis` پس از ممیزی و ساخت `EvidencePackage` تابع `vlm.reviewer.review_evidence(client=vlm_b_client, review_input=review_input, trace=vlm_trace)` را صدا می‌زند. این تابع برگهٔ PNG (`sheet_png`, `mime_type="image/png"`) را همراه `VLM_B_SYSTEM_PROMPT` (۱۰ قاعدهٔ بخش ۸.۳ + طرح JSON خروجی) و `user_prompt` حاوی `review_text` (JSON بستهٔ شواهد) و فهرست پنل‌ها به مدل می‌فرستد؛ پاسخ با `VLMReviewResult` (سخت‌گیرانه) پارس می‌شود و در خطای JSON/اسکیما حداکثر یک ترمیم (`stage="review_repair"`) انجام می‌شود؛ `VLMError`/پاسخ نامعتبر نهایی → `ReviewOutcome(status=ERROR, review=None)` بدون شکستن تحلیل. خروجی در `AnalysisReport.vlm_review` قرار می‌گیرد و trace (`review`/`review_repair`) وارد `vlm_raw.json` (در صورت `store_raw_vlm=True`) می‌شود؛ لاگ `vlm review done run_id=... status=... model=... mock=... latency_ms=... assessment=...` فقط بدون متن حساس ثبت می‌شود. در این گام VLM-B تصمیم/امتیاز/یافته‌ها را تغییر نمی‌دهد (موتور سیاست و Fallback در ۳.۴)؛ در حالت Mock بدون سایدکار مخصوص برگه، فراخوانی VLM-B نرم شکست می‌خورد و `vlm_review=None` می‌ماند. (ADR-068: در حالت ساخت خودکار، `vlm_b_client` از اتصال نقش B می‌آید؛ در حالت کلاینت تزریقی همان کلاینت واحد استفاده می‌شود.)
- **تکمیل بستهٔ شواهد و گزارش شفاف (ADR-073):** `pipeline.build_evidence_package` اکنون یافته‌های همهٔ لایه‌ها (۰ تا ۴) را به `EvidenceItem` تبدیل می‌کند: لایه ۳ با sourceهای `typography` (تایپوگرافی)، `digit_scripts` (خط ارقام)، `vlm_visual` (visual_anomalies) و `vlm_extraction` (کیفیت استخراج)؛ لایه ۴ با `source="audit"`؛ `raw_metrics` شامل `location_hint` و شواهد یافته است تا VLM-B و سیاست همهٔ یافته‌ها را ببینند. `policy._strong_evidence_groups` یافته‌های L4 هم‌ارز audit check را با همان گروه `audit:<check>` و یافته‌های خط ارقام L3/L4 را در یک گروه `shared:numeral_script` ادغام می‌کند تا یک ایراد دو بار شمرده نشود؛ اما هر گروه قوی مستقل باید توسط VLM-B پوشش داده شود. Prompt VLM-B صریحاً پوشش همهٔ محورها/یافته‌های قوی با توضیح فارسی و `location_hint` را می‌خواهد. `report.py` نام‌های فنی را با `humanize_identifiers_fa` فارسی می‌کند، به هر یافته «محل تقریبی» (`finding_location_fa`) اضافه می‌کند، audit checkهای ناموفق را با مقدار سند/مورد انتظار/اختلاف چاپ می‌کند، خط جمع‌بندی یافته‌ها را می‌آورد و عنوان بخش روایت را به «مشاهدات بصری اولیهٔ VLM-A (توصیفی؛ فهرست کامل یافته‌ها در بخش «یافته‌ها» است)» تغییر می‌دهد (`privacy._NARRATIVE_HEADER` هم‌راستا شد). `app.py` در کارت یافته‌ها متن فارسی و محل تقریبی را نشان می‌دهد و در صورت یافتهٔ `L3_NAME_FONT_MISMATCH` تصاویر `typography/pair.png` و `typography/contact_sheet.png` را در expander نمایش می‌دهد. `layer2_pixel` متن کمکی جدا برای `color_channels` («آمار رنگ جوهر...») و توضیح SRM با امتیاز خام بالا ولی بدون hotspot دارد.
- **اعتبارسنجی VLM-B و موتور سیاست (ADR-065):** `policy.validate_vlm_review(review, package)` خروجی VLM-B را پیش از پذیرش بررسی می‌کند: `key_evidence_ids` و `conflicts[].evidence_ids` فقط از شناسه‌های بسته (`classical_evidence[].evidence_id` ∪ `audit_checks[].check_name`)؛ شواهد قوی (`classical_evidence` با `status=found` و شدت HIGH/CRITICAL + `audit_checks` با `status=found`) در گروه‌های مستقل (هم‌bboxهای پیکسلی یک گروه) نباید بدون ذکر در `key_evidence_ids` یا ثبت در `conflicts` حذف شوند؛ `assessment=NO_SIGNIFICANT_SIGNAL` فقط با نبود شواهد قوی، پوشش کامل (`missing_checks` خالی و `analysis_coverage >= 1`) و `priority=LOW`/`public_action=NO_SIGNIFICANT_SIGNAL` مجاز است؛ assessment مشکوک باید شاهد ذکر کند و `summary_fa` غیرخالی باشد. `vlm.reviewer.review_evidence(..., validator=...)` نقض سیاست را در همان یک تلاش ترمیم بررسی می‌کند؛ در صورت شکست نهایی `ReviewOutcome(status=error, review=None, validation_errors=...)` برمی‌گردد. `policy.evaluate_policy(package, vlm_review=..., vlm_review_errors=...)` قواعد Fallback را اجرا و `(PublicResult, InternalResult)` می‌سازد: پیام عمومی همیشه از قالب‌های ثابت `PUBLIC_MESSAGES_FA` (بدون آستانه/Prompt/متن VLM)؛ تار بی‌شاهد → `RESUBMIT_REQUIRED`/`INCONCLUSIVE`؛ تار با شاهد قوی → `UNDER_REVIEW` با حفظ شک؛ ≥۲ گروه قوی مستقل → `HIGH_SUSPICION`/`HIGH` (و `CRITICAL` فقط با ≥۲ گروه و پیشنهاد CRITICAL از VLM)؛ یک گروه قوی → `SUSPICIOUS`/`MEDIUM`؛ شاهد ضعیف تنها → `SUSPICIOUS`/`MEDIUM` هرگز `CRITICAL`؛ VLM غایب/خطادار با شاهد مشکوک → `UNDER_REVIEW`/`SUSPICIOUS` (یا `HIGH_SUSPICION`) با `analysis_status=PARTIAL`؛ VLM غایب بی‌شاهد → `TEMPORARILY_UNAVAILABLE`/`INCONCLUSIVE` (هرگز سالم)؛ نبود بررسی‌های ضروری (`extraction`/`math_audit`) → `INSUFFICIENT`؛ پوشش صفر → `TEMPORARILY_UNAVAILABLE`/`ANALYSIS_FAILED`؛ تضادها در `InternalResult.conflicts` ثبت می‌شوند. `run_analysis` این خروجی دوگانه را در `AnalysisReport.public_result`/`internal_result` می‌گذارد؛ `Decision`/امتیازدهی قدیمی بدون تغییر باقی است.
- **کلاینت‌های نقش‌محور VLM-A/VLM-B (ADR-068):** `Settings` فیلدهای اختیاری `vlm_a_base_url`/`vlm_a_api_key`/`vlm_a_model` و `vlm_b_base_url`/`vlm_b_api_key`/`vlm_b_model` (envهای `FRAUDGUARD_VLM_A_*`/`FRAUDGUARD_VLM_B_*`) دارد که هر فیلد خالی/None مستقلاً به `vlm_*` پایه fallback می‌کند؛ `Settings.vlm_connection(role)` یک `VLMConnection(base_url, api_key, model)` برمی‌گرداند و `Settings.vlm_api_keys()` کلیدهای یکتای پایه+نقش‌ها را می‌دهد. `vlm.factory.build_vlm_client(settings, role="a")` و `build_vlm_clients(settings) -> (A, B)` در حالت Mock دو `MockVLMClient` جدا با همان `sidecar_dir` و در حالت واقعی دو `OpenAICompatibleVLMClient` با مدل/Provider هر نقش می‌سازند. `pipeline.run_analysis` بدون `client` تزریقی، VLM-A (استخراج/ترمیم/`digit_scripts`/تایپوگرافی locator+comparator) را با `vlm_a_client` و VLM-B (`review_evidence`) را با `vlm_b_client` اجرا می‌کند؛ با `client` تزریقی هر دو نقش همان کلاینت را می‌گیرند (سازگاری تست‌ها/اسکریپت‌ها). همهٔ کلیدهای API در `register_secret` ثبت می‌شوند و شروع/خطای ساخت کلاینت `model_a`/`model_b` را لاگ می‌کند؛ داشبورد هر دو مدل را نشان می‌دهد و همهٔ کلیدهای نقش‌ها را register می‌کند. پیشنهاد کاربر: VLM-A قوی‌تر (دید/استخراج/تایپوگرافی) و VLM-B سبک‌تر/ارزان‌تر (تحلیل نهایی)؛ هشدار: VLM-B نباید خیلی ضعیف باشد چون باید JSON و قواعد سیاست را رعایت کند. سوییچ خودکار چند کلید/مدل در خطا هنوز پیاده نشده است. (ADR-067: تایپوگرافی زیرمجموعهٔ نقش A است، پس مدل قوی‌تر A می‌تواند محدودیت تشخیص فونت را بهبود دهد.)
- **لاگ‌گیری (J3-fix، ADR-027 + ADR-028):** کتابخانه handler نمی‌سازد؛ `logs.configure_logging` فقط از داشبورد صدا زده می‌شود. `run_analysis` همهٔ کلیدهای API (پایه و نقش‌ها) را در `register_secret` ثبت می‌کند و شروع تحلیل، خطای `load_image`/ساخت کلاینت VLM، `logger.exception` با traceback در fallback هر لایه، وضعیت/زمان لایه‌ها، لاگ شواهد `analysis evidence` (run_id، `pixel_risk`، hotspots شامل bbox/score/method، اعداد استخراج‌شده شامل `declared_total` و مقادیر هر ردیف، و یافته‌ها شامل layer/code/severity)، مسیر یا خطای نوشتن `report.json` و تصمیم/ریسک نهایی را لاگ می‌کند؛ `layer3_vlm` خطای VLM/پارس/ترمیم را لاگ می‌کند. `RedactingFormatter` سکرت‌های ثبت‌شده و الگوهای `AIza...`/`sk-...`/`Bearer ...`/`api_key=...` را در پیام و traceback ماسک می‌کند.

### گزارش فارسی (`report.py` — `ReportComposer`)

- **مرز محاسبه:** گزارش از خروجی آماده لایه‌ها و `Layer4Report` امتیازدهی‌شده ساخته می‌شود و هیچ محاسبه‌ای روی پول/تاریخ انجام نمی‌دهد؛ تنها قالب‌بندی اعداد با ارقام فارسی (`format_money_fa(..., unit="")`) است (ADR-022).
- **بخش‌ها (ADR-052):** عنوان و شناسه ادعا (اختیاری)؛ «نتیجه کلی» (تصمیم، سطح ریسک، امتیاز از ۱۰۰)؛ «ممیزی عددی و تاریخ» (وضعیت جمع، سپس فقط اختلاف‌های غیرصفر با برچسب مخصوص هر بررسی: «اختلاف جمع اقلام»، «اختلاف مبلغ قابل پرداخت»، «اختلاف جمع سند با مبلغ ادعاشده»؛ هیچ فیلد صفر یا «اختلاف جمع کل» عمومی چاپ نمی‌شود؛ وضعیت تاریخ، وضعیت متادیتا)؛ «یافته‌ها» (همه یافته‌های لایه‌ها، مرتب بر اساس شدت نزولی و سپس شماره لایه صعودی با حفظ ترتیب ورودی)؛ «روایت مشاهدات سند (توصیفی)» فقط اگر `narrative_fa` غیرخالی باشد؛ یادداشت خطای لایه‌ها فقط برای `status=error` و زیربررسی‌های `error` لایه ۳ (ADR-054: «تایپوگرافی نام»، «بازبینی خط ارقام»). اگر لایه ۱ `error` باشد، وضعیت متادیتا «نامشخص (خطا در بررسی متادیتا)» نمایش داده می‌شود (ADR-023).
- **قطعیت:** `ReportComposer().compose(*, layer0..layer4, claim_id=None) -> str` تابع خالص و قطعی است؛ ورودی را تغییر نمی‌دهد.

## ۶. مدل داده (`schemas.py` — لایه ۰ تا ۴ و گزارش نهایی پیاده شده)

| مدل | فیلدهای کلیدی | نکته |
|---|---|---|
| `AnalysisRequest` | `file_path` یا `file_bytes`, `declared_total`, `declared_date`, `claim_id` | دقیقاً یکی از دو مسیر/بایت |
| `LayerStatus` (enum) | `ok`, `warning`, `error`, `skipped` | برای شکست نرم |
| `CheckStatus` (enum) | `passed`, `found`, `error`, `skipped`, `not_applicable` | ✅ ADR-054؛ وضعیت مستقل هر زیربررسی/منبع شاهد (مرحلهٔ ۱.۵ و پایهٔ `EvidenceItem` مرحلهٔ ۲)؛ `error` هرگز با «یافته‌ای نیست» یکی نیست |
| `Finding` | `code`, `severity`, `title_fa`, `detail_fa`, `evidence`, `layer` | واحد مشترک همه یافته‌ها |
| `EvidenceItem` | `evidence_id`, `source`, `code`, `status`, `severity`, `summary_fa`, `raw_metrics`, `bbox`, `image_artifact_path`, `applicable`, `applicability_reason_fa`, `limitations_fa` | ✅ ADR-056؛ قرارداد استاندارد شواهد کلاسیک/VLM (بخش ۵.۲ سند)؛ `status` از `CheckStatus`؛ اگر `applicable=False` یا `status=not_applicable` باشد `applicability_reason_fa` الزامی است؛ `bbox=(x,y,w,h)` با `x,y>=0` و `w,h>0` |
| `AuditCheck` | `check_name`, `actual_value`, `expected_value`, `difference`, `tolerance`, `source_fields`, `status`, `formula` | ✅ ADR-057؛ قرارداد رکورد هر ممیزی عددی L4 (بخش ۵.۴ + `formula` اختیاری)؛ `difference = actual_value - expected_value` (اگر سه مقدار موجود باشند اعتبارسنجی می‌شود)؛ `status` از `CheckStatus` (`passed`/`found`) |
| `Layer0Report` | `status`, `blur_score`, `is_blurry`, `phash_hex`, `duplicate_candidates`, `findings` | ✅ پیاده‌شده |
| `Layer1Report` | `status`, `metadata_state`, `exif`, `xmp`, `editor_markers`, `messenger_markers`, `timestamp_anomalies`, `findings` | ✅ پیاده‌شده؛ `exif` دیکشنری نام‌تگ→مقدار رشته‌ای |
| `Layer2Report` | `status`, `image_format`, `heatmap_path`, `overlay_path`, `hotspots`, `pixel_risk`, `detector_scores`, `detector_evidence`, `findings` | ✅ G1 + ADR-059/060/069؛ `image_format` نرمال‌شده به حروف بزرگ (یا None)؛ `hotspots: list[Hotspot]` با `bbox=(x,y,w,h)`؛ `detector_scores` نگاشت نام Detector (`ela`/`srm`/`erasure`) به امتیاز خام finite در `[0,100]`؛ `detector_evidence` یک `EvidenceItem` استاندارد برای هر Detector (شامل `applicable`/`applicability_reason_fa`/`limitations_fa`/score/bbox/overlay) |
| `PixelForensicsResult` | `method`, `score`, `heatmap`, `applicable`, `applicability_reason_fa`, `limitations_fa`, `raw_metrics` | ✅ G1 + ADR-060/069؛ `raw_metrics` دیکشنری JSON-safe/متناهی (برای ELA شامل `qualities`/`tail_score`/`percentiles`/`quality_results` و آمار کانال‌ها)؛ قرارداد خروجی detectorها؛ `heatmap` آرایه `float32` دوبعدی در `[0,1]` است و در JSON نمی‌آید (`exclude`)؛ اگر `applicable=False` باشد دلیل غیرخالی الزامی است |
| `Layer3Report` | `status`, `extraction`, `narrative_fa`, `model`, `mock`, `latency_ms`, `findings`, `subcheck_status` | ✅ H1 + ADR-054؛ `latency_ms >= 0`؛ `subcheck_status` نگاشت نام زیربررسی (`typography`/`digit_scripts`) به `CheckStatus` (در گزارش‌های OK؛ در خطای کامل پیش از زیربررسی‌ها خالی) |
| `DocumentType` (enum) | `medical_prescription`, `hospital_bill`, `medical_certificate`, `auto_repair`, `police_report`, `general_invoice`, `unknown` | ✅ ADR-030؛ تشخیص نوع سند توسط L3 |
| `InvoiceExtraction` | `document_type`, `vendor_name`, `holder_name`, `national_id_raw`, `invoice_number`, `issue_date_raw`, `items`, `subtotal`, `discount`, `tax_and_fees`, `insurance_share`, `patient_copay`, `non_covered_total`, `payable_total`, `declared_total`, `stamps`, `handwritten` | ✅ H1 + ADR-030 + ADR-035 + ADR-040؛ ادعا، نه حقیقت؛ فیلدهای مالی جدید پیش‌فرض `None`؛ `holder_name`/`national_id_raw` متن خام هویت را با خط ارقام اصلی نگه می‌دارند؛ اجزای پرداخت عمومی برای هر نوع سند |
| `InvoiceItem` | `description`, `quantity`, `unit_price`, `line_total`, `insurance_share`, `patient_share` | ✅ H1 + ADR-030؛ مقادیر عددی `Decimal \| None` |
| `Layer4Report` | `status`, `math_ok`, `items_subtotal_diff`, `subtotal_payable_diff`, `claim_document_diff`, `date_valid`, `weights_used`, `risk_score`, `risk_level`, `decision`, `findings`, `audit_checks` | ✅ I2 + ADR-052/057 (سه اختلاف تفکیک‌شده جای `total_diff` + لیست `AuditCheck`)؛ `RiskLevel` و `Decision` enum؛ `risk_score ∈ [0,100]` |
| `EvidencePackage` | `analysis_id`, `image_quality`, `classical_evidence`, `extraction`, `audit_checks`, `missing_checks`, `analysis_coverage`, `archive_matches` | ✅ ADR-058؛ قرارداد بستهٔ ورودی VLM-B/سیاست (بخش ۵.۵)؛ `analysis_coverage ∈ [0,1]`؛ `analysis_id` غیرخالی؛ در `AnalysisReport.evidence_package` قرار می‌گیرد و در pipeline توسط `build_evidence_package` ساخته می‌شود |
| `PublicStatus`/`InternalVerdict`/`InternalPriority`/`AnalysisStatus`/`ReviewAssessment` (enum) | مقادیر بند ۴/۵ سند: `RESUBMIT_REQUIRED/UNDER_REVIEW/NO_SIGNIFICANT_SIGNAL/TEMPORARILY_UNAVAILABLE`، `NO_SIGNIFICANT_SIGNAL/SUSPICIOUS/HIGH_SUSPICION/INCONCLUSIVE/ANALYSIS_FAILED`، `LOW/MEDIUM/HIGH/CRITICAL`، `COMPLETE/PARTIAL/INSUFFICIENT/FAILED`، `NO_SIGNIFICANT_SIGNAL/SUSPICIOUS/HIGH_SUSPICION/INCONCLUSIVE` | ✅ ADR-061؛ خروجی عمومی و داخلی از هم جدا هستند و نباید با `Decision` جایگزین شوند |
| `VLMReviewResult` | `assessment`, `summary_fa`, `key_evidence_ids`, `conflicts`, `missing_evidence`, `recommended_public_action`, `recommended_internal_priority` | ✅ ADR-061؛ قرارداد خروجی VLM-B (بخش ۵.۶) |
| `PublicResult` | `status`, `message_fa`, `analysis_id` | ✅ ADR-061؛ خروجی کاربر (بخش ۵.۷)؛ `message_fa`/`analysis_id` غیرخالی؛ نباید آستانه/Prompt/پاسخ خام داشته باشد |
| `InternalResult` | `verdict`, `priority`, `review_required`, `analysis_status`, `evidence_coverage`, `conflicts`, `vlm_review` | ✅ ADR-061؛ نتیجهٔ داخلی (بخش ۵.۷)؛ `evidence_coverage ∈ [0,1]`؛ `vlm_review` اختیاری |
| `AnalysisReport` | `run_id`, `created_at`, `claim_id`, `layer0..layer4`, `findings`, `risk_score`, `risk_level`, `decision`, `plain_report_fa`, `durations_ms`, `evidence_package`, `vlm_review`, `public_result`, `internal_result` | ✅ I2 + I6 + ADR-058/064/065؛ `created_at` UTC-aware؛ `durations_ms` کلیدهای `layer0..layer4` نامنفی؛ `evidence_package` خروجی `build_evidence_package`؛ `vlm_review` خروجی VLM-B؛ `public_result`/`internal_result` خروجی موتور سیاست (پیش‌فرض `None` برای سازگاری) |

قواعد:

- همه مدل‌ها `model_config = ConfigDict(extra="forbid")` دارند تا خطای تایپ زودتر دیده شود.
- Enumها در `schemas.py` تعریف می‌شوند، نه در لایه‌ها.
- `AnalysisReport.model_dump_json(indent=2)` باید بدون خطا کار کند (تست قرارداد).

## ۷. امتیازدهی تطبیقی

```
risk = clamp( Σ wᵢ · sᵢ + penalties , 0 , 100 )      Σ wᵢ = 1 , sᵢ ∈ [0,100]
```

`sᵢ` امتیاز ریسک هر لایه است (بالاتر = مشکوک‌تر). وزن‌ها بر اساس **شواهد موجود** انتخاب می‌شوند:

| سیگنال | وزن پایه | متادیتای سالم/ویرایش‌شده | متادیتای پاک‌شده (`stripped_*`) |
|---|---|---|---|
| L1 متادیتا | 0.20 | 0.22 | 0.06 |
| L2 پیکسلی | 0.25 | 0.22 | 0.32 |
| L3 VLM | 0.20 | 0.20 | 0.26 |
| L4 ریاضی/تاریخ | 0.35 | 0.36 | 0.36 |
| **جمع** | **1.00** | **1.00** | **1.00** |

قواعد تکمیلی:

- **حذف EXIF هشدار نرم است:** فقط وقتی متادیتا «پاک‌شده» تلقی می‌شود که هیچ نشانه ویرایش و هیچ تگ دوربینی نباشد. اگر نشانه Photoshop/GIMP/Canva پیدا شود، متادیتا خودش شاهد قوی است و وزنش کم نمی‌شود.
- **امتیاز هر لایه (`sᵢ`):** در لایه‌های یافته‌محور (L1/L3/L4) بیشینه شدت یافته‌های آن لایه: `info=0`, `low=15`, `medium=45`, `high=75`, `critical=100`؛ در L2 همان `pixel_risk` (ADR-021).
- **خطای لایه:** لایه‌های `error`/`skipped` از جمع وزن‌ها حذف و وزن‌های موجود به نسبت بازنرمال می‌شوند (`weights_used` در `Layer4Report`، گرد تا ۶ رقم اعشار)؛ اگر L1 ناموجود باشد `weights_base` مبنا است؛ اگر همه لایه‌ها ناموجود باشند `weights_used={}` و تصمیم حداقل `manual_review`.
- **پنالتی لایه ۰:** تکراری `+12` امتیاز (و حداقل تصمیم `manual_review`). تاری امتیاز را بالا نمی‌برد ولی `confidence` را کم و تصمیم را حداقل `manual_review` می‌کند. امتیاز نهایی تا ۱۰۰ محدود و تا ۲ رقم اعشار گرد می‌شود.
- **آستانه تصمیم** (قابل تنظیم در `config.py`):

| امتیاز | سطح ریسک | تصمیم پیشنهادی |
|---|---|---|
| 0–24 | `low` | `approve` |
| 25–49 | `medium` | `manual_review` |
| 50–74 | `high` | `reject` |
| 75–100 | `critical` | `reject` + ارجاع به بازرسی |

- **کف حکم سخت برای تناقض عددی (ADR-028):** اگر یافته `HIGH` با کد `L4_LINE_TOTAL_MISMATCH`، `L4_TOTAL_MISMATCH` یا `L4_CLAIM_TOTAL_MISMATCH` وجود داشته باشد، `decision` حداقل `reject` می‌شود (حتی اگر امتیاز وزنی `low`/`medium` باشد و `risk_level` را پایین‌تر نشان دهد؛ `refer_inspection` هرگز پایین نمی‌آید). یافته MEDIUM همین کدها کف نمی‌سازد.
- **کف Fail-Safe اسناد خوانده‌نشده/ناقص (ADR-029):** اگر `layer3.status=error`، `layer4.status in {error, skipped}`، `layer4.math_ok is False`، `layer4.date_valid is False` یا یافته‌ای با کدهای `L4_EXTRACTION_INCOMPLETE`/`L4_UNVERIFIABLE_DOCUMENT`/`L4_NON_FINANCIAL_DOCUMENT`/`L4_NUMERAL_SCRIPT_MISMATCH`/`L4_NATIONAL_ID_INVALID`/`L4_PAYMENT_ROLE_SWAP_SUSPECTED` (ADR-043) وجود داشته باشد، `decision` حداقل `manual_review` می‌شود (بدون تغییر امتیاز/سطح وزنی و بدون پایین‌آوردن `reject`/`refer_inspection`).
- **کالیبراسیون سند غیرمالی (ADR-048):** در `scoring._NON_FINANCIAL_FORGERY_CODES`، کد `L3_STAMP_SIGNATURE_SUSPICIOUS` وجود ندارد؛ مهر/امضای مشکوک به‌تنهایی در سند غیرمالی فقط از طریق کف `L4_NON_FINANCIAL_DOCUMENT` به `manual_review` می‌رود و باعث `reject` خودکار نمی‌شود. برای `reject` سند غیرمالی باید حداقل یک نشانه HIGH جعل دیگر (`L1_EDITOR_MARKERS`, `L1_THUMBNAIL_MISMATCH`, `L3_DIGIT_TAMPERING`, `L3_WHITE_OUT_ERASE`, `L3_FONT_MISMATCH`, `L3_NAME_FONT_MISMATCH`, `L3_NUMERAL_SCRIPT_INCONSISTENCY`, `L3_ALIGNMENT_ANOMALY`, `L3_HANDWRITTEN_ALTERATION`) یا تناقض عددی/تاریخ وجود داشته باشد.
- **جمع ردیف‌ها و سند ناقص (ADR-029/052):** در `layer4_audit`، ردیف با هر سه فیلد عددی `None` توضیحی/غیرمالی است و مانع جمع سایر ردیف‌ها نمی‌شود (ایندکس‌ها در `evidence["non_financial_indices"]` یافته `L4_TOTAL_MISMATCH`)؛ ردیف نیمه‌کاره، همه-ردیف‌های-بدون-مبلغ یا `items` خالی با `declared_total=None` → یافته `L4_EXTRACTION_INCOMPLETE` (`MEDIUM`)، `math_ok=False` و هر سه فیلد اختلاف `None`. در گزارش، «جمع‌های فاکتور ناسازگار است.» فقط با کد تناقض جمع یا وجود اختلاف غیرصفر در یکی از سه فیلد چاپ می‌شود؛ وگرنه «بررسی ریاضی نیازمند بازبینی است (مقدار غیرمثبت یا اطلاعات ناقص در اقلام).». 
- وزن‌ها و آستانه‌ها در `config.py` متمرکزند؛ تست‌ها نرمال‌بودن وزن‌ها و یکنوایی آستانه‌ها را قفل می‌کنند.

## ۷.۵ API عمومی/داخلی و بازخورد تیم (ADR-076)

- **ورودی ASGI:** `src/fraudguard/api.py` → `create_app(settings=None, *, client=None, clock=None)`؛ `api.py` ریشه با `Settings()`، `configure_logging(settings.log_dir)` و `create_app` برای `uvicorn api:app --host 127.0.0.1 --port 8000`. هستهٔ `fraudguard` مستقل از Streamlit است و هیچ منطق تحلیلی در Endpointها نیست؛ همهٔ مسیرها `pipeline.run_analysis` را صدا می‌زنند.
- **`POST /v1/analyses`:** multipart با `file` (فقط JPEG/PNG بر اساس Magic Bytes، نه پسوند) و فیلدهای اختیاری `declared_total`/`declared_date`/`claim_id`؛ محدودیت‌ها: `max_upload_bytes` (پیش‌فرض ۱۵٬۰۰۰٬۰۰۰ بایت؛ middleware `Content-Length` + سقف خواندن)، `max_image_pixels` (در `imaging.load_image`)، `SlidingWindowRateLimiter` درون‌حافظه‌ای per-client (`rate_limit_requests`/`rate_limit_window_seconds`؛ 429 + `Retry-After`)، timeout VLM از `vlm_timeout_seconds`؛ `analysis_id=uuid4().hex` به‌عنوان `run_id`؛ موفقیت → JSON فقط با سه کلید `PublicResult` (`status`، `message_fa`، `analysis_id`)؛ خطای اعتبارسنجی/تصویر → ۴۰۰/۴۱۵/۴۱۳ عمومی؛ خطای غیرمنتظرهٔ پایپ‌لاین → ۵۰۳ با `PublicResult(status=TEMPORARILY_UNAVAILABLE)` و همان `analysis_id` بدون افشای کلید/Prompt/آستانه/مسیر. `GET /v1/analyses/{analysis_id}/public` فقط `public_result` ذخیره‌شده را با `PublicResult` سخت‌گیرانه برمی‌گرداند (نبود/نامعتبر → ۵۰۳ یا ۴۰۴؛ regex شناسه + بررسی `resolve` زیر `artifacts_dir`).
- **مسیرهای داخلی (`/internal/v1/...`):** احراز هویت Bearer با `FRAUDGUARD_INTERNAL_API_TOKEN` (مقایسهٔ `secrets.compare_digest`؛ خالی = ۵۰۳ غیرفعال؛ غلط/نبود = ۴۰۱ با `WWW-Authenticate: Bearer`؛ توکن در `register_secret` ثبت می‌شود). `GET /internal/v1/analyses/{id}`: `{analysis_id, report, reviews, latest_review, reviewed, total_duration_ms, document_url}`؛ `report` همان `report.json` ماسک‌شده شامل شواهد/آمار خام/bbox/خروجی VLM-A/نتیجهٔ VLM-B/تضادها/مدل‌ها (`layer3.model`، `vlm_review_model`/`vlm_review_mock`)/`prompt_versions`/`policy_version`/`durations_ms` است؛ `total_duration_ms` جمع زمان لایه‌هاست. `GET /internal/v1/analyses/{id}/document` سند اصلی ذخیره‌شده (`document.jpg`/`document.png`) را با `Content-Disposition: inline` برمی‌گرداند. `POST /internal/v1/analyses/{id}/reviews` ورودی `ReviewInput` را اعتبارسنجی و `ReviewRecord` را در `data/reviews.json` اتمیک ذخیره و با ۲۰۱ برمی‌گرداند.
- **بازخورد تیم (`reviews.py`):** برچسب‌های مستقل `DocumentVerdict` (`AUTHENTIC/TAMPERED/INCONCLUSIVE`) و `FraudVerdict` (`FRAUD/NOT_FRAUD/UNKNOWN`)؛ هیچ پیش‌فرض «سالم» وجود ندارد و هر دو برچسب و `reviewer_id` اجباری‌اند؛ `UNKNOWN`/`INCONCLUSIVE` مجازند؛ `analysis_id`، `source_document_id` (SHA-256 سند برای جلوگیری از Data Leakage؛ fallback به `analysis_id`)، `review_id` و `reviewed_at` سرورساز هستند؛ `confirmed_evidence_ids`/`rejected_evidence_ids` باید در مجموعهٔ شاهدهای گزارش (`EvidenceItem.evidence_id` ∪ `AuditCheck.check_name`) باشند و هم‌پوشانی نداشته باشند؛ `corrected_fields` و `review_note` اختیاری‌اند. `ReviewStore` با قفل ماژول، `tempfile`+`fsync`+`os.replace` و ساختار `{"version": 1, "reviews": [...]}` می‌نویسد و فایل خراب/نسخهٔ نامعتبر `ReviewStoreError` می‌دهد. وضعیت بررسی‌نشده در پاسخ داخلی `reviewed=false` و `latest_review=null` است.
- **CORS و حریم خصوصی/نگهداری:** `FRAUDGUARD_CORS_ALLOWED_ORIGINS` فقط دامنه‌های صریح `http(s)://...` را می‌پذیرد (`*` رد می‌شود؛ پیش‌فرض خالی=بدون CORS). سند اصلی فقط برای بررسی داخلی در `artifacts/<run_id>/document.{jpg|png}` ذخیره می‌شود (`store_source_document`؛ پیش‌فرض true؛ opt-out با env) و با `prune_old_artifacts` طبق `artifact_retention_days` پاک می‌شود؛ گزارش ذخیره‌شده همچنان با `privacy.sanitize_artifact_payload` ماسک می‌شود و `vlm_raw.json` پیش‌فرض نوشته نمی‌شود. `data/reviews.json` خارج از artifacts و برای آموزش آینده نگه داشته می‌شود؛ یادداشت/اصلاحات ممکن است PII داشته باشند و سیاست نگهداری آن‌ها باید پیش از استقرار واقعی تعیین شود. `app.py` Streamlit فقط ابزار تست باقی مانده است.

## ۷.۶ افزونهٔ اختیاری DocTamper/DTD (ADR-077)

- **وضعیت:** پیاده‌سازی و تست شده اما **پیش‌فرض خاموش** (`FRAUDGUARD_DOCTAMPER_ENABLED=false`)؛ روی ۸ نمونهٔ دمو + عکس واقعی تست شد و نتیجه ضعیف/منفی بود (Domain Shift، مثبت کاذب روی متن، Miss روی پچ سفید، زمان CPU بالا)؛ طبق تصمیم کاربر کد اختیاری نگه داشته شد تا بعداً با مدل/داده بهتر ارزیابی شود. تحلیل اصلی هیچ وابستگی به torch/مدل ندارد (تست `test_config.py` نبود torch در وابستگی اصلی را قفل می‌کند).
- **Detector:** `pixel/doctamper_detector.py` → `DocTamperDetector` (`name="doctamper"`, `auxiliary=True`, `score=0.0`, heatmap صفر). قرارداد `raw_metrics`: `mask_path`، `integrity_score = 1 - tampered_area_ratio`، `largest_component_bbox`، `tampered_area_ratio`، `component_count` (مؤلفه‌های ۸-همسایگی با مساحت ≥ `doctamper_min_component_area`)، `applicable`، `limitations`، `focus_overlap` (هم‌پوشانی با نواحی کانونی اختیاری `focus_regions` مثل مبالغ/تاریخ)، `worker_error`، `domain_shift_risk`، `duration_ms`، `worker_duration_ms`، `mean_tampered_probability`، `dct_source`، `qt_quality`، `device`، `patch_count`. فقط ورودی JPEG با بایت اصلی (`source_bytes`) قابل اجراست؛ هر خطا/عدم‌پیکربندی/timeout/JSON یا ماسک نامعتبر → `applicable=False` با دلیل فارسی و بدون exception؛ `layer2_pixel.analyze(..., source_bytes, focus_regions)` فقط وقتی `settings.doctamper_enabled` روشن باشد detector هشتم را اضافه می‌کند. EvidenceItem کمکی با `source="pixel_doctamper"`، `code="L2_DETECTOR_DOCTAMPER"`، در صورت مؤلفه `status=FOUND`/`severity=MEDIUM` + `bbox=largest_component_bbox` + `image_artifact_path=mask_path` و متن «کمکی و نه احتمال تقلب/آستانهٔ قطعی جعل»، در نبود مؤلفه `PASSED/INFO`، در عدم اجرا `NOT_APPLICABLE/INFO`. خروجی در fusion/سیاست/امتیاز اثر ندارد.
- **Worker ایزوله (`scripts/doctamper_worker.py`):** فراخوانی subprocess با `FRAUDGUARD_DOCTAMPER_WORKER_PYTHON` جدا و `FRAUDGUARD_DOCTAMPER_MODEL_DIR` شامل `models/{dtd.py,fph.py,swins.py,fix_imports.py,...}` و `checkpoints/{dtd_doctamper.pth,swin_imagenet.pt,vph_imagenet.pt,qt_table.pk}`. worker کلاس‌های pickled را در `__main__` قرار می‌دهد و در صورت نبود بسته‌های آموزشی، shimهای سبک (timm/smp/albumentations/torchvision/lmdb/six/tqdm) نصب می‌کند؛ DCT واقعی JPEG را از `jpeglib` (پیشنهادشده) و در صورت خطا DCT کمّی‌شدهٔ cv2 با جدول کمّی‌سازی JPEG می‌گیرد؛ جدول استاندارد نزدیک از `qt_table.pk` و پچ‌های ۵۱۲×۵۱۲ هم‌پوشان با نرمال‌سازی ImageNet و softmax کلاس tampered را اجرا می‌کند؛ خروجی `mask.png` (0/255 هم‌ابعاد ورودی) و `result.json`. در تست محلی: torch 2.0.1+cpu، numpy 1.26.4، Pillow 10.0.0، opencv-headless 4.8.1، jpeglib 1.0.2، efficientnet-pytorch 0.7.1 (۴۷۰MB وزن در مسیر موقت).
- **VLM-B و ارزیابی:** `prepare_vlm_review_input(..., mask_file=...)` پنل `DOCTAMPER_MASK (red=candidate)` را با برچسب `doctamper_mask` در صورت وجود ماسک اضافه می‌کند؛ `pipeline` مسیر `artifacts/<run_id>/doctamper_mask.png` را می‌دهد. `scripts/evaluate_doctamper.py` خروجی JSON تشخیصی (applicable/دلیل/مؤلفه/bbox/زمان/خطا) می‌سازد. نتیجهٔ ارزیابی واقعی: نمونهٔ ۰۳ پچ سفید واقعی را نگرفت (۰ پیکسل روی پچ، ۱۱ مؤلفهٔ متنی ~۰٫۷۹٪)، نمونهٔ ۰۷ (تمیز) روی «Invoice» مثبت کاذب داد، ۰۲/۰۵/۰۶ مؤلفه‌های کوچک ۰٫۰۲–۰٫۱۳٪، ۰۱/۰۴/۰۸ صفر، عکس واقعی ۲۴۸۰×۳۵۰۹ در ~۱۲۶ ثانیه (۳۵ پچ) فقط ۲۱×۳۰ پیکسل (۰٫۰۰۵۶٪) روی یک «۰» جدول؛ جدول کامل در `PROGRESS.md`/ADR-077. محدودیت‌ها: Domain Shift فارسی/بیمه، زمان CPU بالا، مجوز غیرتجاری دیتاست DocTamper (بررسی حقوقی لازم)، نبود Bounding Box فیلدهای VLM-A برای تطبیق مستقیم (فقط قلاب `focus_regions`).

## ۸. رابط کاربری

داشبورد Streamlit (`app.py`) فقط **ابزار تست/نمایش محلی** است (ADR-076/078) و منطق محصول در API/پایپ‌لاین است؛ سه تب اصلی با طراحی تیرهٔ آرام، RTL کامل و فونت Vazirmatn/Tahoma (CDN با fallback) دارد:

- **هدر و CSS:** `render_header()` فقط برچسب «ابزار کمک‌تصمیم»، عنوان و یک جملهٔ کوتاه دارد؛ CSS بازنویسی‌شده (`_CSS_BODY`) متغیرهای `--fg-*`، تب‌های خط‌دار با حالت فعال، کارت‌ها/جدول‌ها/ورودی‌ها/expanderهای یکدست و breakpoint تک‌ستونی برای عرض کم را تعریف می‌کند. نوار حالت `render_mode_notice_html(settings)` حالت شبیه‌سازی/واقعی/ناقص بودن `.env` را بدون افشای کلید نشان می‌دهد.
- **تب ۱ — «ثبت و پیگیری سند» (`render_customer_tab`):** شبیه صفحهٔ مشتری: کارت «اطلاعات سند» با `source_mode` (بارگذاری فایل/انتخاب نمونه)، `invoice_upload`، `sample_choice`، expander اختیاری «اطلاعات ادعای بیمه‌گذار (اختیاری)» (`claim_total_input`/`claim_date_input`) و دکمهٔ «بررسی فاکتور» (`analyze_button`) که همان `pipeline.run_analysis` را صدا می‌زند. قبل از تحلیل سه مرحلهٔ ساده نمایش داده می‌شود؛ بعد از تحلیل فقط خروجی عمومی مشتری (`render_public_result_card_html`: برچسب وضعیت، `PublicResult.message_fa`، کد پیگیری و اقدام بعدی، بدون آستانه/شواهد/حکم داخلی)، پیش‌نمایش سند ذخیره‌شده و اشاره به تب‌های دیگر. خطاها با `st.error` («تحلیل انجام نشد: ...») و مسیر لاگ نمایش داده می‌شوند.
- **تب ۲ — «بررسی کارشناس» (`render_review_tab`):** نمای داخلی: کارت تصمیم/امتیاز (`render_decision_card_html`)، نوار نتیجهٔ داخلی (`render_internal_result_strip_html`: حکم/اولویت/وضعیت تحلیل/پوشش شواهد و چیپ‌های تضاد/بازبینی)، چیپ‌های VLM-B (`render_vlm_review_badges_html`)، خلاصهٔ تحلیل (خلاصهٔ `vlm_review.summary_fa` در صورت وجود وگرنه `plain_report_fa`) در `.fg-report`، تضادها/شواهد ناقص (`render_vlm_concerns_html`)، اطلاعات کلیدی سند (`render_document_facts_html`) و کارت‌های همهٔ یافته‌ها (`render_finding_card_html` با شدت/لایه/محل تقریبی)، overlay نواحی مشکوک (`resolve_overlay_path`) و expander شواهد تایپوگرافی (`resolve_typography_artifact_paths`).
- **تب ۳ — «جزئیات فنی و لاگ‌ها» (`render_technical_tab`):** نوار نتیجه (`render_result_bar_html`)، جدول خط لوله/زمان لایه‌ها (`render_layers_table_html`)، امتیاز تحلیل‌گرهای پیکسلی (`render_detector_scores_html` با برچسب فارسی و نشان «کمکی»؛ امتیاز کمکی‌ها «—»)، وزن‌ها (`render_weights_html`)، hotspotها (`render_hotspots_table_html`) و heatmap، expander «فهرست شواهد تحلیل‌گرها» (`render_evidence_summary_html` + `render_evidence_table_html`)، expander «جزئیات استخراج و ممیزی» (`render_items_table_html` + `render_audit_checks_table_html`)، متادیتا/ناهنجاری زمانی/EXIF/XMP، سوابق تکراری و آرشیو pHash، expander ماسک `doctamper_mask.png` در صورت وجود، expander «JSON خام گزارش» و «لاگ سیستم» (`read_log_tail`). در نبود گزارش، empty state و لاگ نمایش داده می‌شود.
- **دسترس‌پذیری/محدودیت:** Streamlit همهٔ تب‌ها را در DOM رندر می‌کند؛ جداسازی تب‌ها بصری است و داشبورد نباید برای دادهٔ واقعی مشتری به‌جای API استفاده شود. helperهای HTML موجود برای تست‌های واحد حفظ شده‌اند؛ تست‌های AppTest ساختار سه‌تبی، جریان آپلود/نمونه، خطاها، آرشیو خراب و رندر اطلاعات غنی (خروجی عمومی/داخلی، VLM-B، شواهد، امتیازها، اقلام/ممیزی) را پوشش می‌دهند (ADR-078).

## ۹. استراتژی تست

- `pytest` با تصاویر ساختگی تولیدشده در کد (PIL/numpy) یا `tmp_path`؛ ریپو باینری سنگین ندارد. عکس‌های واقعی `tdata/` gitignored و خصوصی‌اند و تست رگرسیون ADR-028 با fixture مصنوعی/scripted انجام می‌شود.
- هر لایه تست واحد دارد + تست قرارداد Pydantic + تست End-to-End روی هشت نمونه دمو (`tests/test_demo_samples.py` با `MockVLMClient(sidecar_dir=samples/)` و `today=2026-12-17`) + تست بازتولیدپذیری بایت‌به‌بایت `scripts/make_demo_samples.py`.
- **Golden Set و ارزیاب (ADR-044/045/046):** `scripts/evaluate_golden_set.py` هشت نمونه دمو را اجرا می‌کند؛ `mode="mock"` (پیش‌فرض/CI، بدون شبکه) با `MockVLMClient(sidecar_dir=samples/)` و آرتیفکت موقت؛ `mode="real"` (`--real`) با `Settings()` واقعی، `client=None` (کلاینت OpenAI-compatible در pipeline ساخته می‌شود)، `artifacts_dir` ماندگار زیر `<output dir>/golden_set_artifacts/<case_id>/golden-<case_id>/` (`report.json`/`vlm_raw.json`) و `archive_path` ایزوله. هر مورد انتظار تصمیم، نوع سند، یافته‌های الزامی/ممنوع را می‌سنجد و خلاصه JSON با `mode`، `model`، `pass_rate`، `flagged_precision`/`flagged_recall` (کل و به‌ازای نوع سند)، `artifacts_dir` هر مورد و `cases` می‌سازد. خطای runner در حالت real با `redact_secrets` به‌صورت `runner_error: ...` ثبت می‌شود و کلید هرگز در خروجی نمی‌آید. CLI: `--samples/--output/--today` و در حالت real `--model/--artifacts`؛ خروجی پیش‌فرض mock `artifacts/golden_set_results.json` و خروجی خط پایه واقعی `artifacts/golden_set_real_results.json` (هر دو gitignored)؛ کد خروج ۰ فقط وقتی `passed == total`. برای مواردی که یافته تزریقی mock در تصویر واقعی وجود ندارد، هر case می‌تواند `real_required_findings`/`real_forbidden_findings` داشته باشد که فقط در `mode="real"` جای `required_findings`/`forbidden_findings` را می‌گیرد (ADR-048؛ نمونه `whatsapp_pharmacy_digit_tamper` در real فقط L1+L4 را طلب می‌کند). **سنجش پایداری چنداجرایی (ADR-049):** پارامتر `repeats` و CLI `--repeat N` هر case را N بار با آرشیو/run_id ایزوله (`<case_id>-r<i>.json` و `golden-<case_id>-r<i>`) اجرا می‌کند؛ `_aggregate_case` برای هر case تصمیم/یافته‌های یکتا یا `mixed`، `passed` فقط با پاس‌شدن همه اجراها، `runs_passed`/`runs`/`pass_rate`، `decision_stable`/`findings_stable`، `decision_counts`، `finding_frequency` (شمارش هر کد)، `found_findings` اجتماع، `common_findings` اشتراک، `risk_score_mean` و `run_records` کامل را می‌سازد؛ خلاصه `repeats`، `runs_total`، `runs_passed`، `run_pass_rate`، `decision_stability`، `findings_stability` و `flagged_precision`/`flagged_recall` run-level را اضافه می‌کند (`by_document_type` بر اساس نوع سند مورد انتظار). حالت mock و `repeats=1` سازگار با قبل‌اند. خط پایه واقعی `gemini-3.1-flash-lite`: تک‌اجرا **۸/۸ با precision=recall=1.0**؛ `--real --repeat 2`: ۷/۸ case (۱۴/۱۶ اجرا)، `decision_stability=1.0`، `findings_stability=0.875`، `flagged_precision=flagged_recall=1.0` (تنها case گواهی به‌خاطر ۴۲۹ سرویس در هر دو اجرا ناقص شد؛ جزئیات در ADR-046..049 و PROGRESS). تست‌های آن در `tests/test_golden_set.py` بدون شبکه اجرا می‌شوند (حالت real با runner جعلی تست می‌شود).
- رابط کاربری با `streamlit.testing.v1.AppTest` در `tests/test_app.py`/`test_smoke.py` تست می‌شود (chdir به `tmp_path` و حذف موقت `FRAUDGUARD_*` تا `.env`/`data/`/`artifacts/`/`logs/` پروژه دست نخورند) و هیچ درخواست شبکه‌ای ندارد؛ سناریوهای J3-fix شامل تصویر با EXIF ویرایش + کلاینت VLM اسکریپت‌شده واقعی (ناسازگاری جمع)، آپلود تکراری و تشخیص آرشیو، `.env` واقعی/ناقص، و بررسی عدم درز کلید در HTML/JSON/لاگ است.
- لاگ‌گیری در `tests/test_logs.py` تست می‌شود: idempotence، ماسک‌شدن سکرت ثبت‌شده و الگوها در پیام و traceback، خواندن tail، و ثبت traceback خطای لایه در pipeline.
- هیچ تستی شبکه نمی‌زند: VLM همیشه mock؛ تست اختیاری provider واقعی با marker `integration` و `skipif` بدون کلید.
- **تست ترتیب اجرا (ADR-066):** `tests/test_pipeline_order.py` با wrap کردن توابع لایه‌ها/`scoring.score`/`prepare_vlm_review_input`/`review_evidence`/`validate_vlm_review`/`evaluate_policy` ترتیب دقیق `classic:quality → classic:metadata → classic:pixel → vlm_a → audit → scoring → review_input → vlm_b → policy:validate → policy` را قفل می‌کند؛ کامل‌بودن بستهٔ ارسالی به VLM-B (audit_checks/classical_evidence با limitations/panels/validator)، جدا بودن تصویر اصلی VLM-A (JPEG) از برگهٔ VLM-B (PNG)، اجرای Fallback پس از نقض سیاستی VLM-B یا `VLMError` با حفظ شواهد/حکم مشکوک، و انتقال خطای لایهٔ ۲ در `missing_checks` را بررسی می‌کند.
- **افزونهٔ DocTamper/DTD (ADR-077):** `tests/test_doctamper.py` با worker جعلی (بدون torch/شبکه) حالت‌های موفق/خطا/timeout/ماسک نامعتبر، عدم تغییر fusion با فعال‌بودن detector، پنل ماسک در VLM-B، عبور `source_bytes` در pipeline و توابع کمکی worker را تست می‌کند؛ اجرای واقعی مدل فقط دستی/با env جدا انجام شد و در تست‌های CI آفلاین نیست.
- فاصله همینگ pHash و آستانه‌ها با tolerance تست می‌شوند، نه با عدد ثابت شکننده.
- پوشش هدف: ≥ ۸۰٪ برای `layers/`, `scoring.py`, `pipeline.py`.

## ۱۰. خارج از محدوده MVP

- PDF و فایل چندصفحه‌ای (فقط JPEG/PNG).
- OCR با Tesseract؛ استخراج متن به VLM سپرده شده است.
- آموزش یا fine-tune مدل CNN.
- احراز هویت، دیتابیس، صف پردازش، استقرار چندکاربره.
- تشخیص جعل در سطح «مهر واقعی/جعلی» به‌صورت قطعی.
- مقایسه thumbnail داخلی EXIF با تصویر اصلی (ایده نسخه بعد).

## ۱۱. محیط و وابستگی‌ها

- Python `>= 3.11`، ساختار `src layout`، پکیج `fraudguard`.
- نصب‌شده تا J1 قدم ۵: `opencv-python-headless 5.1.0.95`, `numpy 2.4.6`, `Pillow 13.0.0`, `pydantic 2.14.4`, `pydantic-settings 2.16.4`, `openai 3.72.0`, `jdatetime 6.1.1`, `streamlit 1.68.0` + ابزار توسعه `pytest`, `pytest-cov`, `ruff`. + ADR-076: `fastapi 0.168.3`, `uvicorn`, `python-multipart`, `httpx 0.29.0` (تست/کلاینت API؛ نصب با timeout بلندتر روی pypi ناپایدار). افزونهٔ اختیاری DTD (خارج از env اصلی): `torch 2.0.1+cpu`, `numpy 1.26.4`, `Pillow 10.0.0`, `opencv-python-headless 4.8.1`, `jpeglib 1.0.2`, `efficientnet-pytorch 0.7.1` در env جدا (ADR-077).
- شبکه pypi روی این سیستم ناپایدار است؛ دستور نصب کارساز در `HANDOFF.md` §۳ ثبت شده است.
