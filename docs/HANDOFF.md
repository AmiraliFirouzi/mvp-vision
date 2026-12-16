# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۱ در جریان — ویژگی F5 کامل و تست‌ها سبز |
| قدم بعدی | ویژگی **F6**: `layers/layer1_metadata.py` (EXIF/XMP، امضای باینری، پیام‌رسان، زمان) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- ریپوی git در `insurance-fraud-mvp/` روی شاخه `main`. کامیت‌ها:
  1. `f69bae7` — `docs: bootstrap architecture and project docs`
  2. کامیت دوم — `feat: add installable skeleton and typed settings` (F1)
  3. کامیت سوم — `feat: add layer 0/1 data contracts` (F2)
  4. کامیت چهارم — `feat: add safe image loading and pHash` (F3)
  5. کامیت پنجم — `feat: add atomic JSON pHash archive` (F4)
  6. کامیت ششم — `feat: add layer 0 quality and duplicate checks` (F5)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۵۷ passed** (`test_smoke.py`, `test_config.py`, `test_schemas.py`, `test_imaging.py`, `test_archive.py`, `test_layer0_quality.py`). `ruff check .` پاک.
- قرارداد داده لایه ۰ و ۱ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`).
- `imaging.py` آماده است: `load_image(source, settings) -> tuple[ImageInfo, np.ndarray]` (فقط JPEG/PNG، سقف پیکسل، اعمال EXIF orientation، خطای `UnreadableImageError`)، `compute_phash(rgb) -> str` با `cv2.dct`، `validate_phash(phash_hex)`، `hamming_distance(a, b)`.
- `archive.py` آماده است: `PhashArchive(path)` با `entries()`، `append(entry)` (نوشتن اتمیک + قفل ماژول)، `find_similar(phash_hex, max_distance)`؛ خطای `ArchiveError` برای فایل خراب.
- در `.venv` نصب شد: `numpy 2.4.6`, `Pillow 13.0.0`, `opencv-python-headless 5.1.0.95`. `pyproject.toml` و `requirements.txt` به‌روزند.
- `layers/layer0_quality.py` آماده است: `analyze(rgb, archive, settings, *, doc_id, filename, source="ui") -> Layer0Report` — تاری با واریانس لاپلاسین، pHash، `find_similar` قبل از `append`، یافته‌های `L0_BLURRY` (MEDIUM) و `L0_DUPLICATE_CANDIDATE` (HIGH)، `status=WARNING` در صورت وجود یافته.
- هنوز هیچ کدی برای لایه ۱ وجود ندارد.

## ۲. فایل‌های ساخته‌شده

```
insurance-fraud-mvp/
├── .gitignore            # venv، کش‌ها، data/archive.json، artifacts/
├── pyproject.toml        # پکیج fraudguard، deps، pytest/ruff config
├── requirements.txt      # همگام با pyproject (فقط deploy)
├── docs/
│   ├── ARCHITECTURE.md
│   ├── PROGRESS.md
│   ├── DECISIONS.md      # ADR-001..016
│   └── HANDOFF.md
├── src/fraudguard/
│   ├── __init__.py       # __version__ = "0.1.0"
│   ├── config.py         # Settings (pydantic-settings)
│   ├── schemas.py        # قرارداد داده لایه ۰ و ۱ (Pydantic v2)
│   ├── imaging.py        # بارگذاری امن JPEG/PNG + pHash + فاصله همینگ
│   ├── archive.py        # آرشیو JSON اتمیک pHash (PhashArchive)
│   └── layers/
│       ├── __init__.py
│       └── layer0_quality.py   # تاری + pHash + تکراری
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    ├── test_config.py    # defaults / env override / مقدار نامعتبر
    ├── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
    ├── test_imaging.py   # بارگذاری، orientation، pHash، همینگ
    ├── test_archive.py   # آرشیو اتمیک، خرابی، هم‌زمانی
    └── test_layer0_quality.py  # تاری، تکراری، آستانه، ثبت در آرشیو
```

## ۳. اجرا و تست

```powershell
cd "D:\Road DataScience\insu fru\insurance-fraud-mvp"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

**نصب وابستگی‌ها روی این شبکه ناپایدار است.** دستور `pip install -e ".[dev]"` به‌خاطر timeout در build isolation شکست خورد. مسیر کارساز:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-cache-dir --timeout 60 --retries 5 wheel pydantic-settings pytest pytest-cov ruff
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

هنگام افزودن وابستگی جدید (مثلاً `opencv-python-headless` یا `Pillow` در قدم ۲)، آن را با همین الگو نصب و به `pyproject.toml` و `requirements.txt` اضافه کنید. `numpy` و `pillow` از قبل روی Python سیستم نصب‌اند اما در `.venv` نیستند.

## ۴. فرض‌ها (تأیید یا اصلاح شوند)

1. نام پکیج `fraudguard` و ساختار `src/` انتخاب شده است (ADR-012).
2. امتیاز ریسک ۰–۱۰۰ و **بالاتر = مشکوک‌تر** است (ADR-011).
3. وزن‌ها و آستانه‌های پیشنهادی در ARCHITECTURE §۷ سیاست اولیه‌اند، نه عدد نهایی کسب‌وکار.
4. ورودی MVP فقط JPEG/PNG است (ADR-014).
5. `mock_mode=True` پیش‌فرض است؛ بدون کلید API همه‌چیز کار می‌کند.
6. لایه‌ها ۰ تا ۴ نام‌گذاری می‌شوند (ADR-001).
7. WIP limit = 1: هر بار فقط یک ویژگی (ADR-016).

## ۵. پرسش‌های باز

| # | پرسش | پیشنهاد پیش‌فرض |
|---|---|---|
| 1 | provider/مدل VLM برای دموی واقعی؟ (Gemini / OpenRouter / local) | OpenRouter یا Gemini با endpoint سازگار OpenAI؛ mock برای تست |
| 2 | زبان فونت UI: وزیرمتن از CDN یا فایل محلی؟ | CDN با fallback به Tahoma |
| 3 | نمونه‌های دمو با تصاویر ساختگی PIL کافی است یا اسکن واقعی (بدون داده حساس)؟ | ساختگی در قدم ۵؛ امکان جایگزینی دستی |
| 4 | آستانه تاری ۱۰۰ و همینگ ۸ مناسب دامنه است؟ | مقادیر پیش‌فرض config؛ در قدم ۵ با نمونه‌ها کالیبره شود |

## ۶. نقشه ویژگی‌های قدم ۱ (وضعیت در `PROGRESS.md`)

| # | ویژگی | وضعیت |
|---|---|---|
| F1 | اسکلت قابل نصب + `config.py` | ✅ Done |
| F2 | `schemas.py` مدل‌های لایه ۰ و ۱ | ✅ Done |
| F3 | `imaging.py`: بارگذاری امن + pHash | ✅ Done |
| F4 | `archive.py`: آرشیو اتمیک + همینگ | ✅ Done |
| F5 | `layers/layer0_quality.py` | ✅ Done |
| F6 | `layers/layer1_metadata.py` | ⬜ **بعدی** |
| F7 | جمع‌بندی اسناد + بازبینی قدم ۱ | ⬜ |

### دستورالعمل دقیق F6 (شروع از اینجا)

**هدف:** فقط `src/fraudguard/layers/layer1_metadata.py` و `tests/test_layer1_metadata.py`. هیچ کد دیگری (pipeline، لایه ۲+) نوشته نشود. وابستگی جدید لازم نیست.

1. `layer1_metadata.py` — `analyze(raw: bytes, *, filename: str | None = None) -> Layer1Report`:
   - **EXIF:** `Image.open(io.BytesIO(raw))` → `exif = img.getexif()`؛ IFD0 و Exif IFD (`exif.get_ifd(0x8769)`) و وجود GPS (`exif.get_ifd(0x8825)`). تگ‌های رشته‌ای: `Make`(271), `Model`(272), `Software`(305), `DateTime`(306), `DateTimeOriginal`(36867), `DateTimeDigitized`(36868), `Artist`(315), `ImageDescription`(270), `HostComputer`(316). مقدارها به `str` تبدیل و در `Layer1Report.exif` با نام تگ ذخیره شوند. خطای باز کردن تصویر → `UnreadableImageError` (از `imaging`).
   - **XMP:** `img.info.get("xmp")` (بایت) و `img.text` برای PNG (کلیدهایی مثل `XML:com.adobe.xmp`)؛ پارس با `xml.etree.ElementTree` و استخراج صفت‌های `xmp:CreatorTool`, `stEvt:softwareAgent` و هر چیزی در فضاهای `photoshop:`/`crs:`/`xmpMM:` به‌صورت `dict[str, str]` (prefix:localname → مقدار).
   - **اسکن باینری:** جست‌وجوی ASCII (case-insensitive) روی `raw` برای نشانه‌های ویرایش: `Adobe Photoshop`, `Photoshop 3.0`, `8BIM`, `Adobe_CM`, `GIMP`, `Canva`, `Photopea`, `Pixlr`, `Snapseed`, `PicsArt`, `Lightroom`, `Windows Photo`؛ و نشانه‌های پیام‌رسان: `WhatsApp` در بایت‌ها، الگوی نام فایل `IMG-*-WA\d*` و `photo_*.jpg` (تلگرام). خروجی‌ها در `editor_markers` / `messenger_markers` (نام‌های یکتا، مرتب).
   - **وضعیت متادیتا (`MetadataState`):** نشانه ویرایش (باینری یا `Software`/`CreatorTool`) → `edited`؛ وگرنه اگر `Make` و `Model` هر دو غایب‌اند: نشانه پیام‌رسان → `stripped_messenger`، وگرنه `stripped_unknown`؛ در غیر این صورت `intact`.
   - **زمان:** پارس `%Y:%m:%d %H:%M:%S`. ثابت‌های ماژول: `MAX_TIMESTAMP_DELTA = timedelta(hours=24)`، `MIN_YEAR = 2000`. ناهنجاری‌ها در `timestamp_anomalies` (`TimestampAnomaly`): اختلاف `DateTime` با `DateTimeOriginal` بیش از ۲۴ ساعت، هر مقدار در آینده (نسبت به `datetime.now(UTC).replace(tzinfo=None)`)، هر مقدار با سال < ۲۰۰۰.
   - **یافته‌ها:** `L1_EDITOR_MARKERS` (`HIGH`) برای نشانه ویرایش، `L1_METADATA_STRIPPED_MESSENGER` (`LOW`) برای `stripped_messenger`، `L1_METADATA_MISSING` (`MEDIUM`) برای `stripped_unknown`، `L1_TIMESTAMP_ANOMALY` (`MEDIUM`) برای هر ناهنجاری زمانی. همه با `layer=1`. `status = WARNING` اگر یافته‌ای هست، وگرنه `OK`.
2. تست‌ها (`tests/test_layer1_metadata.py`، بدون شبکه، همه در `tmp_path`؛ تصاویر با Pillow ساخته شوند):
   - PNG بدون متادیتا → `stripped_unknown` + یافته `L1_METADATA_MISSING`
   - JPEG با EXIF دوربین (`Make`/`Model`) بدون نشانه ویرایش → `intact`، بدون یافته، `exif` شامل Make/Model
   - JPEG با `Software="Adobe Photoshop 25.0"` → `edited` + یافته `HIGH`
   - JPEG ساده + بایت‌های `b"Adobe Photoshop"` الحاق‌شده به انتهای فایل → `editor_markers` شامل `Adobe Photoshop` و `edited`
   - فایل بدون EXIF با نام `IMG-20250101-WA0001.jpg` (و/یا بایت `WhatsApp`) → `stripped_messenger` + یافته `LOW` + `messenger_markers` غیرخالی
   - XMP با `xmp:CreatorTool="Canva"` → در `xmp` دیده شود و وضعیت `edited`
   - ناهنجاری زمانی: `DateTime` دو روز بعد از `DateTimeOriginal` → `L1_TIMESTAMP_ANOMALY`؛ تاریخ آینده → ناهنجاری؛ سال ۱۹۹۹ → ناهنجاری
   - گزارش با `model_dump_json()` سریال می‌شود
3. اجرای `pytest` و `ruff`، به‌روزرسانی `PROGRESS.md`/`HANDOFF.md`، کامیت `feat: add layer 1 metadata forensics`.

**معیار پذیرش F6:** همه تست‌ها سبز (`pytest -q`)، حالت‌های چهارگانه `MetadataState` تست شده‌اند، `ruff` پاک، هیچ I/O شبکه‌ای یا نوشتن فایل بیرون از `tmp_path`.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
