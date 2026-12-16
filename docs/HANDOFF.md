# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | قدم ۲ در جریان — ویژگی G3 کامل، ۱۰۴ تست سبز |
| قدم بعدی | ویژگی **G4**: `pixel/srm.py` (detector SRM) |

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
  8. کامیت هشتم — `docs: close step 1 and plan step 2` (F7)
  9. کامیت نهم — `feat: add layer 2 data contracts` (G1)
  10. کامیت دهم — `feat: add pixel forensics detector contract` (G2)
  11. کامیت یازدهم — `feat: add ELA pixel forensics detector` (G3)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `max_image_pixels`).
- تست‌ها: **۱۰۴ passed** (`test_smoke.py`, `test_config.py`, `test_schemas.py`, `test_imaging.py`, `test_archive.py`, `test_layer0_quality.py`, `test_layer1_metadata.py`, `test_pixel.py`). `ruff check .` پاک.
- قرارداد داده لایه ۰ تا ۲ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`، `Hotspot`، `PixelForensicsResult` با `heatmap` خارج از JSON، `Layer2Report`).
- `imaging.py` آماده است: `load_image(source, settings) -> tuple[ImageInfo, np.ndarray]` (فقط JPEG/PNG، سقف پیکسل، اعمال EXIF orientation، خطای `UnreadableImageError`)، `compute_phash(rgb) -> str` با `cv2.dct`، `validate_phash(phash_hex)`، `hamming_distance(a, b)`.
- `archive.py` آماده است: `PhashArchive(path)` با `entries()`، `append(entry)` (نوشتن اتمیک + قفل ماژول)، `find_similar(phash_hex, max_distance)`؛ خطای `ArchiveError` برای فایل خراب.
- در `.venv` نصب شد: `numpy 2.4.6`, `Pillow 13.0.0`, `opencv-python-headless 5.1.0.95`. `pyproject.toml` و `requirements.txt` به‌روزند.
- `layers/layer0_quality.py` آماده است: `analyze(rgb, archive, settings, *, doc_id, filename, source="ui") -> Layer0Report` — تاری با واریانس لاپلاسین، pHash، `find_similar` قبل از `append`، یافته‌های `L0_BLURRY` (MEDIUM) و `L0_DUPLICATE_CANDIDATE` (HIGH)، `status=WARNING` در صورت وجود یافته.
- `layers/layer1_metadata.py` آماده است: `analyze(raw: bytes, *, filename: str | None = None) -> Layer1Report` — EXIF (IFD0 + Exif IFD)، XMP (پارس XML با نگاشت namespace)، اسکن باینری نشانه‌های ویرایش/پیام‌رسان، الگوهای نام فایل WhatsApp/Telegram، تشخیص `MetadataState`، ناهنجاری‌های زمانی (`MAX_TIMESTAMP_DELTA=24h`, `MIN_YEAR=2000` ثابت ماژول)، یافته‌های `L1_EDITOR_MARKERS` (HIGH)، `L1_METADATA_STRIPPED_MESSENGER` (LOW)، `L1_METADATA_MISSING` (MEDIUM)، `L1_TIMESTAMP_ANOMALY` (MEDIUM). خطای تصویر نامعتبر → `UnreadableImageError`.
- `pixel/base.py` آماده است: `BasePixelForensicsDetector(ABC)` با `name: str` و `analyze(rgb) -> PixelForensicsResult`.
- `pixel/ela.py` آماده است: `ELADetector` با `name = "ela"` — ذخیره مجدد JPEG کیفیت ۹۰ در حافظه، اختلاف مطلق میانگین کانال‌ها ×۲۰ clip به ۲۵۵ و ÷۲۵۵، میانگین بلوک ۱۶×۱۶ (padding edge) و `cv2.resize` به `(W, H)`، امتیاز `100 * clip((p99.5 - p50) / 0.5, 0, 1)` روی نقشه درشت. helpers داخلی: `_validate_rgb`, `_jpeg_roundtrip`, `_block_mean`.
- هنوز SRM، fusion و کد لایه ۲ (`layers/layer2_pixel.py`) وجود ندارد؛ مدل‌های لایه ۲ در `schemas.py` آماده‌اند (G1).
- هنوز کدی برای لایه‌های ۳ و ۴، امتیازدهی و pipeline وجود ندارد.
- تصمیم‌های ضمنی قدم ۱ در ADR-017 ثبت شده‌اند.

## ۲. فایل‌های ساخته‌شده

```
insurance-fraud-mvp/
├── .gitignore            # venv، کش‌ها، data/archive.json، artifacts/
├── pyproject.toml        # پکیج fraudguard، deps، pytest/ruff config
├── requirements.txt      # همگام با pyproject (فقط deploy)
├── docs/
│   ├── ARCHITECTURE.md
│   ├── PROGRESS.md
│   ├── DECISIONS.md      # ADR-001..017
│   └── HANDOFF.md
├── src/fraudguard/
│   ├── __init__.py       # __version__ = "0.1.0"
│   ├── config.py         # Settings (pydantic-settings)
│   ├── schemas.py        # قرارداد داده لایه ۰ تا ۲ (Pydantic v2)
│   ├── imaging.py        # بارگذاری امن JPEG/PNG + pHash + فاصله همینگ
│   ├── archive.py        # آرشیو JSON اتمیک pHash (PhashArchive)
│   ├── layers/
│   │   ├── __init__.py
│   │   ├── layer0_quality.py   # تاری + pHash + تکراری
│   │   └── layer1_metadata.py  # EXIF/XMP، نشانه‌های باینری، پیام‌رسان، زمان
│   └── pixel/
│       ├── __init__.py
│       ├── base.py             # BasePixelForensicsDetector (ABC)
│       └── ela.py              # ELADetector
└── tests/
    ├── test_smoke.py     # نسخه پکیج
    ├── test_config.py    # defaults / env override / مقدار نامعتبر
    ├── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
    ├── test_imaging.py   # بارگذاری، orientation، pHash، همینگ
    ├── test_archive.py   # آرشیو اتمیک، خرابی، هم‌زمانی
    ├── test_layer0_quality.py  # تاری، تکراری، آستانه، ثبت در آرشیو
    ├── test_layer1_metadata.py # EXIF/XMP، نشانه‌ها، پیام‌رسان، زمان
    └── test_pixel.py           # قرارداد detector + ELA؛ SRM/fusion در G4–G5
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

هنگام افزودن وابستگی جدید (مثلاً `openai` در قدم ۳ یا `streamlit` در قدم ۵)، آن را با همین الگو نصب و هم‌زمان به `pyproject.toml` و `requirements.txt` اضافه کنید. برای قدم ۲ وابستگی جدیدی لازم نیست (`numpy`, `opencv-python-headless`, `Pillow` نصب‌اند).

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

## ۶. نقشه ویژگی‌های قدم ۲ (وضعیت در `PROGRESS.md`)

| # | ویژگی | وضعیت |
|---|---|---|
| G1 | اسکیمای لایه ۲ در `schemas.py` (`Hotspot`, `PixelForensicsResult`, `Layer2Report`) | ✅ Done |
| G2 | `pixel/base.py`: `BasePixelForensicsDetector` (ABC) | ✅ Done |
| G3 | `pixel/ela.py`: detector ELA | ✅ Done |
| G4 | `pixel/srm.py`: detector SRM | ⬜ **بعدی** |
| G5 | `pixel/fusion.py`: ادغام + استخراج hotspot (NMS) | ⬜ |
| G6 | `layers/layer2_pixel.py` + `config.py` (`artifacts_dir`) | ⬜ |
| G7 | جمع‌بندی اسناد و بستن قدم ۲ | ⬜ |

### اصول مشترک قدم ۲

- **WIP = 1** (ADR-016): هر G جدا پیاده، تست، اسناد و کامیت می‌شود؛ هیچ G از G قبلی جلو نزند.
- وابستگی جدید لازم نیست (`numpy`, `opencv-python-headless`, `Pillow` در `.venv` نصب‌اند).
- همه detectorها روی `rgb: np.ndarray` با shape `(H, W, 3)` و dtype `uint8` کار می‌کنند؛ ورودی نامعتبر (ابعاد/dtype غلط) → `ValueError`.
- **قرارداد heatmap:** خروجی هر detector یک `np.ndarray` دوبعدی `float32` هم‌ابعاد `(H, W)` با مقادیر نرمال‌شده در `[0, 1]` است.
- همه الگوریتم‌ها قطعی‌اند (بدون تصادف غیر seed‌دار)؛ تست‌ها از تصاویر مصنوعی با `np.random.default_rng(seed ثابت)` می‌سازند؛ آرتیفکت‌ها فقط زیر `tmp_path` نوشته می‌شوند؛ هیچ تستی شبکه نمی‌زند.
- ساختار پوشه: `src/fraudguard/pixel/__init__.py` (docstring کوتاه) + `base.py`, `ela.py`, `srm.py`, `fusion.py`.
- تست‌های پیکسلی در یک فایل `tests/test_pixel.py` (G2 تا G5) و تست لایه ۲ در `tests/test_layer2_pixel.py` (G6).

### دستورالعمل دقیق G4 — `pixel/srm.py` (شروع از اینجا)

**هدف:** `src/fraudguard/pixel/srm.py`، انتقال helperهای مشترک به `pixel/base.py` (اختیاری ولی توصیه‌شده) و تست‌ها در `tests/test_pixel.py`.

- `class SRMDetector(BasePixelForensicsDetector): name = "srm"`.
- `analyze(rgb)`:
  1. اعتبارسنجی `rgb` (uint8، `(H, W, 3)`، غیرخالی) → `ValueError`. **بازآرایی:** `_validate_rgb`، `_block_mean` و منطق امتیاز دُم را از `ela.py` به توابع عمومی `validate_rgb`, `block_mean`, `tail_score(coarse)` در `pixel/base.py` منتقل کن تا `ela.py` و `srm.py` هر دو از آن‌ها استفاده کنند (تست‌های ELA نباید تغییر کنند).
  2. خاکستری float32 (`cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)`).
  3. اعمال ۴ تا ۶ کرنل بالاگذر (۳×۳ و ۵×۵، مرتبه اول؛ مثلاً `[[-1,2,-1],[-2,4,-2],[-1,2,-1]]`، `[[0,1,0],[1,-4,1],[0,1,0]]`، کرنل‌های جهت‌دار افقی/عمودی و ۵×۵) با `cv2.filter2D`؛ میانگین قدرمطلق پاسخ‌ها → نقشه باقی‌مانده.
  4. نرمال‌سازی: `np.clip(residual / max(p99, 1e-6), 0, 1)` (نقشه پیکسلی `float32` در `[0, 1]`؛ اگر `p99` صفر بود خروجی صفر).
  5. `heatmap`: همان نقشه پیکسلی (هم‌ابعاد ورودی). `score`: `tail_score(block_mean(residual_map, 16))` با همان سنجه ELA (`100 * clip((p99.5 - p50) / 0.5, 0, 1)`).
- تست‌ها: shape/dtype/بازه و determinism؛ تصویر با وصله دست‌کاری‌شده مصنوعی → `score` بالاتر از سالم (و میانگین heatmap در ناحیه وصله بیشتر از ناحیه سالم)؛ `method == "srm"`؛ تصویر یکنواخت → امتیاز ۰؛ ورودی نامعتبر → `ValueError`.
- اسناد + کامیت `feat: add SRM pixel forensics detector`.

### G5 — `pixel/fusion.py`

**هدف:** فقط `src/fraudguard/pixel/fusion.py` + تست‌ها در `tests/test_pixel.py`.

- `fuse(ela: PixelForensicsResult, srm: PixelForensicsResult) -> tuple[np.ndarray, list[Hotspot], float]`:
  - اگر `ela.heatmap.shape != srm.heatmap.shape` → `ValueError`.
  - `heat = np.clip(0.6 * ela.heatmap + 0.4 * srm.heatmap, 0.0, 1.0)` (float32).
  - ماسک: `heat >= max(np.percentile(heat, 97), 0.25)`؛ `cv2.connectedComponentsWithStats`؛ کامپوننت‌های کوچک‌تر از `max(64, 0.0005 * H * W)` حذف.
  - هر کامپوننت: `bbox = (x, y, w, h)`؛ `score = 100 * min(1.0, mean(heat[bbox]))`؛ `method`: `"fusion"` اگر میانگین ELA و SRM در bbox هر دو ≥ 0.5، وگرنه `"ela"` یا `"srm"` هرکدام بیشتر بود (قاعده در docstring ثبت شود).
  - NMS: مرتب‌سازی نزولی `score`؛ حذف هر کاندیدی که `IoU > 0.3` با کاندید نگه‌داشته‌شده دارد؛ حداکثر ۵ hotspot.
  - `pixel_risk`: میانگین وزنی `0.5 * (بیشترین score / 100) + 0.5 * mean(heat)` × ۱۰۰، clip به `[0, 100]`؛ بدون hotspot → `0.0`.
- تست‌ها (نقشه‌های مصنوعی float32 مستقیم): دو قله در نقاط معلوم → دو hotspot با bbox شامل قله و مرتب نزولی؛ بیش از ۵ قله → حداکثر ۵؛ دو کاندید با IoU بالا → NMS یکی را نگه می‌دارد؛ قله ELA-محور امتیاز بالاتر از قله SRM-محور هم‌ارتفاع دارد (تأیید وزن ۰٫۶/۰٫۴)؛ heatmap صفر → hotspots خالی و `pixel_risk == 0.0`؛ عدم تطابق shape → `ValueError`.
- اسناد + کامیت `feat: add pixel forensics fusion and hotspot extraction`.

### G6 — `layers/layer2_pixel.py`

**هدف:** `src/fraudguard/layers/layer2_pixel.py`، افزودن `artifacts_dir` به `config.py` (و تستش در `test_config.py`) و `tests/test_layer2_pixel.py`.

1. `config.py`: `artifacts_dir: Path = Path("artifacts")` (قابل override با `FRAUDGUARD_ARTIFACTS_DIR`).
2. `analyze(rgb: np.ndarray, settings: Settings, *, run_id: str, detectors: Sequence[BasePixelForensicsDetector] | None = None) -> Layer2Report`:
   - `run_id` فقط `[A-Za-z0-9_-]+` (جلوگیری از path traversal)؛ نامعتبر → `ValueError`.
   - detectorهای پیش‌فرض `[ELADetector(), SRMDetector()]`؛ ELA و SRM اجرا و با `fuse` ادغام شوند.
   - ذخیره `settings.artifacts_dir / run_id / "heatmap.png"` (رنگ‌آمیزی `cv2.applyColorMap` روی heatmap 8-بیتی) و `overlay.png` (تصویر اصلی + کادر قرمز دور هر hotspot + برچسب امتیاز).
   - `heatmap_path` / `overlay_path`: مسیر نسبی به‌صورت `as_posix()`، مثلاً `artifacts/{run_id}/heatmap.png`.
   - به ازای هر hotspot یک یافته: `code="L2_SUSPICIOUS_REGION"`، `severity=HIGH` اگر `score >= 60` وگرنه `MEDIUM`، `layer=2`، `evidence={"bbox": list(bbox), "score": score, "method": method}`.
   - `status = WARNING` اگر hotspot/یافته باشد وگرنه `OK`.
3. تست‌ها (`tests/test_layer2_pixel.py`، همه با `Settings(artifacts_dir=tmp_path / "artifacts")`): تصویر سالم (گرادیان/بافت یکنواخت + نویز کم) → بدون hotspot، هر دو فایل ساخته شده، `model_dump_json()` بدون خطا، مسیرها نسبی و posix؛ تصویر با وصله دست‌کاری‌شده در مختصات معلوم → حداقل یک hotspot با هم‌پوشانی bbox با وصله؛ overlay دارای پیکسل قرمز کادر در مرز bbox؛ `run_id` نامعتبر (`"../x"`, `"a/b"`) → `ValueError`؛ هیچ فایلی بیرون `artifacts_dir` نوشته نشود.
4. اسناد + کامیت `feat: add layer 2 pixel forensics pipeline`.

### G7 — جمع‌بندی قدم ۲

- همگام‌سازی ۴ سند با کد واقعی: امضای `analyze`/`fuse`، کدهای یافته `L2_*`، فیلدهای `Layer2Report`، `artifacts_dir`، نگاشت `PixelForensicsResult` به `schemas.py`.
- ثبت ADR جدید در صورت تصمیم ضمنی جدید؛ علامت ✅ قدم ۲ در `PROGRESS.md`؛ نوشتن نقشه ویژگی‌های قدم ۳ (`H1..`) در `HANDOFF.md`.
- کامیت `docs: close step 2 and plan step 3`.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
