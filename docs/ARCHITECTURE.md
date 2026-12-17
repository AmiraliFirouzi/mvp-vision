# معماری سامانه هیبریدی تشخیص جعل و ممیزی فاکتور بیمه

| | |
|---|---|
| نسخه سند | `0.5` — همگام با پایان قدم ۴ |
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت پیاده‌سازی | [`PROGRESS.md`](./PROGRESS.md) |
| تصمیم‌های معماری | [`DECISIONS.md`](./DECISIONS.md) |
| سند تحویل سشن | [`HANDOFF.md`](./HANDOFF.md) |

> این سند **نقشه** است، نه گزارش پیشرفت. اگر این سند با `PROGRESS.md` تناقض داشت، `PROGRESS.md` وضعیت واقعی را نشان می‌دهد و این سند باید اصلاح شود.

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
├── app.py                          # ✅ J1/J2/J3: داشبورد دوتبه (کارشناس: آپلود/نمونه، کارت تصمیم، خلاصه، ۳ یافته، overlay؛ آزمایشگاه: JSON/EXIF/heatmap/hotspot/وزن‌ها/آرشیو) + سایدبار session-only + CSS بازطراحی‌شده
├── pyproject.toml                  # ✅ متادیتا، وابستگی‌ها، تنظیمات pytest/ruff
├── requirements.txt                # ✅ وابستگی‌های اجرا (منبع deploy)
├── README.md                       # [قدم ۵] راهنمای اجرا + اسکرین‌شات
├── .gitignore                      # ✅
├── .env.example                    # ✅ نمونه متغیرهای VLM (پیش‌فرض mock؛ نمونه Gemini/Groq)
├── .streamlit/config.toml          # ✅ J1: تم تیره + غیرفعال‌کردن gatherUsageStats
├── docs/                           # ✅ ARCHITECTURE, PROGRESS, DECISIONS, HANDOFF
├── data/archive.json               # ✅ آرشیو pHash (runtime، gitignore)
├── artifacts/                      # ✅ خروجی runtime لایه ۲: {run_id}/heatmap.png و overlay.png (gitignore)
├── samples/                        # [قدم ۵] ۳ نمونه دمو تولیدشده با اسکریپت
├── src/fraudguard/
│   ├── __init__.py                 # ✅
│   ├── config.py                   # ✅ تنظیمات و آستانه‌ها (Pydantic Settings)
│   ├── schemas.py                  # ✅ لایه‌های ۰ تا ۴ + AnalysisReport (Pydantic v2)
│   ├── imaging.py                  # ✅ بارگذاری امن، pHash، همینگ
│   ├── archive.py                  # ✅ آرشیو JSON با نوشتن اتمیک
│   ├── persian.py                  # ✅ نرمال‌سازی ارقام/حروف، پارس مبلغ بین‌المللی و تاریخ شمسی/میلادی
│   ├── scoring.py                  # ✅ I4: score() وزن تطبیقی + پنالتی + سطح ریسک/تصمیم
│   ├── report.py                   # ✅ I5: ReportComposer گزارش فارسی قطعی بدون محاسبه
│   ├── pipeline.py                 # ✅ I6: run_analysis() اجرای لایه‌های ۰ تا ۴، خطای نرم، آرشیو، AnalysisReport
│   ├── layers/
│   │   ├── __init__.py             # ✅
│   │   ├── layer0_quality.py       # ✅
│   │   ├── layer1_metadata.py      # ✅
│   │   ├── layer2_pixel.py         # ✅ analyze(): ELA+SRM+fusion، آرتیفکت‌ها، یافته L2_SUSPICIOUS_REGION
│   │   ├── layer3_vlm.py           # ✅ analyze(): prompt فارسی، حذف code fence، ترمیم یک‌باره JSON، شکست نرم
│   │   └── layer4_audit.py         # ✅ I3: audit() ممیزی Decimal + تاریخ شمسی، یافته‌های L4_*
│   ├── pixel/
│   │   ├── __init__.py             # ✅
│   │   ├── base.py                 # ✅ ABC + helperهای مشترک (validate_rgb, block_mean, tail_score)
│   │   ├── ela.py                  # ✅ ELADetector (کیفیت ۹۰، تقویت ۲۰×، بلوک ۱۶×۱۶)
│   │   ├── srm.py                  # ✅ SRMDetector (کرنل‌های بالاگذر ۳×۳/۵×۵، نرمال‌سازی صدک ۹۹)
│   │   └── fusion.py               # ✅ fuse(): ادغام ۰٫۶/۰٫۴، آستانه p97/0.25، NMS با IoU 0.3، حداکثر ۵ hotspot
│   └── vlm/
│       ├── __init__.py             # ✅
│       ├── base.py                 # ✅ VLMClient (ABC) + VLMError
│       ├── openai_compatible.py    # ✅ OpenAICompatibleVLMClient (SDK openai، JSON mode، دما صفر)
│       └── mock.py                 # ✅ MockVLMClient قطعی (sidecar یا seed هش)
├── scripts/
│   └── make_demo_samples.py        # [قدم ۵] تولید ۳ نمونه دمو
└── tests/
    ├── test_smoke.py               # ✅ J1: نسخه + رندر app.py با AppTest (RTL/هدر/فونت) بدون شبکه
    ├── test_config.py              # ✅ J1: + تم TOML و وابستگی streamlit
    ├── test_app.py                 # ✅ J2/J3: helperهای خالص (settings session، provider، کارت/جدول‌ها، آرشیو) + ۹ سناریوی AppTest (کارشناس، آزمایشگاه، سایدبار، خطاها)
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
    └── test_pipeline_e2e.py        # ✅ I6: E2E با mock/scripted، خطای نرم هر لایه، آرشیو/آرتیفکت، دوباره‌کاری، وزن‌ها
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
- **جست‌وجوی تکراری:** `archive.find_similar` **قبل از** ثبت رکورد جدید صدا زده می‌شود تا سند هرگز با خودش تطبیق پیدا نکند. برای هر کاندید یک یافته `L0_DUPLICATE_CANDIDATE` (شدت `HIGH`، evidence شامل `doc_id`، `filename`، `hamming_distance`).
- **آرشیو:** `data/archive.json` با ساختار `{"version": 1, "entries": [...]}`. نوشتن اتمیک (فایل موقت + `os.replace` + `fsync`) و قفل در سطح ماژول (درون‌فرآیندی). رکورد جدید: `ArchiveEntry(doc_id, phash_hex, filename, created_at=UTC now, source)`. برای MVP فرض تک‌نویسنده است (ADR-008).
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

1. **EXIF/XMP:** با Pillow (`Image.getexif()` و IFD0 + Exif IFD `0x8769`). تگ‌های استخراج‌شده: `ImageDescription`, `Make`, `Model`, `Software`, `DateTime`, `Artist`, `HostComputer`, `DateTimeOriginal`, `DateTimeDigitized`. XMP از `img.info["xmp"]` یا `img.text` (PNG) خوانده و با `xml.etree.ElementTree` پارس می‌شود؛ نگاشت namespace به prefix: `xmp`, `xmpMM`, `stEvt`, `photoshop`, `crs` (هم attribute و هم متن عنصر). وجود GPS و مقایسه thumbnail داخلی فعلاً پیاده نشده است.
2. **اسکن باینری امضاها (case-insensitive روی بایت خام):** نشانه‌های ویرایش: `Adobe Photoshop`, `Photoshop 3.0`, `8BIM`, `Adobe_CM`, `GIMP`, `Canva`, `Photopea`, `Pixlr`, `Snapseed`, `PicsArt`, `Lightroom`, `Windows Photo`. نشانه‌های پیام‌رسان: بایت `WhatsApp`، الگوی نام فایل `IMG-*-WA\d*` (واتساپ) و `photo_YYYY-MM-DD*` (تلگرام).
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

- **ELA:** ✅ ذخیره مجدد JPEG با کیفیت ۹۰ در حافظه، اختلاف مطلق میانگین کانال‌ها ×۲۰ (clip به ۲۵۵ و ÷۲۵۵)، میانگین بلوک‌های ۱۶×۱۶ (padding edge) و `cv2.resize` به ابعاد ورودی. امتیاز: `tail_score` = `100 × clip((p99.5 − p50) / 0.5, 0, 1)` روی نقشه بلوکی.
- **SRM:** ✅ پنج کرنل بالاگذر ۳×۳ و ۵×۵ مرتبه اول (لاپلاسین، SRM 3×3، جهت‌دار افقی/عمودی، ۵×۵) با `cv2.filter2D` روی خاکستری float32، میانگین قدرمطلق پاسخ‌ها → نقشه باقی‌مانده، نرمال‌سازی با صدک ۹۹ به `[0,1]`، امتیاز با همان `tail_score` روی بلوک‌های ۱۶×۱۶.
- **ادغام:** ✅ `fuse(ela, srm)` — `heat = clip(0.6·ELA + 0.4·SRM, 0, 1)`؛ ماسک `heat >= max(p97, 0.25)`؛ `cv2.connectedComponentsWithStats`؛ حذف مؤلفه‌های کوچک‌تر از `max(64, 0.0005·H·W)`؛ هر hotspot: `bbox=(x,y,w,h)`، `score = 100·min(1, mean(heat[bbox]))`، `method` = `"fusion"` اگر میانگین ELA و SRM در bbox هر دو ≥ ۰٫۵ وگرنه بیشترین (`"ela"`/`"srm"`)؛ NMS با `IoU > 0.3` و حداکثر ۵ hotspot؛ `pixel_risk = 100·clip(0.5·(top score/100) + 0.5·mean(heat), 0, 1)` یا ۰ بدون hotspot.
- **آرتیفکت‌ها:** ✅ `artifacts_dir/{run_id}/heatmap.png` (رنگ JET) و `overlay.png` (کادر قرمز + برچسب امتیاز). گزارش فقط مسیر نسبی POSIX را نگه می‌دارد (`artifacts/{run_id}/...`؛ اگر `artifacts_dir` مطلق باشد زیر نام همان پوشه) تا JSON سبک بماند.
- **یافته‌ها:** ✅ هر hotspot یک `L2_SUSPICIOUS_REGION` با `severity=HIGH` اگر `score >= 60` وگرنه `MEDIUM`، `layer=2`، `evidence={"bbox": list(bbox), "score": score, "method": method}`؛ `status=WARNING` در صورت وجود یافته وگرنه `OK`.
- **تعویض با CNN:** کلاس آینده `CNNBackedDetector` همان `analyze` و همان `PixelForensicsResult` را برمی‌گرداند؛ انتخاب با `PIXEL_DETECTOR` در `config.py`.

### لایه ۳ — بازرس چندوجهی (VLM)

| | |
|---|---|
| فایل | `layers/layer3_vlm.py` + `vlm/` |
| ورودی | `image_bytes: bytes`، `client: VLMClient`، `context: str \| None` (خلاصه شواهد لایه‌های ۰ و ۲)، `mime_type: str = "image/jpeg"` |
| امضا | `layer3_vlm.analyze(image_bytes, *, client, context=None, mime_type="image/jpeg")` |
| خروجی | `Layer3Report` (`extraction=None` و `narrative_fa=None` در `status=ERROR`) |

- **کلاینت:** قرارداد `VLMClient(ABC)` با `complete()` و `VLMError` ✅؛ `OpenAICompatibleVLMClient` ✅ با `base_url`, `api_key`, `model`, `timeout`, `max_retries` (SDK `openai`، `response_format={"type":"json_object"}`، `temperature=0`) برای OpenAI، Groq (`https://api.groq.com/openai/v1`، مدل بینایی رایگان `qwen/qwen3.8-27b`)، Gemini (endpoint سازگار OpenAI: `https://generativelanguage.googleapis.com/v1beta/openai/`)، OpenRouter و vLLM/Ollama محلی؛ خطای SDK/محتوای خالی → `VLMError`. حالت پیش‌فرض `vlm_mock_mode=True` (کلیدهای `FRAUDGUARD_VLM_*` در `config.py` یا فایل محلی `.env` که gitignore است). پیکربندی محلی فعلی Gemini با مدل `gemini-4-hydrogen` است و تست واقعی لایه ۳ با آن موفق شد؛ Groq به‌عنوان جایگزین سازگار پشتیبانی می‌شود. نمونه متغیرها در `.env.example` است.
- **خروجی ساختاریافته:** ✅ درخواست با `response_format={"type": "json_object"}` و طرح JSON در prompt؛ حذف code fence اختیاری، `json.loads` و اعتبارسنجی با مدل خصوصی `_VLMResponse(StrictModel)` (`extraction`, `narrative_fa`)؛ در صورت خرابی (`ValueError` شامل JSON/اعتبارسنجی) حداکثر یک تلاش ترمیم با prompt + خلاصه خطا + پاسخ قبلی؛ `VLMError` بدون ترمیم؛ در نهایت شکست نرم (`status=ERROR`، `extraction=None`، `narrative_fa=None`)؛ `latency_ms >= 0` با `time.monotonic()`.
- **قواعد prompt:** ✅ `SYSTEM_PROMPT` فارسی، VLM را صریحاً از جمع/ضرب/تفریق/تقسیم و هر محاسبه‌ای منع می‌کند و فقط `declared_total` چاپ‌شده روی سند را می‌خواند. هر عدد محاسبه‌شده در گزارش نهایی از لایه ۴ می‌آید. مدل مطلع می‌شود که تاریخ ممکن است شمسی یا میلادی و اعداد/زبان سند فارسی یا انگلیسی باشد؛ `issue_date_raw` عیناً ثبت می‌شود و فیلدهای عددی با ارقام انگلیسی نوشته می‌شوند.
- **روایت فارسی:** VLM فقط دربارهٔ مشاهدات بصری/سندی می‌نویسد (مهر نامرتب، بازنویسی تاریخ، تناقض نام فروشنده). گزارش عددی نهایی با قالب قطعی در `ReportComposer` ساخته می‌شود.
- **Mock:** ✅ `MockVLMClient` — اگر فایل `{sha256(image_bytes)}.mock.json` در `sidecar_dir` وجود داشته باشد متن همان را برمی‌گرداند (خطای خواندن → `VLMError`)، وگرنه JSON قطعی با seed از هش فایل (`extraction` با `Decimal` سازگار با لایه ۴ + `narrative_fa` فارسی بدون رقم) می‌سازد؛ همیشه `mock=True` در گزارش ثبت می‌شود. تست‌ها فقط از mock استفاده می‌کنند.

### لایه ۴ — ممیزی ریاضی قطعی و امتیازدهی تطبیقی

| | |
|---|---|
| فایل | `layers/layer4_audit.py` + `scoring.py` + `persian.py` |
| ورودی | `InvoiceExtraction`، ادعاهای بیمه‌شده، گزارش لایه ۱ |
| خروجی | `Layer4Report` |

- **پول:** ✅ همه محاسبات با `Decimal` (I3). جمع ردیف‌ها از `line_total` یا `quantity × unit_price`؛ مقایسه با `declared_total` (سند یا ادعا) با تلورانس `max(1 واحد پول, 0.5% × |مرجع|)`؛ اختلاف دقیق در `total_diff` و یافته ثبت می‌شود؛ مقادیر صفر/منفی یافته می‌سازند.
- **تاریخ:** ✅ شمسی یا میلادی (سال‌اول: `YYYY/MM/DD`، `YYYY-MM-DD`، `YYYY.MM.DD`؛ ارقام فارسی/عربی/لاتین)؛ تقویم از بازه سال تشخیص داده می‌شود (جلالی ۱۲۰۰–۱۶۹۹، میلادی ۱۷۰۰–۲۲۰۰، فرمت مبهم → نامعتبر)؛ اعتبارسنجی با `jdatetime`/`datetime` (روز معتبر، سال کبیسه)، مقایسه روی خط زمانی میلادی، رد تاریخ آینده و تاریخ قدیمی‌تر از `max_invoice_age_days` (پیش‌فرض ۷۳۰)؛ `1405/09/26` و `2026-12-17` معادل‌اند و تفاوت تاریخ سند و ادعا (پس تبدیل) یافته MEDIUM است (ADR-020).
- **ناسازگاری‌ها:** ✅ اقلام با تعداد/مبلغ صفر یا منفی، `line_total ≠ quantity × unit_price`، جمع ردیف‌ها ≠ جمع اظهارشده، ادعای بیمه ≠ جمع سند، تاریخ نامعتبر/آینده/قدیمی/ناهمخوان (`L4_*`، I3).
- **امتیاز تطبیقی:** جزئیات در بخش ۷.
- **قطعیت:** این لایه تابع خالص است (بدون I/O) و خروجی‌اش با ورودی یکسان همیشه یکی است.

### Orchestrator (`pipeline.py`)

`pipeline.py` تنها جایی است که لایه‌ها را می‌شناسد و ADR-023 را پیاده می‌کند:

- **امضا:** `run_analysis(request: AnalysisRequest, *, settings: Settings, archive: PhashArchive | None = None, client: VLMClient | None = None, run_id: str | None = None, today: date | None = None) -> AnalysisReport`.
- **اعتبارسنجی سخت ورودی (پیش از هر اثر جانبی):** فایل ناموجود، `run_id` نامعتبر (الگوی `^[A-Za-z0-9_-]+$`؛ پیش‌فرض `uuid4().hex`)، تصویر غیرقابل خواندن (`load_image` → `UnreadableImageError`) و پیکربندی ناقص VLM در حالت غیر mock (`ValueError`). `run_id` هم پوشه آرتیفکت لایه ۲ و هم `doc_id` آرشیو است؛ `filename` برای مسیر فایل نام فایل و برای بایت‌ها `"upload"`.
- **کلاینت VLM:** تزریقی در اولویت؛ در غیر این صورت `vlm_mock_mode=True` → `MockVLMClient()` (بدون شبکه) و `False` → `OpenAICompatibleVLMClient` با `vlm_*` تنظیمات. کلاینت قبل از اجرای لایه‌ها ساخته می‌شود.
- **اجرای ترتیبی با خطای نرم:** لایه‌های ۰ تا ۴ با `time.perf_counter()` زمان‌گیری می‌شوند (`durations_ms` با کلیدهای `layer0..layer4`، اعداد صحیح نامنفی). هر خطای غیرمنتظره یک گزارش جایگزین معتبر با `status=error` می‌سازد (L0: `blur_score=0`، `phash_hex="0"*16`، `is_blurry=False`؛ L1: `metadata_state=stripped_unknown`؛ L2: `pixel_risk=0`؛ L3: بدون extraction/narrative با `model`/`mock` کلاینت؛ L4: خالی) و بقیه لایه‌ها ادامه می‌دهند؛ امتیازدهی طبق ADR-021 وزن لایه خطادار را حذف می‌کند.
- **زمینه لایه ۳:** خلاصه کیفی لایه‌های ۰ و ۲ (تاری، سند مشابه، وجود ناحیه مشکوک یا خطای لایه) به `context` داده می‌شود.
- **آرشیو و آرتیفکت‌ها:** آرشیو فقط با `layer0_quality.analyze` (جست‌وجوی تکراری قبل از ثبت) به‌روزرسانی می‌شود؛ آرتیفکت‌ها فقط در `artifacts_dir / run_id /`. در خطای لایه ۰ آرشیو دست‌نخورده می‌ماند.
- **ترکیب خروجی:** `scoring.score` روی خروجی ممیزی L4 اجرا و گزارش امتیازدهی‌شده در `AnalysisReport.layer4` می‌نشیند؛ `AnalysisReport.findings` تجمیع یافته‌های پنج لایه با ترتیب شدت نزولی سپس لایه صعودی (پایدار) است؛ `plain_report_fa` از `ReportComposer` ساخته می‌شود؛ `risk_score`/`risk_level`/`decision` از L4 امتیازدهی‌شده کپی می‌شوند و `created_at` UTC است.

### گزارش فارسی (`report.py` — `ReportComposer`)

- **مرز محاسبه:** گزارش از خروجی آماده لایه‌ها و `Layer4Report` امتیازدهی‌شده ساخته می‌شود و هیچ محاسبه‌ای روی پول/تاریخ انجام نمی‌دهد؛ تنها قالب‌بندی اعداد با ارقام فارسی (`format_money_fa(..., unit="")`) است (ADR-022).
- **بخش‌ها:** عنوان و شناسه ادعا (اختیاری)؛ «نتیجه کلی» (تصمیم، سطح ریسک، امتیاز از ۱۰۰)؛ «ممیزی عددی و تاریخ» (وضعیت جمع، اختلاف جمع کل در صورت وجود، وضعیت تاریخ، وضعیت متادیتا)؛ «یافته‌ها» (همه یافته‌های لایه‌ها، مرتب بر اساس شدت نزولی و سپس شماره لایه صعودی با حفظ ترتیب ورودی)؛ «روایت مشاهدات سند (توصیفی)» فقط اگر `narrative_fa` غیرخالی باشد؛ یادداشت خطای لایه‌ها فقط برای `status=error`. اگر لایه ۱ `error` باشد، وضعیت متادیتا «نامشخص (خطا در بررسی متادیتا)» نمایش داده می‌شود (ADR-023).
- **قطعیت:** `ReportComposer().compose(*, layer0..layer4, claim_id=None) -> str` تابع خالص و قطعی است؛ ورودی را تغییر نمی‌دهد.

## ۶. مدل داده (`schemas.py` — لایه ۰ تا ۴ و گزارش نهایی پیاده شده)

| مدل | فیلدهای کلیدی | نکته |
|---|---|---|
| `AnalysisRequest` | `file_path` یا `file_bytes`, `declared_total`, `declared_date`, `claim_id` | دقیقاً یکی از دو مسیر/بایت |
| `LayerStatus` (enum) | `ok`, `warning`, `error`, `skipped` | برای شکست نرم |
| `Finding` | `code`, `severity`, `title_fa`, `detail_fa`, `evidence`, `layer` | واحد مشترک همه یافته‌ها |
| `Layer0Report` | `status`, `blur_score`, `is_blurry`, `phash_hex`, `duplicate_candidates`, `findings` | ✅ پیاده‌شده |
| `Layer1Report` | `status`, `metadata_state`, `exif`, `xmp`, `editor_markers`, `messenger_markers`, `timestamp_anomalies`, `findings` | ✅ پیاده‌شده؛ `exif` دیکشنری نام‌تگ→مقدار رشته‌ای |
| `Layer2Report` | `status`, `heatmap_path`, `overlay_path`, `hotspots`, `pixel_risk`, `findings` | ✅ G1؛ `hotspots: list[Hotspot]` با `bbox=(x,y,w,h)` |
| `PixelForensicsResult` | `method`, `score`, `heatmap` | ✅ G1؛ قرارداد خروجی detectorها؛ `heatmap` آرایه `float32` دوبعدی در `[0,1]` است و در JSON نمی‌آید (`exclude`) |
| `Layer3Report` | `status`, `extraction`, `narrative_fa`, `model`, `mock`, `latency_ms`, `findings` | ✅ H1؛ `latency_ms >= 0` |
| `InvoiceExtraction` | `vendor_name`, `invoice_number`, `issue_date_raw`, `items`, `declared_total`, `stamps`, `handwritten` | ✅ H1؛ ادعا، نه حقیقت |
| `InvoiceItem` | `description`, `quantity`, `unit_price`, `line_total` | ✅ H1؛ مقادیر عددی `Decimal \| None` |
| `Layer4Report` | `status`, `math_ok`, `total_diff`, `date_valid`, `weights_used`, `risk_score`, `risk_level`, `decision`, `findings` | ✅ I2؛ `RiskLevel` و `Decision` enum؛ `risk_score ∈ [0,100]` |
| `AnalysisReport` | `run_id`, `created_at`, `claim_id`, `layer0..layer4`, `findings`, `risk_score`, `risk_level`, `decision`, `plain_report_fa`, `durations_ms` | ✅ I2 + I6؛ `created_at` UTC-aware؛ `durations_ms` کلیدهای `layer0..layer4` نامنفی |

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

- وزن‌ها و آستانه‌ها در `config.py` متمرکزند؛ تست‌ها نرمال‌بودن وزن‌ها و یکنوایی آستانه‌ها را قفل می‌کنند.

## ۸. رابط کاربری

یک اپ Streamlit (`app.py`) با تم تیره، چیدمان راست‌به‌چپ و فونت وزیرمتن (ADR-024):

- **اسکلت (J1):** `.streamlit/config.toml` تم تیره (`base="dark"`، پس‌زمینه `#0f172a`، رنگ تأکید `#38bdf8`) و `gatherUsageStats=false`؛ `app.py` CSS سراسری RTL (`direction: rtl`، `text-align: right`)، فونت `"Vazirmatn", Tahoma, sans-serif` از CDN جی‌اس‌دلیور با fallback محلی (به‌جز آیکون‌های Material؛ `code/pre` مونواسپیس و LTR)، هدر HTML شامل برچسب «ابزار کمک‌تصمیم»، عنوان سامانه و یادآوری «خروجی فقط پیشنهاد است». سایدبار در سمت چپ بومی Streamlit می‌ماند و محتوایش RTL است.
- **تب کارشناس (J2/J3، ADR-025/026):** انتخاب منبع با `st.radio(key="source_mode")` («بارگذاری فایل» با `file_uploader(key="invoice_upload")` برای JPEG/PNG یا «انتخاب نمونه» با `selectbox(key="sample_choice")` از تصاویر پوشه `samples/`؛ نبود نمونه → `st.warning` و دکمه غیرفعال)؛ **هیچ ورودی اطلاعات ادعایی در UI نیست** (`AnalysisRequest.claim_id/declared_total/declared_date` در بک‌اند باقی می‌مانند). دکمه «تحلیل فاکتور» (`analyze_button`) تا انتخاب منبع غیرفعال. با کلیک، `build_request(*, uploaded_bytes=None, sample_path=None)` (دقیقاً یکی از `file_bytes`/`file_path`) و تنظیمات ساخته‌شده از سایدبار به `pipeline.run_analysis` داده می‌شود. نتیجه در `st.session_state["fg_report"]` (و مسیر آرتیفکت در `fg_artifacts_dir`) برای اشتراک دو تب نگه داشته می‌شود و با تغییر منبع/ورودی یا خطای تحلیل پاک می‌شود. نمایش: کارت تصمیم/امتیاز (`fg-decision-*` و نوار امتیاز `fg-score-*`) با یادآوری تصمیم انسانی، کارت‌های آماری، بلوک خلاصه فارسی (`plain_report_fa` escape شده در `.fg-report`)، حداکثر ۳ یافته اصلی از `report.findings` مرتب‌شده، و تصویر `overlay` از `artifacts_dir/run_id` (یا پیام نبود آن). خطاهای ورودی/تصویر/پیکربندی با `st.error` فارسی («تحلیل انجام نشد: ...») و بدون اثر جانبی نمایش داده می‌شوند؛ هیچ محاسبه عددی در UI انجام نمی‌شود.
- **تب آزمایشگاه (J3، ADR-026):** کارت خلاصه اجرا؛ جدول خط لوله با وضعیت/زمان هر لایه (`durations_ms`) و مدل/حالت/`latency_ms` لایه ۳؛ وزن‌های `layer4.weights_used`؛ جدول hotspotها (bbox/امتیاز/روش)؛ تصویر heatmap تلفیقی از `layer2.heatmap_path`؛ chipهای خلاصه متادیتا، ناهنجاری‌های زمانی و جدول‌های EXIF/XMP؛ جدول سوابق تکراری `layer0.duplicate_candidates`؛ جدول آرشیو pHash از `settings.archive_path` (خرابی آرشیو → `st.warning`)؛ و expander «JSON خام گزارش» با `report.model_dump_json(indent=2)` که هیچ کلید API در آن نیست.
- **سایدبار (J3، ADR-026):** فقط حافظه نشست (`st.session_state`) و روی پایه `Settings(_env_file=None)` (`.env` خوانده نمی‌شود): `toggle` حالت mock، `selectbox` ارائه‌دهنده (Gemini/Groq/سفارشی با `on_change` همگام‌ساز URL/مدل)، `text_input`های Base URL/نام مدل/کلید API (`type="password"`)، و expander آستانه‌ها (`blur_threshold`، `phash_duplicate_distance`، `risk_threshold_medium/high/critical`، `duplicate_penalty`، `max_invoice_age_days`). در حالت mock فیلدهای provider غیرفعال‌اند. `build_session_settings()` مقادیر session را روی پایه اعمال می‌کند (پیش‌تنظیم provider برای مقادیر خالی، fallback کلید به `base.vlm_api_key`). کلید API فقط در session می‌ماند و در HTML وضعیت/JSON/لاگ چاپ نمی‌شود؛ وضعیت سایدبار فقط فعال‌بودن mock/واقعی، مدل و ثبت‌شدن کلید را نشان می‌دهد. حالت واقعی با پیکربندی ناقص پیش از هر اثر جانبی خطای `ValueError` می‌دهد که در UI به `st.error` امن تبدیل می‌شود.
- **بازطراحی ظاهر (J3، ADR-026):** CSS سراسری با متغیرهای `--fg-*`، پس‌زمینه گرادیانی، هدر `fg-hero` با chipها، تب‌های capsule، کانتینرهای تیره با سایه، کارت تصمیم دوستونی با نوار امتیاز، کارت‌های آماری سه‌ستونی، کارت یافته با نوار شدت، جدول‌های `.fg-table`، chip/وضعیت‌ها و breakpoint تک‌ستونی زیر ۹۰۰px؛ تم تیره `.streamlit/config.toml`، RTL، فونت وزیرمتن/Tahoma و CDN طبق ADR-024 حفظ شده‌اند.

## ۹. استراتژی تست

- `pytest` با تصاویر ساختگی تولیدشده در کد (PIL/numpy) یا `tmp_path`؛ ریپو باینری سنگین ندارد.
- هر لایه تست واحد دارد + تست قرارداد Pydantic + یک تست End-to-End روی سه نمونه دمو.
- رابط کاربری با `streamlit.testing.v1.AppTest` در `tests/test_app.py`/`test_smoke.py` تست می‌شود (chdir به `tmp_path` تا `data/` و `artifacts/` پروژه دست نخورند) و هیچ درخواست شبکهای ندارد.
- هیچ تستی شبکه نمی‌زند: VLM همیشه mock؛ تست اختیاری provider واقعی با marker `integration` و `skipif` بدون کلید.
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
- نصب‌شده تا J1 قدم ۵: `opencv-python-headless 5.1.0.95`, `numpy 2.4.6`, `Pillow 13.0.0`, `pydantic 2.14.4`, `pydantic-settings 2.16.4`, `openai 3.72.0`, `jdatetime 6.1.1`, `streamlit 1.68.0` + ابزار توسعه `pytest`, `pytest-cov`, `ruff`.
- شبکه pypi روی این سیستم ناپایدار است؛ دستور نصب کارساز در `HANDOFF.md` §۳ ثبت شده است.
