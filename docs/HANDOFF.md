# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۱ در جریان — ویژگی F4 کامل و تست‌ها سبز |
| قدم بعدی | ویژگی **F5**: `layers/layer0_quality.py` (تاری + pHash + تکراری) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- ریپوی git در `insurance-fraud-mvp/` روی شاخه `main`. کامیت‌ها:
  1. `f69bae7` — `docs: bootstrap architecture and project docs`
  2. کامیت دوم — `feat: add installable skeleton and typed settings` (F1)
  3. کامیت سوم — `feat: add layer 0/1 data contracts` (F2)
  4. کامیت چهارم — `feat: add safe image loading and pHash` (F3)
  5. کامیت پنجم — `feat: add atomic JSON pHash archive` (F4)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۵۰ passed** (`test_smoke.py`, `test_config.py`, `test_schemas.py`, `test_imaging.py`, `test_archive.py`). `ruff check .` پاک.
- قرارداد داده لایه ۰ و ۱ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`).
- `imaging.py` آماده است: `load_image(source, settings) -> tuple[ImageInfo, np.ndarray]` (فقط JPEG/PNG، سقف پیکسل، اعمال EXIF orientation، خطای `UnreadableImageError`)، `compute_phash(rgb) -> str` با `cv2.dct`، `validate_phash(phash_hex)`، `hamming_distance(a, b)`.
- `archive.py` آماده است: `PhashArchive(path)` با `entries()`، `append(entry)` (نوشتن اتمیک + قفل ماژول)، `find_similar(phash_hex, max_distance)`؛ خطای `ArchiveError` برای فایل خراب.
- در `.venv` نصب شد: `numpy 2.4.6`, `Pillow 13.0.0`, `opencv-python-headless 5.1.0.95`. `pyproject.toml` و `requirements.txt` به‌روزند.
- هنوز هیچ کدی برای لایه‌های ۰ و ۱ وجود ندارد.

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
│   └── archive.py        # آرشیو JSON اتمیک pHash (PhashArchive)
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    ├── test_config.py    # defaults / env override / مقدار نامعتبر
    ├── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
    ├── test_imaging.py   # بارگذاری، orientation، pHash، همینگ
    └── test_archive.py   # آرشیو اتمیک، خرابی، هم‌زمانی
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
| F5 | `layers/layer0_quality.py` | ⬜ **بعدی** |
| F6 | `layers/layer1_metadata.py` | ⬜ |
| F7 | جمع‌بندی اسناد + بازبینی قدم ۱ | ⬜ |

### دستورالعمل دقیق F5 (شروع از اینجا)

**هدف:** فقط `src/fraudguard/layers/__init__.py`، `src/fraudguard/layers/layer0_quality.py` و `tests/test_layer0_quality.py`. هیچ منطق لایه ۱ نوشته نشود. وابستگی جدید لازم نیست.

1. `layers/__init__.py` با docstring کوتاه.
2. `layer0_quality.py`:
   - `analyze(rgb: np.ndarray, archive: PhashArchive, settings: Settings, *, doc_id: str, filename: str, source: str = "ui") -> Layer0Report`
   - تاری: خاکستری با `cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)`، `blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())`، `is_blurry = blur_score < settings.blur_threshold`. یافته در صورت تاری: `code="L0_BLURRY"`, `severity=Severity.MEDIUM`, `layer=0`.
   - pHash با `compute_phash(rgb)`.
   - `find_similar` **قبل از** `append` با `settings.phash_duplicate_distance` (تا خودش را پیدا نکند)؛ برای هر کاندید یک یافته: `code="L0_DUPLICATE_CANDIDATE"`, `severity=Severity.HIGH`, `layer=0`, `evidence={"doc_id": ..., "hamming_distance": ...}`.
   - `archive.append(ArchiveEntry(doc_id=..., phash_hex=..., filename=..., created_at=datetime.now(UTC), source=source))`.
   - `status = LayerStatus.WARNING` اگر یافته‌ای هست، وگرنه `LayerStatus.OK`.
3. تست‌ها (`tests/test_layer0_quality.py`، همه در `tmp_path`):
   - تصویر شارپ → `is_blurry=False`، بدون یافته، status OK
   - تصویر تار (یک‌رنگ یا گاوسی‌شده) → `is_blurry=True`، یافته `L0_BLURRY`، status WARNING
   - آستانه سفارشی با `Settings(blur_threshold=...)` رفتار را عوض می‌کند
   - `phash_hex` گزارش برابر `compute_phash(rgb)`؛ رکورد در آرشیو ذخیره شده (`doc_id`, `source`, `created_at` با timezone)
   - آرشیو از قبل دارای رکورد مشابه → کاندید در گزارش + یافته `L0_DUPLICATE_CANDIDATE` با evidence درست
   - تحلیل دوباره همان تصویر با `doc_id` جدید → کاندید رکورد قبلی با فاصله ۰
   - همه `Finding.layer == 0`
4. اجرای `pytest` و `ruff`، به‌روزرسانی اسناد، کامیت `feat: add layer 0 quality and duplicate checks`.

**معیار پذیرش F5:** همه تست‌ها سبز، گزارش با `model_dump_json()` سریال می‌شود، آرشیو فقط در `tmp_path` تست نوشته می‌شود، `ruff` پاک.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
