# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۱ در جریان — ویژگی F6 کامل و تست‌ها سبز |
| قدم بعدی | ویژگی **F7**: جمع‌بندی اسناد و بستن قدم ۱ (بدون کد جدید) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- ریپوی git در `insurance-fraud-mvp/` روی شاخه `main`. کامیت‌ها:
  1. `f69bae7` — `docs: bootstrap architecture and project docs`
  2. کامیت دوم — `feat: add installable skeleton and typed settings` (F1)
  3. کامیت سوم — `feat: add layer 0/1 data contracts` (F2)
  4. کامیت چهارم — `feat: add safe image loading and pHash` (F3)
  5. کامیت پنجم — `feat: add atomic JSON pHash archive` (F4)
  6. کامیت ششم — `feat: add layer 0 quality and duplicate checks` (F5)
  7. کامیت هفتم — `feat: add layer 1 metadata forensics` (F6)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۷۱ passed** (`test_smoke.py`, `test_config.py`, `test_schemas.py`, `test_imaging.py`, `test_archive.py`, `test_layer0_quality.py`, `test_layer1_metadata.py`). `ruff check .` پاک.
- قرارداد داده لایه ۰ و ۱ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`).
- `imaging.py` آماده است: `load_image(source, settings) -> tuple[ImageInfo, np.ndarray]` (فقط JPEG/PNG، سقف پیکسل، اعمال EXIF orientation، خطای `UnreadableImageError`)، `compute_phash(rgb) -> str` با `cv2.dct`، `validate_phash(phash_hex)`، `hamming_distance(a, b)`.
- `archive.py` آماده است: `PhashArchive(path)` با `entries()`، `append(entry)` (نوشتن اتمیک + قفل ماژول)، `find_similar(phash_hex, max_distance)`؛ خطای `ArchiveError` برای فایل خراب.
- در `.venv` نصب شد: `numpy 2.4.6`, `Pillow 13.0.0`, `opencv-python-headless 5.1.0.95`. `pyproject.toml` و `requirements.txt` به‌روزند.
- `layers/layer0_quality.py` آماده است: `analyze(rgb, archive, settings, *, doc_id, filename, source="ui") -> Layer0Report` — تاری با واریانس لاپلاسین، pHash، `find_similar` قبل از `append`، یافته‌های `L0_BLURRY` (MEDIUM) و `L0_DUPLICATE_CANDIDATE` (HIGH)، `status=WARNING` در صورت وجود یافته.
- `layers/layer1_metadata.py` آماده است: `analyze(raw: bytes, *, filename: str | None = None) -> Layer1Report` — EXIF (IFD0 + Exif IFD)، XMP (پارس XML با نگاشت namespace)، اسکن باینری نشانه‌های ویرایش/پیام‌رسان، الگوهای نام فایل WhatsApp/Telegram، تشخیص `MetadataState`، ناهنجاری‌های زمانی (`MAX_TIMESTAMP_DELTA=24h`, `MIN_YEAR=2000` ثابت ماژول)، یافته‌های `L1_EDITOR_MARKERS` (HIGH)، `L1_METADATA_STRIPPED_MESSENGER` (LOW)، `L1_METADATA_MISSING` (MEDIUM)، `L1_TIMESTAMP_ANOMALY` (MEDIUM). خطای تصویر نامعتبر → `UnreadableImageError`.
- هنوز کدی برای لایه‌های ۲ تا ۴، امتیازدهی و pipeline وجود ندارد.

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
│       ├── layer0_quality.py   # تاری + pHash + تکراری
│       └── layer1_metadata.py  # EXIF/XMP، نشانه‌های باینری، پیام‌رسان، زمان
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    ├── test_config.py    # defaults / env override / مقدار نامعتبر
    ├── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
    ├── test_imaging.py   # بارگذاری، orientation، pHash، همینگ
    ├── test_archive.py   # آرشیو اتمیک، خرابی، هم‌زمانی
    ├── test_layer0_quality.py  # تاری، تکراری، آستانه، ثبت در آرشیو
    └── test_layer1_metadata.py # EXIF/XMP، نشانه‌ها، پیام‌رسان، زمان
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
| F6 | `layers/layer1_metadata.py` | ✅ Done |
| F7 | جمع‌بندی اسناد + بازبینی قدم ۱ | ⬜ **بعدی** |

### دستورالعمل دقیق F7 — جمع‌بندی اسناد و بستن قدم ۱ (شروع از اینجا)

**هدف:** فقط اسناد، بدون کد جدید و بدون تست جدید.

1. `ARCHITECTURE.md`: بازبینی و همگام‌سازی با کد واقعی:
   - §۵ (لایه ۰ و ۱): امضای واقعی توابع، نام یافته‌ها (`L0_*`, `L1_*`) و ثابت‌های زمانی (`MAX_TIMESTAMP_DELTA=24h`, `MIN_YEAR=2000`) را اضافه/اصلاح کن؛ ذکر کن که GPS و thumbnail هنوز پیاده نشده‌اند.
   - §۶: وضعیت مدل‌های لایه ۰/۱ را «پیاده‌شده» ثبت کن.
   - §۴ درخت پروژه: برچسب `[قدم ۱]` فایل‌های ساخته‌شده را به ✅ تغییر بده.
2. `PROGRESS.md`:
   - قدم ۱ را ✅ کن و ردیف نمای کلی را به Done تغییر بده؛ «قدم فعال» را به «قدم ۲ — آماده برای شروع» تغییر بده.
   - F7 را ✅ کن.
3. `DECISIONS.md`: یک ADR جدید (ADR-017) برای تصمیم‌های ضمنی قدم ۱: ثابت‌های زمانی در `layer1_metadata.py` (نه config)، قفل آرشیو در سطح ماژول، `validate_phash` مشترک، و اعمال EXIF orientation در `load_image`.
4. `HANDOFF.md`: وضعیت را روی «پایان قدم ۱ / شروع قدم ۲» بگذار و دستورالعمل قدم ۲ را با شکستن به ویژگی‌ها بنویس:
   - G1: اسکیمای لایه ۲ در `schemas.py` (`Hotspot`, `Layer2Report`, `PixelForensicsResult`) + تست
   - G2: `pixel/base.py` (`BasePixelForensicsDetector` ABC با `name` و `analyze(rgb) -> PixelForensicsResult`)
   - G3: `pixel/ela.py` (ELA کیفیت ۹۰، تقویت ۲۰×، میانگین بلوک ۱۶×۱۶، آستانه صدکی)
   - G4: `pixel/srm.py` (فیلترهای بالاگذر ۳×۳، میانگین قدرمطلق، نرمال‌سازی)
   - G5: `pixel/fusion.py` (ادغام ۰٫۶ ELA + ۰٫۴ SRM، مؤلفه‌های متصل، NMS با IoU 0.3، حداکثر ۵ hotspot با bbox/score/method)
   - G6: `layers/layer2_pixel.py` (ذخیره `artifacts/{run_id}/heatmap.png` و `overlay.png` با کادر قرمز، ساخت `Layer2Report`، یافته‌های `L2_*`)
   - G7: جمع‌بندی قدم ۲
   - برای هر ویژگی معیار تست مشخص بنویس (تصاویر مصنوعی: دست‌کاری ناحیه‌ای با paste/رنگ‌آمیزی و بررسی اینکه hotspot با ناحیه دست‌کاری‌شده هم‌پوشانی دارد؛ seed ثابت؛ بدون شبکه).
5. کامیت `docs: close step 1 and plan step 2`.

**معیار پذیرش F7:** هیچ تناقضی بین چهار سند و کد واقعی نمانده باشد؛ `pytest` همان ۷۱ passed را بدهد؛ قدم ۲ در `HANDOFF.md` آماده شروع باشد.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
