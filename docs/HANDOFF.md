# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۱ در جریان — ویژگی F2 کامل و تست‌ها سبز |
| قدم بعدی | ویژگی **F3**: `imaging.py` (بارگذاری امن تصویر + pHash) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- ریپوی git در `insurance-fraud-mvp/` روی شاخه `main`. کامیت‌ها:
  1. `f69bae7` — `docs: bootstrap architecture and project docs`
  2. کامیت دوم — `feat: add installable skeleton and typed settings` (F1)
  3. کامیت سوم — `feat: add layer 0/1 data contracts` (F2)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۲۲ passed** (`test_smoke.py`, `test_config.py`, `test_schemas.py`). `ruff check .` پاک.
- قرارداد داده لایه ۰ و ۱ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`).
- هنوز هیچ کدی برای تصویر، آرشیو یا لایه‌های ۰/۱ وجود ندارد.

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
│   └── schemas.py        # قرارداد داده لایه ۰ و ۱ (Pydantic v2)
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    ├── test_config.py    # defaults / env override / مقدار نامعتبر
    └── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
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
| F3 | `imaging.py`: بارگذاری امن + pHash | ⬜ **بعدی** |
| F4 | `archive.py`: آرشیو اتمیک + همینگ | ⬜ |
| F5 | `layers/layer0_quality.py` | ⬜ |
| F6 | `layers/layer1_metadata.py` | ⬜ |
| F7 | جمع‌بندی اسناد + بازبینی قدم ۱ | ⬜ |

### دستورالعمل دقیق F3 (شروع از اینجا)

**هدف:** فقط `src/fraudguard/imaging.py` و `tests/test_imaging.py` + افزودن `numpy` و `Pillow` به وابستگی‌ها. هیچ آرشیو یا لایه‌ای نوشته نشود.

1. نصب وابستگی‌ها در `.venv` (شبکه ناپایدار است؛ `--no-cache-dir` و timeout):
   `.\.venv\Scripts\python.exe -m pip install --no-cache-dir --timeout 60 numpy Pillow`
   سپس `numpy>=1.26` و `Pillow>=10.2` را به `pyproject.toml` و `requirements.txt` اضافه کنید.
2. `imaging.py`:
   - `class UnreadableImageError(ValueError)` برای فایل غیرقابل دیکد/فرمت غیرمجاز/ابعاد بیش از حد.
   - `load_image(source: Path | bytes, settings: Settings) -> tuple[ImageInfo, np.ndarray]`: فقط JPEG/PNG؛ `Image.open` + `verify`/`load`؛ تبدیل به `RGB` (`uint8`, shape `(H, W, 3)`)؛ رد تصویر با `width*height > settings.max_image_pixels`؛ `sha256` بایت خام؛ پر کردن `ImageInfo` (`width`, `height`, `mode="RGB"`, `format`, `sha256`, `pixel_count`).
   - `compute_phash(rgb: np.ndarray) -> str`: خاکستری → resize ۳۲×۳۲ (`INTER_AREA`) → `cv2.dct` → بلوک ۸×۸ بالا-چپ بدون DC → آستانه میانه → ۶۴ بیت → ۱۶ کاراکتر هگز کوچک.
   - `hamming_distance(a: str, b: str) -> int`: XOR روی ۶۴ بیت.
   - توجه: `cv2` (opencv-python-headless) هنوز در `.venv` نصب نیست؛ در F3 فقط در صورت نیاز به DCT نصب شود. اگر نصب opencv روی این شبکه غیرممکن بود، DCT را با `numpy`/`scipy` پیاده کنید و در ADR ثبت کنید (تصمیم ADR-007 انتظار OpenCV دارد).
3. تست‌ها (`tests/test_imaging.py`، بدون هیچ فایل باینری در ریپو؛ ساخت تصویر با PIL در `tmp_path`):
   - JPEG و PNG معتبر → `ImageInfo` درست، `rgb.dtype == uint8`، shape درست
   - بایت خراب / فرمت غیرمجاز (مثلاً BMP) → `UnreadableImageError`
   - `max_image_pixels` کوچک → `UnreadableImageError`
   - pHash: خروجی ۱۶ هگز؛ فاصله pHash تصویر اصلی با نسخه JPEG فشرده‌شده ≤ ۸؛ فاصله دو تصویر متفاوت > ۸
   - `hamming_distance` با مقادیر معلوم
4. اجرای `pytest` و `ruff`، به‌روزرسانی `PROGRESS.md`/`HANDOFF.md`، کامیت `feat: add safe image loading and pHash`.

**معیار پذیرش F3:** همه تست‌ها سبز، `ImageInfo` قابل سریال‌سازی، pHash دقیقاً ۱۶ هگز، هیچ I/O شبکه‌ای، `ruff` پاک.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
