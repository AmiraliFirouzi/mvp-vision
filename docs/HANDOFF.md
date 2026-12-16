# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۱ در جریان — ویژگی F3 کامل و تست‌ها سبز |
| قدم بعدی | ویژگی **F4**: `archive.py` (آرشیو JSON اتمیک + فاصله همینگ) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- ریپوی git در `insurance-fraud-mvp/` روی شاخه `main`. کامیت‌ها:
  1. `f69bae7` — `docs: bootstrap architecture and project docs`
  2. کامیت دوم — `feat: add installable skeleton and typed settings` (F1)
  3. کامیت سوم — `feat: add layer 0/1 data contracts` (F2)
  4. کامیت چهارم — `feat: add safe image loading and pHash` (F3)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۳۹ passed** (`test_smoke.py`, `test_config.py`, `test_schemas.py`, `test_imaging.py`). `ruff check .` پاک.
- قرارداد داده لایه ۰ و ۱ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`).
- `imaging.py` آماده است: `load_image(source, settings) -> tuple[ImageInfo, np.ndarray]` (فقط JPEG/PNG، سقف پیکسل، اعمال EXIF orientation، خطای `UnreadableImageError`)، `compute_phash(rgb) -> str` با `cv2.dct`، `hamming_distance(a, b)`.
- در `.venv` نصب شد: `numpy 2.4.6`, `Pillow 13.0.0`, `opencv-python-headless 5.1.0.95`. `pyproject.toml` و `requirements.txt` به‌روزند.
- هنوز هیچ کدی برای آرشیو یا لایه‌های ۰/۱ وجود ندارد.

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
│   └── imaging.py        # بارگذاری امن JPEG/PNG + pHash + فاصله همینگ
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    ├── test_config.py    # defaults / env override / مقدار نامعتبر
    ├── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
    └── test_imaging.py   # بارگذاری، orientation، pHash، همینگ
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
| F4 | `archive.py`: آرشیو اتمیک + همینگ | ⬜ **بعدی** |
| F5 | `layers/layer0_quality.py` | ⬜ |
| F6 | `layers/layer1_metadata.py` | ⬜ |
| F7 | جمع‌بندی اسناد + بازبینی قدم ۱ | ⬜ |

### دستورالعمل دقیق F4 (شروع از اینجا)

**هدف:** فقط `src/fraudguard/archive.py` و `tests/test_archive.py`. هیچ منطق لایه‌ای نوشته نشود و وابستگی جدیدی لازم نیست (همه‌چیز نصب است).

1. `archive.py`:
   - `class ArchiveError(ValueError)` برای فایل آرشیو خراب (JSON نامعتبر یا ساختار ناسازگار).
   - `class PhashArchive`: با `__init__(self, path: Path)`؛ فایل ناموجود = آرشیو خالی.
     - `entries(self) -> list[ArchiveEntry]`
     - `append(self, entry: ArchiveEntry) -> None`: بارگذاری → افزودن → نوشتن اتمیک (فایل موقت در همان پوشه + `os.replace`)، ساخت خودکار پوشه والد، قفل `threading.Lock` در سطح نمونه/ماژول.
     - `find_similar(self, phash_hex: str, max_distance: int) -> list[DuplicateCandidate]`: همه رکوردهای با فاصله همینگ ≤ آستانه، مرتب‌شده صعودی بر اساس فاصله، با `doc_id`/`filename`/`created_at` رکورد و `hamming_distance` محاسبه‌شده (از `imaging.hamming_distance`).
   - قالب فایل: `{"version": 1, "entries": [ ... ArchiveEntry ... ]}`. نوشتن با `encoding="utf-8"` و `ensure_ascii=False`.
2. تست‌ها (`tests/test_archive.py`، همه در `tmp_path`، بدون شبکه):
   - فایل ناموجود → `entries() == []` و `find_similar` خالی
   - `append` → فایل ساخته می‌شود، JSON معتبر با `version == 1`، رکورد بعد از ساخت نمونه جدید قابل خواندن است
   - `find_similar`: مرتب‌سازی صعودی، حذف رکوردهای دورتر از آستانه، محاسبه درست فاصله
   - فایل خراب (مثلاً `"{not json"`) → `ArchiveError`
   - پس از `append` هیچ فایل موقت باقی نمی‌ماند (فقط فایل آرشیو در پوشه)
   - نوشتن هم‌زمان از چند thread → همه رکوردها حفظ می‌شوند (تست قفل)
3. اجرای `pytest` و `ruff`، به‌روزرسانی `PROGRESS.md`/`HANDOFF.md`، کامیت `feat: add atomic JSON pHash archive`.

**معیار پذیرش F4:** همه تست‌ها سبز، آرشیو در `settings.archive_path` کار می‌کند، هیچ فایل موقتی جا نمی‌ماند، `ruff` پاک.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
