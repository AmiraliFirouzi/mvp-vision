# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۱ در جریان — ویژگی F1 کامل و تست‌ها سبز |
| قدم بعدی | ویژگی **F2**: `schemas.py` (مدل‌های لایه ۰ و ۱) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- ریپوی git در `insurance-fraud-mvp/` روی شاخه `main`. کامیت‌ها:
  1. `f69bae7` — `docs: bootstrap architecture and project docs`
  2. کامیت دوم — `feat: add installable skeleton and typed settings` (F1)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۴ passed** (`tests/test_smoke.py`, `tests/test_config.py`). `ruff check .` پاک.
- هنوز هیچ کدی برای مدل داده، تصویر، آرشیو یا لایه‌های ۰/۱ وجود ندارد.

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
│   └── config.py         # Settings (pydantic-settings)
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    └── test_config.py    # defaults / env override / مقدار نامعتبر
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
| F2 | `schemas.py` مدل‌های لایه ۰ و ۱ | ⬜ **بعدی** |
| F3 | `imaging.py`: بارگذاری امن + pHash | ⬜ |
| F4 | `archive.py`: آرشیو اتمیک + همینگ | ⬜ |
| F5 | `layers/layer0_quality.py` | ⬜ |
| F6 | `layers/layer1_metadata.py` | ⬜ |
| F7 | جمع‌بندی اسناد + بازبینی قدم ۱ | ⬜ |

### دستورالعمل دقیق F2 (شروع از اینجا)

**هدف:** فقط `src/fraudguard/schemas.py` و `tests/test_schemas.py`. هیچ منطق تصویری/آرشیو/لایه نوشته نشود.

1. مدل‌ها با Pydantic v2 و `model_config = ConfigDict(extra="forbid")`:
   - Enumها: `LayerStatus` (`ok`, `warning`, `error`, `skipped`)، `Severity` (`info`, `low`, `medium`, `high`, `critical`)، `MetadataState` (`intact`, `edited`, `stripped_messenger`, `stripped_unknown`)
   - `Finding`: `code`, `severity`, `title_fa`, `detail_fa`, `evidence: dict`, `layer: int`
   - `AnalysisRequest`: `file_path: Path | None`, `file_bytes: bytes | None`, `declared_total: Decimal | None`, `declared_date: str | None`, `claim_id: str | None` + validator «دقیقاً یکی از file_path/file_bytes»
   - `ImageInfo`: `width`, `height`, `mode`, `format`, `sha256`, `pixel_count`
   - `Layer0Report`: `status`, `blur_score`, `is_blurry`, `phash_hex`, `duplicate_candidates: list[DuplicateCandidate]`, `findings: list[Finding]`
   - `DuplicateCandidate`: `doc_id`, `filename`, `hamming_distance`, `created_at`
   - `ArchiveEntry`: `doc_id`, `phash_hex`, `filename`, `created_at`, `source`
   - `TimestampAnomaly`: `field`, `value`, `reason_fa`
   - `Layer1Report`: `status`, `metadata_state`, `exif: dict[str, str]`, `xmp: dict[str, str]`, `editor_markers: list[str]`, `messenger_markers: list[str]`, `timestamp_anomalies: list[TimestampAnomaly]`, `findings: list[Finding]`
2. تست‌ها (`tests/test_schemas.py`): سریال‌سازی/دسریال‌سازی JSON هر مدل، رد فیلد اضافه، رد `AnalysisRequest` بدون فایل یا با هر دو، مقدار پیش‌فرض‌ها.
3. اجرای `pytest` و `ruff`، به‌روزرسانی `PROGRESS.md`/`HANDOFF.md`، کامیت `feat: add layer 0/1 data contracts`.

**معیار پذیرش F2:** همه تست‌ها سبز، `model_dump_json()` برای `Layer0Report` و `Layer1Report` خروجی معتبر می‌دهد، `ruff` پاک، هیچ کد اضافه‌ای خارج از `schemas.py` و تستش نیست.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
