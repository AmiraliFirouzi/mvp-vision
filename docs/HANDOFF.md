# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۰ کامل شد؛ هیچ کد پایتونی وجود ندارد |
| قدم بعدی | **قدم ۱** (فقط با دستور صریح کاربر) |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- پوشه پروژه `insurance-fraud-mvp/` ساخته شده و **تنها محتوای آن `docs/` است**.
- چهار سند زنده نوشته شده‌اند: `ARCHITECTURE.md`، `PROGRESS.md`، `DECISIONS.md`، `HANDOFF.md`.
- هیچ فایل پایتون، `pyproject.toml`، `requirements.txt`، تست یا نمونه‌ای وجود ندارد.
- ریپوی git در `insurance-fraud-mvp/` با شاخه `main` راه‌اندازی شده و کامیت اولیه ثبت شده است. هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.

## ۲. فایل‌های ساخته‌شده در این سشن

```
insurance-fraud-mvp/
├── .gitignore            # venv، کش‌ها، data/archive.json، artifacts/
└── docs/
    ├── ARCHITECTURE.md   # نقشه معماری، جریان داده، قراردادها، فرمول امتیاز
    ├── PROGRESS.md       # چک‌لیست ۵ قدم + گزارش pytest
    ├── DECISIONS.md      # ADR-001 تا ADR-015
    └── HANDOFF.md        # همین سند
```

هیچ فایل دیگری ایجاد یا تغییر داده نشده است. کامیت اولیه: `docs: bootstrap architecture and project docs`.

## ۳. اجرا و تست

هنوز چیزی برای اجرا وجود ندارد. از قدم ۱ به بعد:

```powershell
cd "D:\Road DataScience\insu fru\insurance-fraud-mvp"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -q
```

## ۴. فرض‌ها (تأیید یا اصلاح شوند)

1. نام پکیج `fraudguard` و ساختار `src/` انتخاب شده است (ADR-012).
2. امتیاز ریسک ۰–۱۰۰ و **بالاتر = مشکوک‌تر** است (ADR-011).
3. وزن‌ها و آستانه‌های پیشنهادی در ARCHITECTURE §۷ سیاست اولیه‌اند، نه عدد نهایی کسب‌وکار.
4. ورودی MVP فقط JPEG/PNG است (ADR-014).
5. `mock_mode=True` پیش‌فرض است؛ بدون کلید API همه‌چیز کار می‌کند.
6. لایه‌ها ۰ تا ۴ نام‌گذاری می‌شوند (ADR-001).

## ۵. پرسش‌های باز

| # | پرسش | پیشنهاد پیش‌فرض |
|---|---|---|
| 1 | provider/مدل VLM برای دموی واقعی؟ (Gemini / OpenRouter / local) | OpenRouter یا Gemini با endpoint سازگار OpenAI؛ mock برای تست |
| 2 | آیا `git init` در `insurance-fraud-mvp/` انجام شود؟ | بله، در ابتدای قدم ۱ |
| 3 | زبان فونت UI: وزیرمتن از CDN یا فایل محلی؟ | CDN با fallback به Tahoma |
| 4 | نمونه‌های دمو با تصاویر ساختگی PIL کافی است یا اسکن واقعی (بدون داده حساس)؟ | ساختگی در قدم ۵؛ امکان جایگزینی دستی |
| 5 | آستانه تاری ۱۰۰ و همینگ ۸ مناسب دامنه است؟ | مقادیر پیش‌فرض config؛ در قدم ۵ با نمونه‌ها کالیبره شود |

## ۶. دستورالعمل دقیق قدم ۱

**هدف:** اسکلت اجرایی پروژه + لایه ۰ + لایه ۱ + تست‌های سبز. هیچ کدی از لایه‌های ۲ تا ۵ نوشته نشود.

### گام‌های اجرا

1. `git init` (در صورت تأیید) و `.gitignore` با `.venv/`, `__pycache__/`, `data/archive.json`, `artifacts/`, `.env`, `*.egg-info/`.
2. ساخت `pyproject.toml` (PEP 621): نام `fraudguard`، `requires-python = ">=3.11"`، وابستگی‌های runtime و گروه `dev`، تنظیمات pytest (`testpaths=["tests"]`, `addopts="-q"`) و ruff. `requirements.txt` همگام برای deploy.
3. `src/fraudguard/__init__.py` با `__version__ = "0.1.0"`.
4. `config.py`: `Settings` با `pydantic-settings` — `blur_threshold=100.0`, `phash_duplicate_distance=8`, `archive_path=Path("data/archive.json")`, `max_image_pixels`, `mock_mode=True`. مقادیر از env با پیشوند `FRAUDGUARD_`.
5. `schemas.py` (فقط مدل‌های قدم ۱): `LayerStatus`, `Severity`, `Finding`, `AnalysisRequest`, `ImageInfo`, `Layer0Report`, `DuplicateCandidate`, `ArchiveEntry`, `MetadataState`, `TimestampAnomaly`, `Layer1Report`. همه با `extra="forbid"`؛ تست سریال‌سازی JSON.
6. `imaging.py`: `load_image(path|bytes) -> ImageInfo` با اعتبارسنجی فرمت/ابعاد/حجم، `to_rgb_array`, `compute_phash(img) -> str` (DCT ۳۲×۳۲، ۸×۸ بدون DC، میانه) و `hamming_distance`.
7. `archive.py`: `load()`, `append(entry)`, `find_similar(phash, max_distance)`؛ نوشتن اتمیک با `os.replace` و قفل `threading.Lock`؛ ساخت خودکار پوشه `data/`.
8. `layers/layer0_quality.py`: `analyze(image_info, archive) -> Layer0Report` — تاری، pHash، کاندیدهای تکراری، به‌روزرسانی آرشیو.
9. `layers/layer1_metadata.py`: `analyze(raw_bytes) -> Layer1Report` — EXIF با Pillow، XMP با `xml.etree`، اسکن باینری markerها (لیست در ARCHITECTURE §۵)، هیوریستیک `MetadataState`، ناهنجاری‌های زمانی، تولید `Finding`ها.
10. تست‌ها (`tests/`): `conftest.py` با تصاویر ساختگی (تار/شارپ، دو تصویر یکسان، JPEG با EXIF ساختگی، JPEG با marker فتوشاپ، JPEG بدون EXIF) و تست‌های واحد هر دو لایه + تست قرارداد schema. بدون شبکه.
11. اجرای `pytest -q` و `ruff check .`؛ ثبت خروجی در `PROGRESS.md`.
12. به‌روزرسانی هر ۴ سند: تیک تسک‌ها، ADRهای جدید (مثلاً آستانه‌ها)، `HANDOFF.md` با وضعیت و دستور قدم ۲.

### معیار پذیرش قدم ۱

- [ ] `pip install -e ".[dev]"` بدون خطا
- [ ] `pytest -q` سبز (حداقل ۱۲ تست)
- [ ] هیچ تستی شبکه یا فایل خارج از `tmp_path` نمی‌نویسد
- [ ] `Layer0Report` و `Layer1Report` با `model_dump_json` سریال می‌شوند
- [ ] روی یک JPEG بدون EXIF، وضعیت `stripped_*` و روی JPEG با marker فتوشاپ، `edited` برمی‌گردد
- [ ] pHash دو نسخه از یک تصویر با فشرده‌سازی مختلف، فاصله ≤ ۸ دارد
- [ ] `docs/` به‌روز و بدون تناقض
- [ ] هیچ `TODO` یا کد مرده در کد نیست

## ۷. قواعد ثابت سشن‌ها

- فقط قدم درخواست‌شده پیاده می‌شود؛ جلوتر نرو.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
