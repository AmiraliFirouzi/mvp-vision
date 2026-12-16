# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | پایان قدم ۱ — ویژگی‌های F1 تا F7 کامل، ۷۱ تست سبز |
| قدم بعدی | قدم ۲ — ویژگی **G1**: اسکیمای لایه ۲ در `schemas.py` |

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
- هنوز کدی برای لایه‌های ۲ تا ۴، امتیازدهی و pipeline وجود ندارد. `schemas.py` هنوز مدل‌های لایه ۲ (`Hotspot`, `PixelForensicsResult`, `Layer2Report`) را ندارد؛ اولین کار قدم ۲ (G1) همین است.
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
| G1 | اسکیمای لایه ۲ در `schemas.py` (`Hotspot`, `PixelForensicsResult`, `Layer2Report`) | ⬜ **بعدی** |
| G2 | `pixel/base.py`: `BasePixelForensicsDetector` (ABC) | ⬜ |
| G3 | `pixel/ela.py`: detector ELA | ⬜ |
| G4 | `pixel/srm.py`: detector SRM | ⬜ |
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

### دستورالعمل دقیق G1 (شروع از اینجا)

**هدف:** فقط افزودن مدل‌های لایه ۲ به `src/fraudguard/schemas.py` و تست‌هایشان در `tests/test_schemas.py`. هیچ کد الگوریتمی یا فایل جدیدی در `src/` ساخته نشود.

1. در `schemas.py` (همگی ارث از `StrictModel`؛ `numpy as np` import شود):
   - `Hotspot`: `bbox: tuple[int, int, int, int]` به ترتیب `(x, y, w, h)` با validator: `x >= 0`, `y >= 0`, `w > 0`, `h > 0`؛ `score: float = Field(ge=0, le=100)`؛ `method: str`.
   - `PixelForensicsResult`: `method: str`؛ `score: float = Field(ge=0, le=100)`؛ `heatmap: np.ndarray = Field(exclude=True)`؛ `model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)`؛ validator برای `heatmap`: دوبعدی (`ndim == 2`), `dtype == np.float32`, `size > 0`, همه مقادیر در `[0, 1]` با تحمل `1e-6`؛ ورودی نامعتبر → `ValidationError`. این مدل بین detector و fusion رد می‌شود؛ `model_dump_json()` باید بدون خطا کار کند و کلید `heatmap` نداشته باشد.
   - `Layer2Report`: `status: LayerStatus = LayerStatus.OK`؛ `heatmap_path: str | None = None`؛ `overlay_path: str | None = None`؛ `hotspots: list[Hotspot] = Field(default_factory=list)`؛ `pixel_risk: float = Field(default=0.0, ge=0, le=100)`؛ `findings: list[Finding] = Field(default_factory=list)`.
   - docstring بالای فایل به‌روز شود (مدل‌های لایه ۰ تا ۲).
2. تست‌ها را به `tests/test_schemas.py` اضافه کن (الگوی موجود، فایل جدید نساز): round-trip `Layer2Report` با hotspot و یافته و سریال JSON؛ رد فیلد اضافه در `Hotspot`/`PixelForensicsResult`/`Layer2Report`؛ `bbox` نامعتبر (`w=0`، `x=-1`)؛ `score` خارج از بازه؛ heatmap با dtype/ndim/مقدار نامعتبر؛ `PixelForensicsResult.model_dump_json()` بدون `heatmap`؛ `heatmap` در `repr` نمایش داده نشود (`repr=False`).
3. اجرای `pytest` و `ruff`، به‌روزرسانی `PROGRESS.md`/`HANDOFF.md`، کامیت `feat: add layer 2 data contracts`.

**معیار پذیرش G1:** همه تست‌های جدید و ۷۱ تست قبلی سبز؛ `ruff` پاک؛ `Layer2Report.model_dump_json()` کار می‌کند.

### G2 — `pixel/base.py` (قرارداد detector)

**هدف:** فقط `src/fraudguard/pixel/__init__.py`، `src/fraudguard/pixel/base.py` و `tests/test_pixel.py`.

1. `pixel/base.py`:
   ```python
   class BasePixelForensicsDetector(ABC):
       name: str
       @abstractmethod
       def analyze(self, rgb: np.ndarray) -> PixelForensicsResult: ...
   ```
2. تست‌ها (`tests/test_pixel.py`): نمونه‌سازی مستقیم ABC → `TypeError`؛ subclass بدون `analyze` → `TypeError`؛ subclass کامل که heatmap معتبر برمی‌گرداند `isinstance(..., BasePixelForensicsDetector)` و خروجی `PixelForensicsResult` می‌دهد.
3. اسناد + کامیت `feat: add pixel forensics detector contract`.

### G3 — `pixel/ela.py`

**هدف:** فقط `src/fraudguard/pixel/ela.py` + تست‌ها در `tests/test_pixel.py`.

- `class ELADetector(BasePixelForensicsDetector): name = "ela"`.
- `analyze(rgb)`:
  1. `rgb` را با Pillow در حافظه (`io.BytesIO`) به JPEG کیفیت ۹۰ ذخیره کن (`Image.fromarray(rgb).save(buf, format="JPEG", quality=90)`) و دوباره به آرایه RGB دیکد کن.
  2. اختلاف مطلق → میانگین کانال‌ها (float32) → ضرب در ۲۰ (تقویت) → `np.clip(..., 0, 255)` → تقسیم بر ۲۵۵ → نقشه پیکسلی در `[0, 1]`.
  3. میانگین بلوک‌های ۱۶×۱۶ (با padding تا مضرب ۱۶، بدون crop اطلاعات) → نقشه درشت؛ سپس `cv2.resize` به `(W, H)` (هم‌ابعاد ورودی) و clip به `[0, 1]`.
  4. `score`: سنجه دُم توزیع نقشه درشت، مثلاً `100 * clip((p99.5 - p50) / (p99.5 + p50 + 1e-6), 0, 1)`؛ در docstring ثبت شود.
- تست‌ها: سالم بودن shape `(H, W)`، `dtype == float32`، بازه `[0, 1]`؛ تصویر با وصله paste‌شده از تصویر دیگر (نیمه راست با بافت/نویز متفاوت) → میانگین heatmap در ناحیه وصله از ناحیه سالم بیشتر و `score` بالاتر از تصویر سالم؛ اجرای دوباره → خروجی یکسان (قطعی)؛ `rgb` نامعتبر → `ValueError`؛ `result.method == "ela"`.
- اسناد + کامیت `feat: add ELA pixel forensics detector`.

### G4 — `pixel/srm.py`

**هدف:** فقط `src/fraudguard/pixel/srm.py` + تست‌ها در `tests/test_pixel.py`.

- `class SRMDetector(BasePixelForensicsDetector): name = "srm"`.
- `analyze(rgb)`: خاکستری float32 (`cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)`)، اعمال ۴ تا ۶ کرنل بالاگذر ۳×۳ و ۵×۵ مرتبه اول (مثلاً `[[-1,2,-1],[-2,4,-2],[-1,2,-1]]`، لپلاسین و کرنل‌های جهت‌دار) با `cv2.filter2D`؛ میانگین قدرمطلق پاسخ‌ها؛ نرمال‌سازی با صدک ۹۹ (clip) به `[0, 1]`؛ `score` با همان منطق دُم توزیع روی بلوک‌های ۱۶×۱۶.
- تست‌ها: shape/dtype/بازه و determinism؛ تصویر دست‌کاری‌شده مصنوعی → `score` بالاتر از سالم؛ `method == "srm"`؛ ورودی نامعتبر → `ValueError`.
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
