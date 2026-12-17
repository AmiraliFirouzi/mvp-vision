# سند تحویل سشن (Handoff)

| | |
|---|---|
| آخرین به‌روزرسانی | 2026-12-17 |
| وضعیت | J1..J3-fix-2 + Phase 1 تا Phase 6 (ADR-029..034) + **گام ۱ تا گام ۱۲ (ADR-035..047) ارتقا** کامل — ۵۵۰ تست سبز (+۱ integration deselected)، `ruff check .` پاک؛ `.env` محلی روی Gemini با مدل `gemini-3.1-flash-lite`؛ ریپوی عمومی `mvp-vision`؛ آرشیو محلی `data/archive.json` پیش از probe گام ۸ پشتیبان‌گیری (`data/archive.backup-20261217.json`) و خالی شد؛ آرتیفکت‌های ارزیابی واقعی در `artifacts/golden_set_artifacts/` (gitignored) |
| قدم بعدی | **گام ۱۳ ارتقا (WIP=1)**: کاهش نوسان یافته‌های بصری مدل واقعی (پلیس/واتساپ/گواهی پزشکی) و تثبیت `DIGIT_TAMPERING`/`NAME_FONT_MISMATCH`/`STAMP` با پاس‌های متمرکز یا کالیبراسیون گزارش واقعی + ارزیابی مجدد `--real`؛ رجیستر کامل در `PROGRESS.md` بخش «رجیستر وضعیت پیشنهادها» |

این سند طوری نوشته شده که یک سشن جدید بدون خواندن تاریخچه گفتگو بتواند ادامه دهد. قبل از هر کاری، `ARCHITECTURE.md` و `PROGRESS.md` را بخوانید.

## ۱. وضعیت دقیق فعلی

- **ریپوی عمومی GitHub:** `https://github.com/AmiraliFirouzi/mvp-vision` (نام نمایشی/README: «MVP Vision»؛ `README.md` فقط دستور اجرا روی سیستم دیگر را دارد). نام داخلی پکیج/ماژول (`fraudguard`)، متن‌های فارسی UI و اسناد فنی همچنان دامنه را نشان می‌دهند؛ برای ناشناس‌سازی کامل کد هم باید در آینده تغییر کند. `tdata/`، `.env`، `logs/` و `artifacts/` کامیت نشده‌اند.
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
  12. کامیت دوازدهم — `feat: add SRM pixel forensics detector` (G4)
  13. کامیت سیزدهم — `feat: add pixel forensics fusion and hotspot extraction` (G5)
  14. کامیت چهاردهم — `feat: add layer 2 pixel forensics pipeline` (G6)
  15. کامیت پانزدهم — `docs: close step 2 and plan step 3` (G7)
  16. کامیت شانزدهم — `feat: add layer 3 data contracts` (H1)
  17. کامیت هفدهم — `feat: add VLM client contract and settings` (H2)
  18. کامیت هجدهم — `feat: add deterministic mock VLM client` (H3)
  19. کامیت نوزدهم — `feat: add OpenAI-compatible VLM client` (H4؛ پس از amend و اصلاح پیام: `5f619a7`)
  20. کامیت بیستم — `feat: add layer 3 VLM analysis` (H5)
  21. کامیت بیست‌ویکم — `docs: record Groq VLM provider configuration` (ثبت آزمایش Groq)
  22. کامیت بیست‌ودوم — `docs: close step 3 and plan step 4` (H6)
  23. `5ebee76` — `feat: add Persian text normalization and parsers` (I1)
  24. `7f42c30` — `feat: add layer 4 and final report contracts` (I2)
  25. `2c119c9` — `feat: add layer 4 math and Jalali date audit` (I3)
  26. `76512e9` — `feat: support Gregorian dates and international money formats` (ADR-020)
  27. `d3b3cdf` — `feat: add adaptive risk scoring` (I4)
  28. `184e1d6` — `feat: add deterministic Persian report composer` (I5)
  29. `46caf8d` — `feat: add end-to-end analysis pipeline` (I6)
  30. `23d8254` — `feat: add Streamlit dashboard shell` (J1)
  31. `09ac7c8` — `feat: add expert analysis tab` (J2)
  32. کامیت سی‌ودوم — `feat: add lab tab, session settings, and dashboard redesign` (J3)
  33. کامیت سی‌وسوم — `fix: load dotenv in dashboard, add logging, and simplify UI` (J3-fix، ADR-027)
  34. کامیت سی‌وچهارم — `fix: harden numeric fraud verdicts and calibrate pixel fusion` (J3-fix-2، ADR-028)
  35. کامیت سی‌وپنجم — `docs: add public README and pending fixes backlog` (README عمومی + `docs/PENDING_FIXES.md` + انتشار روی GitHub با نام `mvp-vision`)
- هویت کامیت موقت است: `OpenCode <opencode@localhost>` (فقط local همین ریپو). برای تغییر: `git config user.name "..."` و `git config user.email "..."` سپس `git commit --amend --reset-author`.
- پکیج `fraudguard` با `src/` layout ساخته و به‌صورت editable در `.venv` نصب شده است.
- `FRAUDGUARD_*` env vars تنظیمات را override می‌کنند (`blur_threshold`, `phash_duplicate_distance`, `archive_path`, `artifacts_dir`, `log_dir`, `max_image_pixels`, `vlm_mock_mode`, `vlm_base_url`, `vlm_api_key`, `vlm_model`, `vlm_timeout_seconds`, `vlm_max_retries`, `vlm_max_tokens`, `weights_base`, `weights_edited`, `weights_stripped`, `risk_threshold_medium`, `risk_threshold_high`, `risk_threshold_critical`, `duplicate_penalty`, `max_invoice_age_days`).
- تست‌ها: **۳۷۸ passed + ۱ deselected** (`test_smoke.py`, `test_app.py`, `test_logs.py`, `test_config.py`, `test_schemas.py`, `test_imaging.py`, `test_archive.py`, `test_layer0_quality.py`, `test_layer1_metadata.py`, `test_pixel.py`, `test_layer2_pixel.py`, `test_vlm.py`, `test_layer3_vlm.py`, `test_persian.py`, `test_layer4_audit.py`, `test_scoring.py`, `test_report.py`, `test_pipeline_e2e.py`)؛ تست واقعی provider با `pytest -m integration -v` هم با Gemini (H4/H6) و هم با Groq (ADR-028) سبز شد. `ruff check .` پاک. J1 سه تست اضافه کرد (تم TOML، وابستگی `streamlit`، و اجرای `app.py` با `AppTest` بدون شبکه). J3-fix (ADR-027): `test_logs.py` ۴ تست (idempotence، redaction سکرت/الگوها/traceback، `read_log_tail`، لاگ خطای لایه بدون درز سکرت) و `test_app.py` ۲۰ تست دارد: helperهای خالص (settings از `.env`/env، نوار حالت، کارت حکم هر ۴ تصمیم، جدول‌ها/آرشیو) + سناریوهای `AppTest` واقعی‌تر بدون شبکه: آپلود با EXIF نشانه Photoshop و کلاینت VLM اسکریپت‌شده با ناسازگاری جمع ردیف → حکم و همه دلایل؛ آپلود دوباره همان تصویر → تشخیص تکراری در آرشیو، افزایش امتیاز و حکم «مشکوک به تقلب»؛ `.env` واقعی با `mock=false` و کلاینت جایگزین بدون شبکه + عدم درز کلید در UI/JSON/لاگ؛ `.env` ناقص → نام دقیق متغیر + traceback در لاگ + بدون آرتیفکت/آرشیو؛ ورودی نامعتبر با لاگ traceback؛ انتخاب نمونه و پاک‌شدن نتیجه؛ تب آزمایشگاه با گزارش تزریقی و آرشیو خراب. J3-fix-2 (ADR-028) تست‌ها را به ۳۷۸ رساند: کف REJECT سه کد تناقض عددی + برچسب دست‌کاری، کالیبراسیون fusion/L2 (آستانه مطلق ۰٫۴۵، حذف SRM-only، سقف ۳، پچ q90 MEDIUM)، نرمال‌سازی مبالغ قالب‌دار L3 بدون ترمیم، `report.json` منطبق و بدون کلید، context بدون شمارش، و رگرسیون scripted شبیه `tdata`. زمان pytest پیش‌فرض در اجرای گرم حدود ۲۵ ثانیه است.
- تست دستی H6 روی تصویر فاکتورمانند ۶۰۰×۸۰۰ با `gemini-4-hydrogen`: `status=ok`، `latency_ms=6797`، دو ردیف استخراج شد (`2×125000=250000` و `1×98000=98000`)، `declared_total=348000`، تاریخ `1405/09/26`، مهر و وضعیت دست‌نویس خوانده شد و روایت فارسی برگشت. این اجرا بخشی از pytest نیست.
- اجرای واقعی ADR-028 روی دو رسید دست‌کاری‌شده در Paint (`tdata/images (1).jpg` و `tdata/images (2).jpg`، خصوصی و gitignored) با Groq `qwen/qwen3.8-27b` و `run_analysis` کامل: L2 هر دو `pixel_risk=0` و بدون هات‌اسپات؛ در تصویر ۲ مبالغ کامادار بدون ترمیم پارس شدند، `L4_TOTAL_MISMATCH` (HIGH) و `L4_DATE_TOO_OLD` ثبت شد و با امتیاز ۲۹٫۷ (سطح medium) به‌خاطر کف حکم `reject` شد (گزارش فارسی «- تصمیم پیشنهادی: رد» و برچسب دست‌کاری)؛ تصویر ۱ با امتیاز ۱۸٫۹ `approve` شد چون VLM قیمت واحد ردیف دست‌کاری‌شده را ۳۱٬۵۰۰٬۰۰۰ خواند و یک ردیف بدون مقدار برگرداند (جمع کل قابل محاسبه نبود) — محدودیت خواندن VLM که در ADR-028 شفاف ثبت شده است. `artifacts/<run_id>/report.json` در هر دو نوشته شد و کلید API در آن/لاگ نیست.
- `.env` محلی (gitignore) اکنون برای Groq تنظیم است: `FRAUDGUARD_VLM_API_KEY` (کلید Groq موجود؛ چاپ نمی‌شود)، `FRAUDGUARD_VLM_BASE_URL=https://api.groq.com/openai/v1`، `FRAUDGUARD_VLM_MODEL=qwen/qwen3.8-27b`، `FRAUDGUARD_VLM_MOCK_MODE=false`، `FRAUDGUARD_VLM_TIMEOUT_SECONDS=30.0`، `FRAUDGUARD_VLM_MAX_RETRIES=1`. بلوک Gemini (کلید ۵۳ کاراکتری) به‌صورت کامنت در همان `.env` نگه داشته شده است. `Settings` فایل `env_file=".env"` را می‌خواند (اولویت env vars سیستم بالاتر از `.env`) و از J3-fix داشبورد هم با `Settings()` همین کار را می‌کند؛ پس خطای قبلی «base_url, api_key and model must be non-empty» وقتی mock خاموش و کلید در `.env` است دیگر رخ نمی‌دهد. تست‌ها برای پیش‌فرض‌ها `Settings(_env_file=None)` می‌سازند و `test_app.py`/`test_smoke.py` با `chdir(tmp_path)` و حذف موقت `FRAUDGUARD_*` از محیط، از `.env` محلی ایزوله‌اند. بدون کلید، تست integration به‌صورت skip رد می‌شود.
- گزینه جایگزین Gemini (در `.env.example` هم نمونه دارد): endpoint سازگار OpenAI `https://generativelanguage.googleapis.com/v1beta/openai/` با مدل `gemini-4-hydrogen`؛ در H4/H6 تست واقعی با آن موفق بود. Groq رایگان فعلی: `qwen/qwen3.8-27b` با JSON mode؛ سقف پلن رایگان ۱۰ RPM / ۱۰۰ RPD / ۸K TPM / ۲۰۰K TPD و هر تصویر ۲۰۴۸ توکن.
- قرارداد داده لایه ۰ تا ۴ در `schemas.py` آماده است (`extra="forbid"`، Enumها، validatorهای `AnalysisRequest`، `Hotspot`، `PixelForensicsResult` با `heatmap` خارج از JSON، `Layer2Report`، `InvoiceItem`، `InvoiceExtraction`، `Layer3Report` با `latency_ms >= 0`، `Layer4Report` با `risk_score ∈ [0,100]`، `AnalysisReport` با `durations_ms` نامنفی و `created_at` UTC-aware). `RiskLevel`: `low|medium|high|critical`؛ `Decision`: `approve|manual_review|reject|refer_inspection`.
- `imaging.py` آماده است: `load_image(source, settings) -> tuple[ImageInfo, np.ndarray]` (فقط JPEG/PNG، سقف پیکسل، اعمال EXIF orientation، خطای `UnreadableImageError`)، `compute_phash(rgb) -> str` با `cv2.dct`، `validate_phash(phash_hex)`، `hamming_distance(a, b)`.
- `archive.py` آماده است: `PhashArchive(path)` با `entries()`، `append(entry)` (نوشتن اتمیک + قفل ماژول)، `find_similar(phash_hex, max_distance)`؛ خطای `ArchiveError` برای فایل خراب.
- در `.venv` نصب شد: `numpy 2.4.6`, `Pillow 13.0.0`, `opencv-python-headless 5.1.0.95`, `openai 3.72.0`, `jdatetime 6.1.1` (به‌همراه `jalali-core 1.0.1`), `streamlit 1.68.0` (به‌همراه وابستگی‌هایش مانند `pandas`/`altair`/`pyarrow`). `pyproject.toml` و `requirements.txt` به‌روزند (`streamlit>=1.40`).
- `persian.py` آماده است (I1 + ADR-020): `normalize_digits` (ارقام فارسی/عربی → ASCII؛ ارقام لاتین دست‌نخورده)، `normalize_text` (+ `ي→ی`, `ك→ک`)، `to_persian_digits`؛ `parse_money(text) -> Decimal | None` (ارقام فارسی/عربی/لاتین، جداکننده‌های `٬ , ،` و فاصله/ZWNJ، ممیز `٫`، واحدها/نمادهای ریال/تومان/تومن/USD/EUR/GBP/JPY/CNY/IRR/IRT/Rial(s)/Toman و `$€£¥`، ورودی خالی/نامعتبر → `None`)؛ `parse_jalali_date(text) -> jdatetime.date | None`؛ `parse_gregorian_date(text) -> datetime.date | None` (سال‌اول با `/`/`-`/`.`)؛ `parse_date(text) -> tuple[datetime.date, "jalali" | "gregorian"] | None` — تشخیص تقویم از بازه سال (جلالی ۱۲۰۰–۱۶۹۹، میلادی ۱۷۰۰–۲۲۰۰) و تبدیل به خط زمانی میلادی؛ فرمت مبهم روز/ماه → `None`؛ `format_money_fa(value, unit="ریال")` و `format_date_fa(value)` برای نمایش فارسی.
- `layers/layer0_quality.py` آماده است: `analyze(rgb, archive, settings, *, doc_id, filename, source="ui") -> Layer0Report` — تاری با واریانس لاپلاسین، pHash، `find_similar` قبل از `append`، یافته‌های `L0_BLURRY` (MEDIUM) و `L0_DUPLICATE_CANDIDATE` (HIGH)، `status=WARNING` در صورت وجود یافته.
- `layers/layer1_metadata.py` آماده است: `analyze(raw: bytes, *, filename: str | None = None) -> Layer1Report` — EXIF (IFD0 + Exif IFD)، XMP (پارس XML با نگاشت namespace)، اسکن باینری نشانه‌های ویرایش/پیام‌رسان، الگوهای نام فایل WhatsApp/Telegram، تشخیص `MetadataState`، ناهنجاری‌های زمانی (`MAX_TIMESTAMP_DELTA=24h`, `MIN_YEAR=2000` ثابت ماژول)، یافته‌های `L1_EDITOR_MARKERS` (HIGH)، `L1_METADATA_STRIPPED_MESSENGER` (LOW)، `L1_METADATA_MISSING` (MEDIUM)، `L1_TIMESTAMP_ANOMALY` (MEDIUM). خطای تصویر نامعتبر → `UnreadableImageError`.
- `pixel/base.py` آماده است: `BasePixelForensicsDetector(ABC)` با `name: str` و `analyze(rgb) -> PixelForensicsResult`؛ به‌علاوه helperهای مشترک `validate_rgb(rgb)`، `block_mean(values, block=BLOCK_SIZE)`، `tail_score(coarse)` و ثابت‌های `BLOCK_SIZE = 16`، `TAIL_SATURATION = 0.5`.
- `pixel/ela.py` آماده است: `ELADetector` با `name = "ela"` — ذخیره مجدد JPEG کیفیت ۹۰ در حافظه، اختلاف مطلق میانگین کانال‌ها ×۲۰ clip به ۲۵۵ و ÷۲۵۵، میانگین بلوک ۱۶×۱۶ و `cv2.resize` به `(W, H)`، امتیاز `tail_score` روی نقشه درشت.
- `pixel/srm.py` آماده است: `SRMDetector` با `name = "srm"` — خاکستری float32، پنج کرنل بالاگذر ۳×۳ و ۵×۵ با `cv2.filter2D`، میانگین قدرمطلق پاسخ‌ها، نرمال‌سازی با صدک ۹۹ به `[0, 1]` (p99 صفر → نقشه صفر)، امتیاز `tail_score` روی میانگین بلوک ۱۶×۱۶.
- `pixel/fusion.py` آماده است (کالیبره‌شده در ADR-028): `fuse(ela, srm) -> tuple[np.ndarray, list[Hotspot], float]` — `heat = clip(0.6·ELA + 0.4·SRM, 0, 1)`، آستانه مطلق `_ABSOLUTE_THRESHOLD = 0.45` (بدون صدک نسبی)، `cv2.connectedComponentsWithStats`، حذف مؤلفه‌های کوچک‌تر از `max(64, 0.0005·H·W)` و hotspotهای با `score < 40` (`_MIN_HOTSPOT_SCORE`)، `score = 100·min(1, mean(heat[bbox]))`، `method` برابر `"fusion"` اگر میانگین ELA و SRM در bbox هر دو ≥ ۰٫۵ وگرنه `"ela"`/`"srm"` (بیشتر)، NMS با `IoU > 0.3` و حداکثر ۳ hotspot (`MAX_HOTSPOTS`)، `pixel_risk = 100·clip(0.5·(top score/100) + 0.5·mean(heat), 0, 1)` (بدون hotspot = ۰؛ عدم تطابق shape → `ValueError`). قله صرفاً SRM هرگز به آستانه ۰٫۴۵ نمی‌رسد.
- `config.py`: `artifacts_dir: Path = Path("artifacts")` (override با `FRAUDGUARD_ARTIFACTS_DIR`)، `log_dir: Path = Path("logs")` (`FRAUDGUARD_LOG_DIR`)، تابع `missing_vlm_fields(*, base_url, api_key, model) -> list[str]` که نام env varهای خالی VLM را برمی‌گرداند؛ تنظیمات VLM: `vlm_mock_mode: bool = True`، `vlm_base_url: str = ""`، `vlm_api_key: str | None = None`، `vlm_model: str = ""`، `vlm_timeout_seconds: float = 30.0`، `vlm_max_retries: int = 1` (همه با `FRAUDGUARD_VLM_*`)؛ تنظیمات امتیازدهی: `weights_base` (`l1 .20, l2 .25, l3 .20, l4 .35`)، `weights_edited` (`.22/.22/.20/.36`)، `weights_stripped` (`.06/.32/.26/.36`) و `risk_threshold_medium=25`، `risk_threshold_high=50`، `risk_threshold_critical=75`، `duplicate_penalty=12`، `max_invoice_age_days=730` (dictها با env JSON مثل `FRAUDGUARD_WEIGHTS_BASE='{"l1":0.1,...}'` override می‌شوند).
- `vlm/base.py` آماده است: `VLMError(RuntimeError)`؛ `VLMClient(ABC)` با `model: str`، `is_mock: bool = False` و متد انتزاعی keyword-only `complete(*, image_bytes: bytes, mime_type: str, system_prompt: str, user_prompt: str) -> str` (خروجی رشته خام مدل که قرار است JSON باشد؛ پارس/اعتبارسنجی/ترمیم در لایه ۳ است). `vlm/__init__.py` فقط docstring دارد.
- `vlm/mock.py` آماده است: `MockVLMClient(model="mock-vlm", sidecar_dir: Path | None = None)` با `is_mock = True` — `digest = sha256(image_bytes)`؛ اگر `sidecar_dir/{digest}.mock.json` وجود داشته باشد متن همان برگردانده می‌شود (خطای خواندن → `VLMError`)؛ وگرنه payload قطعی با `random.Random(int(digest[:16], 16))` شامل `extraction` (فروشنده/شماره/تاریخ `YYYY/MM/DD`/۱ تا ۴ ردیف با `line_total = quantity * unit_price` و `declared_total = sum(line_total)` به `Decimal` و رشته با ۲ رقم اعشار/مهر/دست‌نویس) و `narrative_fa` فارسی بدون رقم تولید و با `json.dumps(ensure_ascii=False)` برگردانده می‌شود.
- `vlm/openai_compatible.py` آماده است: `OpenAICompatibleVLMClient(*, base_url, api_key, model, timeout=30.0, max_retries=1, client=None)` با `is_mock = False` — پارامترهای خالی/فاصله → `ValueError("VLM configuration incomplete; missing: <FRAUDGUARD_VLM_...>")` با فهرست دقیق متغیرهای غایب و بدون افشای کلید؛ اگر `client` نباشد `OpenAI(base_url=..., api_key=..., timeout=..., max_retries=...)` ساخته می‌شود؛ `complete()` پیام system و پیام user شامل متن + `image_url` با `data:{mime_type};base64,...` می‌فرستد و `chat.completions.create(model=..., messages=..., response_format={"type": "json_object"}, temperature=0)` را صدا می‌زند؛ `content=None` یا هر خطای SDK → `VLMError`. وابستگی `openai 3.72.0` نصب و در `pyproject.toml`/`requirements.txt` ثبت شده (`openai>=1.0`). تست integration با marker `integration` در H4 و H6 با کلید واقعی Gemini سبز شد؛ `.env` محلی روی Gemini (`https://generativelanguage.googleapis.com/v1beta/openai/`، `gemini-4-hydrogen`) است و بدون کلید skip می‌شود. `addopts` پیش‌فرض `-m 'not integration'` است تا `pytest` معمولی هرگز شبکه نزند.
- `layers/layer3_vlm.py` آماده است: `SYSTEM_PROMPT` فارسی (نقش بازرس، طرح JSON با `extraction`/`narrative_fa`، ممنوعیت صریح جمع/ضرب/تفریق/تقسیم/محاسبه و تأکید بر خواندن فقط `declared_total` چاپ‌شده، فیلدهای عددی با ارقام انگلیسی و بدون جداکننده هزارگان)؛ `analyze(image_bytes, *, client, context=None, mime_type="image/jpeg") -> Layer3Report` — `image_bytes` خالی → `ValueError`؛ prompt کاربر شامل «خلاصه شواهد لایه‌های ۰ و ۲» وقتی `context` داده شود؛ حذف code fence اختیاری (` ```json ... ``` `)، `json.loads`؛ نرمال‌سازی `_normalize_money_payload` پیش از اعتبارسنجی (ADR-028): `declared_total` و `quantity`/`unit_price`/`line_total` هر ردیف رشته‌ای با `parse_money` به `Decimal` (رشته خالی → `None`؛ نامعتبر دست‌نخورده برای فعال‌کردن ترمیم)؛ سپس اعتبارسنجی با مدل خصوصی `_VLMResponse(StrictModel)` (`extraction: InvoiceExtraction`، `narrative_fa: str`)؛ در خطای JSON/اعتبارسنجی (`ValueError`) حداکثر یک درخواست ترمیم با prompt + خلاصه خطا + پاسخ قبلی؛ خطای `VLMError` بدون ترمیم؛ خروجی موفق `status=OK` با extraction/narrative، خروجی ناموفق `status=ERROR` با `extraction=None`/`narrative_fa=None`، در هر دو `model`/`mock` کلاینت و `latency_ms = max(0, round((monotonic) * 1000))` و `findings=[]`.
- (ADR-047 / گام ۱۲ ارتقا) `layers/layer3_vlm.py`: پاس مستقل خط ارقام `_digit_script_finding(image_bytes, *, client, mime_type, trace)` با `_SCRIPT_SYSTEM_PROMPT`/`_SCRIPT_CHECK_PROMPT` و `_ScriptCheckResponse(national_id_raw, invoice_number, issue_date_raw)`؛ یک فراخوانی VLM با trace `digit_scripts`، تشخیص قطعی با `detect_digit_scripts` روی رشته‌های خام، و در صورت >۱ خط یافته `L3_NUMERAL_SCRIPT_INCONSISTENCY` HIGH (`evidence.source="digit_script_pass"`, `field_scripts`, `fields`, `scripts`)؛ `extraction` بازنویسی نمی‌شود؛ خطای VLM/JSON نرم است. `analyze(..., script_check=False)` پاس را فقط با فعال‌بودن، وجود ≥۲ فیلد خام و نبود یافته `L3_NUMERAL_SCRIPT_INCONSISTENCY` اجرا می‌کند. `Settings.vlm_script_check: bool = True` (env `FRAUDGUARD_VLM_SCRIPT_CHECK`، `.env.example`) و `pipeline` مقدار `script_check=settings.vlm_script_check` را پاس می‌دهد. همچنین `_extraction_issues` کد `PAYABLE_COPIED_INTO_PATIENT_COPAY` را وقتی `patient_copay == payable_total`، `insurance_share>0`، `subtotal` موجود و `insurance+patient > subtotal` باشد برمی‌گرداند؛ `SYSTEM_PROMPT` و `_build_quality_repair_prompt` صریحاً از کپی `payable_total` در `patient_copay` و لزوم `null` در نبود ردیف سهم بیمار می‌گویند. تست‌ها: `test_layer3_vlm.py` (۹ تست جدید)، `test_config.py` (پیش‌فرض/env `vlm_script_check`)، `test_pipeline_e2e.py` (`_settings` پیش‌فرض `vlm_script_check=False` + تست `_QueueClient` برای trace `main`/`digit_scripts` و یافته). Probe واقعی: `Copy` → یافته `L3_NUMERAL_SCRIPT_INCONSISTENCY` (و در آن اجرا `L4_NUMERAL_SCRIPT_MISMATCH`) با `reject/medium/49.2`؛ نمونه ۰۱ → `approve/low/0.0` با `patient_copay=None`؛ ارزیاب واقعی پس از گام ۱۲ → `5/8 passed`, `flagged_precision=1.0`, `flagged_recall=1.0` (strict failها فقط نوسان بصری مدل: پلیس/واتساپ/گواهی).
- (ADR-046 / گام ۱۱ ارتقا) `scripts/evaluate_golden_set.py`: `evaluate_golden_set(..., mode="mock"|"real", settings=None, artifacts_dir=None)`؛ در `mode="real"` از `Settings()` (یا `settings` تزریقی) با `vlm_mock_mode=False`، `client=None` (پایپ‌لاین کلاینت واقعی می‌سازد)، `artifacts_dir` ماندگار `<artifacts>/<case_id>` و `archive_path` موقت ایزوله استفاده می‌کند؛ `register_secret` و ماسک خطای runner با `redact_secrets` (`runner_error: ...`)؛ خلاصه شامل `model` و هر case شامل `artifacts_dir`؛ CLI با `--real`، `--model` (override)، `--artifacts` (پیش‌فرض `<output dir>/golden_set_artifacts`) و اعتبارسنجی `missing_vlm_fields` بدون چاپ کلید؛ خروجی پیش‌فرض mock `artifacts/golden_set_results.json` و برای اجرای واقعی `artifacts/golden_set_real_results.json`؛ خروج ۰ فقط وقتی `passed == total`. تست‌ها: `test_golden_set.py` (۲ تست جدید real-mode با runner جعلی: تنظیمات واقعی/`client=None`/آرتیفکت ماندگار/آرشیو ایزوله و ماسک خطای runner). خط پایه واقعی `gemini-3.1-flash-lite` روی ۸ نمونه: `5/8 passed`، `flagged_precision=0.8571`، `flagged_recall=1.0`؛ شکاف‌ها: کپی `payable_total` در `patient_copay` (نمونه ۰۱ → `L4_TOTAL_MISMATCH`)، خوانده‌نشدن `payable_total` پوشانده‌شده در نمونه ۰۳ (رفتار محافظه‌کارانه مدل، `manual_review`)، و نبود یافته بصری `DIGIT_TAMPERING` در نمونه ۰۷ (هرچند L4 تناقض جمع را گرفت). آرتیفکت‌های واقعی (شامل `vlm_raw.json`) در `artifacts/golden_set_artifacts/` gitignored/خصوصی‌اند.
- (ADR-045 / گام ۱۰ ارتقا) `layers/layer1_metadata.py`: `_EDITOR_MARKERS` شامل `"Paint.NET"` (تگ `Software=Paint.NET v...` در EXIF و `tEXtSoftware Paint.NET...` در PNG) و `"com.microsoft.invismark.1"` (مانیفست C2PA/چانک `caBX` تصاویر AI در Paint جدید ویندوز ۱۱) شد؛ MS Paint کلاسیک نشانه متادیتایی اختصاصی ندارد و عمومی‌ها (`Paint`/`MS Paint`/`Paint 3D`) اضافه نشدند؛ خروجی آن همان `stripped_unknown`/`L1_METADATA_MISSING` است. `scripts/make_demo_samples.py`: دو نمونه جدید `07_whatsapp_pharmacy_digit_tamper.jpg` (`_sample_whatsapp_digit_tamper`: بدون EXIF + بایت `WhatsApp`، ناسازگاری payable 250k در برابر فرمول 200k، `DIGIT_TAMPERING` high؛ انتظار `reject/medium/47.4` با `L3_DIGIT_TAMPERING` + `L4_TOTAL_MISMATCH` + `L1_METADATA_STRIPPED_MESSENGER`) و `08_medical_certificate_font_mismatch.jpg` (`_sample_medical_certificate_font_mismatch`: گواهی پزشکی غیرمالی با EXIF سالم و `NAME_FONT_MISMATCH` high؛ انتظار `reject/low/15.0` با `L3_NAME_FONT_MISMATCH` + `L4_NON_FINANCIAL_DOCUMENT`)؛ اکنون ۸ نمونه + ۸ سایدکار. `scripts/evaluate_golden_set.py`: `GOLDEN_CASES` به ۸ مورد گسترش یافت (`whatsapp_pharmacy_digit_tamper`, `medical_certificate_name_font_mismatch`)؛ خروجی CLI `8/8 passed` با `flagged_precision=flagged_recall=1.0` و `by_document_type` شامل `medical_certificate`. تست‌ها: `test_layer1_metadata.py` (۳ تست جدید Paint.NET/EXIF، Paint.NET/PNG، invismark)، `test_demo_samples.py` (۸ نمونه/۸ سایدکار + ۲ تست جدید)، `test_golden_set.py` (۸ مورد و متریک‌های به‌روز). probe واقعی Gemini: `07` → `reject/medium/39.6` با `L4_TOTAL_MISMATCH` + `L3_PRICE_UNREALISTIC` + `L1_METADATA_STRIPPED_MESSENGER`؛ `08` → `reject/low/15.0` با `L3_STAMP_SIGNATURE_SUSPICIOUS` + `L3_NAME_FONT_MISMATCH` + `L4_NON_FINANCIAL_DOCUMENT`.
- (ADR-044 / گام ۹ ارتقا) `scripts/make_demo_samples.py`: دو نمونه جدید `05_english_general_invoice_clean.jpg` (`_sample_english_general_invoice_clean`: فاکتور عمومی انگلیسی سالم، تاریخ میلادی `2026-12-10`، کد ملی معتبر، پرداخت چندجزئی `700,000/300,000/400,000/60,000` و `payable=760,000`، انتظار `approve/0`) و `06_english_invoice_roles_swapped.jpg` (`_sample_english_invoice_roles_swapped`: برچسب‌های جابه‌جای `insurance_share=300,000`/`patient_copay=700,000` نسبت به معادله پرداخت، انتظار `manual_review/low/24.75` با `L3_AMOUNT_DISAGREEMENT` + `L4_PAYMENT_ROLE_SWAP_SUSPECTED` و بدون `L4_TOTAL_MISMATCH`)؛ اکنون ۶ نمونه + ۶ سایدکار `{sha256}.mock.json` در `samples/` (چهار نمونه قبلی بایت‌به‌بایت دست‌نخورده). `scripts/evaluate_golden_set.py` (جدید): `GOLDEN_CASES` شش‌موردی و `evaluate_golden_set(samples_dir=DEFAULT_SAMPLES_DIR, *, cases=None, today=date(2026,12,17), runner=run_analysis)` با `MockVLMClient(sidecar_dir)` و آرتیفکت/آرشیو موقت ایزوله برای هر مورد؛ خلاصه JSON شامل `total/passed/pass_rate/flagged_precision/flagged_recall/by_document_type/cases` (`flagged` = تصمیم غیر `approve`؛ precision/recall در مخرج صفر `null`)؛ CLI با `--samples/--output/--today` (خروجی پیش‌فرض `artifacts/golden_set_results.json`، gitignored) و کد خروج ۱ در صورت شکست. تست‌ها: `tests/test_golden_set.py` (۲ تست: CLI ۶/۶ پاس + متریک‌ها/نقش جابه‌جا؛ مورد انتظار غلط → failures و متریک‌های ناقص) و `tests/test_demo_samples.py` (۶ نمونه/۶ سایدکار + ۲ تست جدید انگلیسی). probe واقعی Gemini: `05` → `approve/low/9.0` با نقش‌های درست و فقط `L3_ALIGNMENT_ANOMALY` medium؛ `06` → `manual_review/medium/30.75` با `L3_AMOUNT_DISAGREEMENT` + `L4_PAYMENT_ROLE_SWAP_SUSPECTED` + `L3_STAMP_SIGNATURE_SUSPICIOUS` high و بدون `L4_TOTAL_MISMATCH`.
- (ADR-043 / گام ۸ ارتقا) `layers/layer3_vlm.py`: `_within_doc_tolerance` (تلورانس `max(100, 0.5%)`)، `_payment_roles_appear_swapped(extraction)` (فقط وقتی تخصیص فعلی `insurance_share`/`patient_copay` معادله‌های وابسته به نقش را نقض و جابه‌جایی آن‌ها را برقرار کند)؛ `_extraction_issues` کد `PAYMENT_ROLE_SWAP_SUSPECTED` را با متن بازخوانی برچسب‌ها اضافه می‌کند؛ `_build_quality_repair_prompt` قاعده خواندن نقش‌ها از روی برچسب و عدم جابه‌جایی را دارد. `layers/layer4_audit.py`: `_payment_role_swap_resolves(extraction, payable)` و `_payment_role_swap_finding(extraction, payable)`؛ در معادله قابل پرداخت (با `subtotal` یا شاخه split-only بدون subtotal) اگر معادله با نقش‌های فعلی برقرار نباشد ولی با جابه‌جایی برقرار شود، به‌جای `L4_TOTAL_MISMATCH` HIGH یافته `L4_PAYMENT_ROLE_SWAP_SUSPECTED` MEDIUM صادر می‌شود و `math_ok` False نمی‌شود؛ `extraction` هرگز بازنویسی نمی‌شود (evidence شامل مقادیر فعلی و swapped). اگر جابه‌جایی هم جواب ندهد، `L4_TOTAL_MISMATCH` HIGH مثل قبل می‌ماند. `scoring.py`: `L4_PAYMENT_ROLE_SWAP_SUSPECTED` در `_REVIEW_FLOOR_CODES` (کف `MANUAL_REVIEW`). تست‌ها: `test_layer3_vlm.py` (۳ تست: ترمیم موفق با یک بازخوانی + متن prompt، نقش درست بدون ترمیم، جابه‌جایی حل‌نشده بدون تصحیح پنهان)، `test_layer4_audit.py` (۳ تست: ابهام با subtotal، شاخه بدون subtotal، جابه‌جایی حل‌نشده → `L4_TOTAL_MISMATCH`)، `test_scoring.py` (کف `MANUAL_REVIEW`). probe واقعی Gemini روی `Copy`: بازخوانی مدل را قانع نکرد ولی خروجی `math_ok=True`، `L4_PAYMENT_ROLE_SWAP_SUSPECTED` MEDIUM، `decision=manual_review`/`medium`/`38.4` شد (قبلاً `reject/high/49.2`). پاک‌سازی محلی: `data/archive.json` (۹ ردیف) پس از پشتیبان‌گیری به `data/archive.backup-20261217.json` خالی شد (هر دو gitignored؛ الگوی `data/archive.backup-*.json` به `.gitignore` اضافه شد).
- (ADR-042 / گام ۷ ارتقا) `layers/layer3_vlm.py` (`trace` اختیاری در `analyze` + `_trace_call`) و `layers/typography.py` (`trace` در `inspect_identity_typography`) هر فراخوانی VLM را با stage (`main`/`repair`/`quality_repair`/`typography_locator`/`typography_comparator`)، model/mock و `response_text` یا `error` ثبت می‌کنند. `pipeline.py`: `_sanitize_vlm_trace` همه رشته‌ها را با `redact_secrets` ماسک و `_write_vlm_raw_artifact` فایل `artifacts/<run_id>/vlm_raw.json` را با `run_id/created_at/model/mock/latency_ms/calls` می‌نویسد (خطای نوشتن soft؛ لاگ مسیر/تعداد فراخوانی؛ بدون کلید API). `scripts/compare_vlm_models.py` (جدید): `compare_models(...)` هر جفت (مدل، تصویر) را با `Settings(vlm_mock_mode=False)` و آرشیو موقت ایزوله اجرا و خلاصه sanitized (decision/risk/findings/latency/vlm_raw_path/error) برمی‌گرداند؛ CLI با `--images/--models/--output/--no-typography/--today` و خروجی `<output>/comparison.json`. تست‌ها: `test_layer3_vlm.py` (trace)، `test_typography.py` (trace)، `test_pipeline_e2e.py` (ساخت و ماسک‌سازی `vlm_raw.json` و ثبت خطای ماسک‌شده)، `tests/test_compare_models.py` (آفلاین با runner جعلی، ایزوله‌بودن آرشیو، عدم درز کلید).
- (ADR-041 / گام ۶ ارتقا) `schemas.py`: `ArchiveEntry` فیلد اختیاری `claim_id: str | None = None` دارد (سازگار با آرشیو قدیمی). `archive.py`: `find_similar(phash_hex, max_distance, *, exclude_claim_id=None)` رکوردهای همان claim را نادیده می‌گیرد. `layers/layer0_quality.py`: `analyze(..., claim_id=None, record=True)` جست‌وجو با `exclude_claim_id=claim_id` و ثبت رکورد با claim_id؛ `record=False` اجازه می‌دهد pipeline فقط پس از موفقیت آرشیو کند. `pipeline.py`: `_record_archive_entry(archive, *, doc_id, phash_hex, filename, claim_id)` در صورت وجود رکورد هم‌phash و هم‌claim_id ردیف جدید نمی‌نویسد؛ `run_analysis` فقط وقتی `layer0 != ERROR`، `layer3.status == OK` و extraction موجود و `layer4 != ERROR` باشد آرشیو را به‌روزرسانی می‌کند؛ تحلیل ناموفق آرشیو نمی‌شود. UI فیلد claim_id ندارد؛ آپلود مجدد بدون claim_id همچنان کاندید تکراری/پنالتی می‌گیرد ولی آرشیو انباشته نمی‌شود.
- (ADR-039/040 / گام ۵ ارتقا) `schemas.py`: `InvoiceExtraction` دو فیلد عمومی `patient_copay` و `non_covered_total` (پیش‌فرض None) دارد و docstring نقش‌های عمومی پرداخت را توضیح می‌دهد. `layers/layer4_audit.py`: `_AGGREGATE_MONEY_FIELDS` شامل این دو؛ بررسی تجزیه `subtotal ≈ insurance_share + patient_copay + non_covered_total` (یا با کسر discount) وقتی حداقل دو جزء موجود باشد → در نقض `L4_TOTAL_MISMATCH` با `source="extraction.subtotal_split"`؛ بررسی payable با کاندیدهای `subtotal - discount + tax - insurance`، `subtotal - discount + tax`، `subtotal + tax` و در صورت وجود اجزای split: `patient_copay + non_covered_total + tax` (پذیرش هر کاندید در تلورانس `max(100, 0.5%)`)؛ در نبود subtotal و وجود اجزای split، بررسی `payable ≈ patient_copay + non_covered_total + tax`. `layers/layer3_vlm.py`: prompt نقش‌محور عمومی برای نگاشت ستون‌ها/جمع‌بندی‌های سطح سند (بدون وابستگی به نام سند/ستون؛ مثال داروخانه فقط نمونه) و نرمال‌سازی `patient_copay`/`non_covered_total` با `parse_money`؛ `vlm/mock.py` کلیدهای جدید None. تست‌ها: ۵ تست پارامتری پرداخت چندجزئی سالم برای `general_invoice`/`auto_repair`/`hospital_bill`/`medical_prescription`/`unknown`، دست‌کاری payable/subtotal، نبود subtotal و تست‌های schema/prompt/normalization. probe واقعی Gemini روی `Copy`: subtotal/tax/non_covered/payable درست، اما `insurance_share` و `patient_copay` توسط مدل جابه‌جا شدند و L4 با `L4_TOTAL_MISMATCH` HIGH رد کرد (ردیف ۲۵ رجیستر برای بهبود نقش‌خوانی مدل).
- (ADR-038 / گام ۴ ارتقا) `layers/layer3_vlm.py`: `SYSTEM_PROMPT` قرارداد ستون‌ها (quantity نه شماره ردیف؛ unit_price/line_total فقط از ستون صریح؛ سهم بیمه/بیمار از ستون مبلغ بیمه‌ای/غیر بیمه‌ای؛ قاعده null به‌جای 0؛ در نبود ستون قیمت واحد/جمع ردیف آن‌ها null باشند) را دارد. `_extraction_issues(extraction)` الگوهای `SEQUENTIAL_QUANTITIES`، `ZERO_PRICE_OR_TOTAL` و `SHARE_COPIED_INTO_LINE_TOTAL` را برمی‌گرداند؛ `analyze` در صورت وجود این الگوها یک‌بار با `_build_quality_repair_prompt` بازخوانی می‌کند (اگر پاسخ ترمیم معتبر و تعداد مشکلات ≤ قبل باشد جایگزین می‌شود؛ وگرنه پاسخ معتبر قبلی حفظ می‌شود) و برای مشکلات باقی‌مانده یافته `L3_AMOUNT_DISAGREEMENT` (MEDIUM) با `evidence["issues"]` می‌سازد. `scoring.py` وجود `L3_AMOUNT_DISAGREEMENT` را کف `MANUAL_REVIEW` می‌کند. probe واقعی Gemini روی `Copy` نشان داد `unit_price/line_total` همه null، سهم‌ها درست، `issues=[]` و ۱۴ یافته کاذب line/non-positive حذف شد؛ تنها شکاف باقی‌مانده فرمول سه‌جزئی داروخانه (گام ۵) است.
- (ADR-037 / گام ۳ ارتقا) `layers/typography.py` (ماژول جدید): `segment_text_lines(rgb, max_lines=24)` خطوط متن را با حذف خطوط جدول عمودی/افقی و پیش‌نمایش سطری برش می‌دهد؛ `build_line_contact_sheet` شیت PNG با برچسب `L1..Ln` می‌سازد؛ `LOCATOR_PROMPT`/`_LocatorResponse` شماره خط مقدار نام و خط مرجع را می‌گیرد؛ `build_pair_image` دو کراپ را با مقیاس مشترک کنار هم می‌گذارد؛ `COMPARATOR_PROMPT`/`_ComparisonResponse` تفاوت فونت/اندازه/ضخامت را می‌سنجد و `inspect_identity_typography(image_bytes, client)` در صورت تفاوت با اطمینان ≥۰٫۵ یافته `L3_NAME_FONT_MISMATCH` (HIGH اگر ≥۰٫۶ وگرنه MEDIUM) با evidence `source="typography_pass"`/خطوط/difference/confidence می‌سازد؛ همه خطاها نرم و `[]` برمی‌گردند. `layer3_vlm.analyze(..., typography_check=False)` این پاس را وقتی `holder_name` موجود و یافته تکراری نباشد اجرا می‌کند و `latency_ms` کل لایه ۳ را شامل می‌شود؛ `pipeline` مقدار `Settings.vlm_typography_check` (پیش‌فرض `True`، env `FRAUDGUARD_VLM_TYPOGRAPHY_CHECK`) را پاس می‌دهد. تست‌های `tests/test_typography.py` (۱۱ تست) و `test_config.py` اضافه شدند. نتایج واقعی Gemini و محدودیت بلاک‌شده تفاوت‌های ظریف فونت در ADR-037 و رجیستر وضعیت `PROGRESS.md` ثبت شده است.
- (ADR-036 / گام ۲ ارتقا) `schemas.py`: `VisualAnomaly` دو کد جدید `NAME_FONT_MISMATCH` و `NUMERAL_SCRIPT_INCONSISTENCY` دارد. `layers/layer3_vlm.py`: چک‌لیست بصری `SYSTEM_PROMPT` شامل ناهمگونی فونت نام/نام بیمه‌شده/کد ملی (کد `NAME_FONT_MISMATCH` HIGH) و یکدستی خط ارقام در **کل سند** شامل مبالغ/تعدادها (کد `NUMERAL_SCRIPT_INCONSISTENCY` HIGH با `location_hint`)؛ هر دو به یافته‌های `L3_NAME_FONT_MISMATCH`/`L3_NUMERAL_SCRIPT_INCONSISTENCY` تبدیل می‌شوند. `scoring.py`: `_L3_TAMPERING_CODES` هر ۵ کد HIGH از جمله `L3_FONT_MISMATCH` را کف `MANUAL_REVIEW` می‌کند و دو کد جدید در `_NON_FINANCIAL_FORGERY_CODES` هستند. تست scripted مطابق تصویر واقعی (نام + کد ملی فارسی + دو anomaly بصری high + جمع برابر → `MANUAL_REVIEW`، عدم `approve`) و probe واقعی Gemini روی نمونه‌های ۰۱ و ۰۳ موفق بود؛ جزئیات در ADR-036.
- (ADR-035 / گام ۱ ارتقا) `schemas.py`: `InvoiceExtraction` فیلدهای `holder_name` و `national_id_raw` (خام، بدون تبدیل ارقام) دارد. `persian.py`: `detect_digit_scripts(text)` مجموعه خطوط ارقام `persian`/`arabic`/`latin` را برمی‌گرداند. `layers/layer4_audit.py`: `is_valid_iranian_national_id(code)` قالب ۱۰ رقمی/رقم کنترل را چک می‌کند و `_identity_findings(extraction)` برای همه انواع سند یافته‌های `L4_NUMERAL_SCRIPT_MISMATCH` (HIGH، ناهمگونی خط ارقام بین/داخل فیلدهای خام `national_id_raw`/`invoice_number`/`issue_date_raw`) و `L4_NATIONAL_ID_INVALID` (MEDIUM) را می‌سازد. `scoring.py`: هر دو کد در `_REVIEW_FLOOR_CODES` هستند (کف `MANUAL_REVIEW`). `layers/layer3_vlm.py`: prompt فیلدهای جدید و قاعده «ثبت عین ارقام خام» را دارد؛ `vlm/mock.py` کلیدهای جدید را `None` تولید می‌کند. `.env` محلی (gitignored، بدون افشای کلید) به Gemini با مدل `gemini-3.1-flash-lite` سوئیچ شد؛ تست `pytest -m integration -v` پاس شد و probe واقعی روی `samples/01_pharmacy_clean.jpg` (`layer3 ok`، `latency_ms=2312`، `approve/0`) موفق بود. مستندات کامل در ADR-035.
- (ADR-034 / J4+J6) `scripts/make_demo_samples.py` چهار نمونه بازتولیدپذیر + چهار sidecar در `samples/` می‌سازد: `01_pharmacy_clean.jpg` (→ `approve`، risk 0)، `02_auto_repair_edited_exif.jpg` (→ `reject`، Photoshop + `L4_LINE_TOTAL_MISMATCH`)، `03_hospital_paint_erased.jpg` (→ `reject`، `L2 erasure` + `L3_WHITE_OUT_ERASE` + `L4_TOTAL_MISMATCH`)، `04_police_report.jpg` (→ `manual_review`، `L4_NON_FINANCIAL_DOCUMENT`). sidecar با `MockVLMClient(sidecar_dir=Path("samples"))` مصرف می‌شود (در تست `tests/test_demo_samples.py`). در `pixel/inpaint.py` کرنل median پس‌زمینه به ۵۱×۵۱ رسید تا وصله‌های بزرگ‌تر از نصف پنجره ۳۱×۳۱ هم درست سنجیده شوند.
- (ADR-033) `layers/layer1_metadata.py` بررسی thumbnail داخل EXIF IFD1 را دارد: `_thumbnail_mismatch(raw)` با `THUMBNAIL_MISMATCH_DISTANCE = 12` pHash تصویر اصلی و thumbnail را مقایسه و در صورت فاصله همینگ > ۱۲ یافته `L1_THUMBNAIL_MISMATCH` (HIGH، `layer=1`، evidence شامل `hamming_distance`/`main_phash`/`thumbnail_phash`) صادر می‌کند؛ نبود/خرابی thumbnail نادیده گرفته می‌شود و `metadata_state` تغییر نمی‌کند. `app.py` expander اختیاری «تطبیق با ادعای ثبت‌شده کاربر (اختیاری)» با `claim_total_input` و `claim_date_input` دارد؛ `parse_claim_total`/`normalize_claim_date`/`build_request` مقادیر را به `AnalysisRequest` می‌رسانند و خالی بودن آن‌ها رفتار قبلی را حفظ می‌کند.
- (ADR-032) `pixel/inpaint.py` کلاس `DocumentErasureDetector` (`name="erasure"`) را دارد: واریانس محلی ۷×۷، گیت میانه واریانس `< 0.15` (سند دیجیتال → نقشه صفر)، `flat_mask = variance < 0.05`، پس‌زمینه با `medianBlur` ۳۱×۳۱ هر کانال، اختلاف رنگی `/24` → نقشه `[0,1]`. `pixel/fusion.py`: `fuse(ela, srm, erasure=None)`؛ با erasure `heat = max(0.6·ela + 0.4·srm, 0.85·erasure)` و بدون آن فرمول قبلی؛ آستانه مطلق `0.40` با مقایسه سخت‌گیرانه `> 0.40 + 1e-6`، فیلتر نسبت ابعاد `> 10`، حداقل مساحت/امتیاز/NMS/سقف ۳ حفظ شد؛ `method="erasure"` اگر سیگنال erasure غالب و میانگین آن `>= 0.5`. `layer2_pixel.py` پیش‌فرض هر سه detector را اجرا می‌کند (`erasure` برای detectorهای تزریقی اختیاری است).
- (ADR-029/030/031) `scoring.py` کف `manual_review` را برای `layer3=error`، `layer4` خطا/ردشده، `math_ok/date_valid=False`، کدهای `L4_EXTRACTION_INCOMPLETE`/`L4_UNVERIFIABLE_DOCUMENT`/`L4_NON_FINANCIAL_DOCUMENT` و یافته HIGH `L3_DIGIT_TAMPERING`/`L3_WHITE_OUT_ERASE` دارد (بدون پایین‌آوردن `reject`/`refer_inspection`؛ سند غیرمالی + یافته HIGH جعل → `reject`). یافته‌های L3 اکنون در امتیاز وزنی اثر مستقیم دارند. `layer3_vlm.py` مدل `VisualAnomaly` را به `Finding` با کد `L3_<CODE>` تبدیل می‌کند، prompt ضدِ تصحیح خودکار و فهرست بازرسی بصری دارد و `pipeline._build_layer3_context(layer0, layer1, layer2, image_size=...)` خلاصه L0+L1 (متادیتا/EXIF/نشانه ویرایش/پیام‌رسان/ناهنجاری زمانی) و L2 (`pixel_risk` + موقعیت تقریبی hotspotها) را می‌فرستد. `Settings` حالا `vlm_max_tokens=2048` و `vlm_timeout_seconds=60.0` دارد و `OpenAICompatibleVLMClient` آرگومان `max_tokens` را به SDK می‌فرستد؛ `.env.example` نمونه Gemini با `gemini-2.5-flash` را نشان می‌دهد. `layer4_audit.py` فیلدهای مالی چندسطحی (`subtotal`/`discount`/`tax_and_fees`/`insurance_share`/`payable_total`)، سهم ردیف (`insurance_share`/`patient_share`)، `DocumentType` و معادله جایگزین را پشتیبانی می‌کند؛ ردیف‌های همه-`null` توضیحی‌اند. `schemas.py` `DocumentType`، `VisualAnomaly` و فیلدهای جدید را دارد؛ `layer3_vlm.py`/`mock.py` آن‌ها را نرمال/تولید می‌کنند.
- `layers/layer4_audit.py` آماده است (I3 + ADR-028): `audit(extraction, *, declared_total=None, declared_date=None, today=None, max_age_days=730) -> Layer4Report` — جمع ردیف‌ها با `Decimal` از `line_total` یا `quantity × unit_price`؛ مقایسه با `extraction.declared_total` (یا `declared_total` اگر روی سند نبود) با تلورانس `max(1, 0.5% × |مرجع|)` و `total_diff = computed - reference`؛ بررسی `declared_total` درخواست با جمع سند (تلورانس مشابه)؛ مقادیر صفر/منفی؛ تاریخ با `parse_date` (شمسی یا میلادی، ارقام فارسی/عربی/لاتین؛ `today: datetime.date`؛ نامعتبر، آینده، قدیمی‌تر از `max_age_days`، تفاوت تاریخ سند و درخواست پس از تبدیل به میلادی). یافته‌ها: `L4_LINE_TOTAL_MISMATCH` (HIGH)، `L4_TOTAL_MISMATCH` (HIGH)، `L4_CLAIM_TOTAL_MISMATCH` (HIGH)، `L4_NON_POSITIVE_VALUE` (HIGH منفی / MEDIUM صفر)، `L4_DATE_INVALID` (HIGH)، `L4_DATE_FUTURE` (HIGH)، `L4_DATE_TOO_OLD` (MEDIUM)، `L4_DATE_MISMATCH` (MEDIUM)؛ همه با `layer=4` و evidence رشته‌ای JSON-safe (یافته‌های تاریخ شامل `calendar` و تاریخ میلادی ISO). سه کد تناقض عددی `TAMPERING_LABEL_FA = "نشانه احتمال دست‌کاری مبلغ در سند"` را در `detail_fa` و `evidence["fraud_label"]` دارند. اگر extraction و ادعاها هیچ‌کدام نباشند `status=SKIPPED`؛ وگرنه `WARNING` در صورت یافته و `OK`؛ `math_ok=None` فقط وقتی `extraction is None`؛ فیلدهای امتیازدهی در I4 پر می‌شوند.
- `scoring.py` آماده است (I4 + ADR-028): `score(layer0, layer1, layer2, layer3, layer4, settings) -> Layer4Report` — امتیاز یافته‌محور هر لایه بیشینه شدت یافته‌ها (`info=0, low=15, medium=45, high=75, critical=100`) و L2 همان `pixel_risk`؛ انتخاب وزن از روی L1: `edited → weights_edited`، `stripped_messenger|stripped_unknown → weights_stripped`، در غیر این صورت (یا اگر L1 `error`/`skipped` باشد) `weights_base`؛ لایه‌های `error`/`skipped` حذف و وزن‌های مثبت باقی‌مانده بازنرمال و گرد تا ۶ رقم اعشار در `weights_used`؛ پنالتی تکراری `duplicate_penalty` وقتی `duplicate_candidates` غیرخالی است؛ `risk_score = round(clamp(وزنی + پنالتی, 0, 100), 2)`؛ `risk_level_for_score` با آستانه‌های `config` (`>= critical`, `>= high`, `>= medium`, وگرنه low)؛ تصمیم نگاشت `low→approve, medium→manual_review, high→reject, critical→refer_inspection`؛ اگر `layer0.is_blurry` یا تکراری باشد یا هیچ لایه‌ای وزن مثبت نداشته باشد تصمیم حداقل `manual_review` می‌شود؛ **کف حکم (ADR-028):** اگر یافته HIGH با یکی از کدهای `_AMOUNT_TAMPERING_CODES = {L4_LINE_TOTAL_MISMATCH, L4_TOTAL_MISMATCH, L4_CLAIM_TOTAL_MISMATCH}` وجود داشته باشد، تصمیم حداقل `Decision.REJECT` می‌شود (بدون تغییر `risk_score`/`risk_level` و بدون پایین‌آوردن `refer_inspection`)؛ خروجی `Layer4Report` جدید با حفظ فیلدهای ممیزی و بدون جهش ورودی (ADR-021).
- `report.py` آماده است (I5): `ReportComposer().compose(*, layer0, layer1, layer2, layer3, layer4, claim_id=None) -> str` — گزارش فارسی قطعی و خالص بدون هیچ محاسبه روی پول/تاریخ؛ اعداد فقط از خروجی لایه ۴/امتیازدهی با `format_money_fa(value, unit="")` (ارقام فارسی، بدون واحد پول فرضی) قالب‌بندی می‌شوند. بخش‌ها: عنوان «گزارش ساده تحلیل فاکتور بیمه»؛ خط «شناسه ادعا» فقط اگر `claim_id` غیرخالی باشد؛ «نتیجه کلی» (تصمیم پیشنهادی، سطح ریسک، امتیاز «از ۱۰۰»)؛ «ممیزی عددی و تاریخ» (وضعیت جمع، «اختلاف جمع کل» فقط اگر `total_diff is not None`، وضعیت تاریخ، وضعیت متادیتا)؛ «یافته‌ها» (همه یافته‌های پنج لایه، مرتب با شدت نزولی و سپس شماره لایه صعودی و حفظ ترتیب ورودی؛ در نبود یافته «یافته‌ای ثبت نشد.»)؛ «روایت مشاهدات سند (توصیفی)» فقط اگر `narrative_fa` غیرخالی باشد؛ خط پایانی خطا فقط برای لایه‌های `status=error` با نام فارسی لایه (ADR-022).
- `pipeline.py` آماده است (I6 + J3-fix + ADR-028): `run_analysis(request: AnalysisRequest, *, settings: Settings, archive: PhashArchive | None = None, client: VLMClient | None = None, run_id: str | None = None, today: date | None = None) -> AnalysisReport` — تنها نقطه اتصال لایه‌ها (ADR-023). `run_id` پیش‌فرض `uuid4().hex` و باید با `^[A-Za-z0-9_-]+$` بخواند (همان پوشه آرتیفکت لایه ۲ و `doc_id` آرشیو)؛ `filename` برای `file_path` نام فایل و برای `file_bytes` `"upload"` (`source="ui"`). خطاهای سخت ورودی پیش از هر اثر جانبی: نقض `AnalysisRequest`، `FileNotFoundError`، `UnreadableImageError` از `load_image`، `run_id` نامعتبر و پیکربندی ناقص VLM در حالت غیر mock (`ValueError` از `OpenAICompatibleVLMClient`). انتخاب کلاینت: تزریقی → همان؛ وگرنه `vlm_mock_mode=True` → `MockVLMClient()` (بدون شبکه) و `False` → `OpenAICompatibleVLMClient(base_url, api_key or "", model, timeout=vlm_timeout_seconds, max_retries=vlm_max_retries)`؛ کلاینت پیش از لایه‌ها ساخته می‌شود. هر لایه در `try/except Exception` جدا با جایگزین schema-valid و `status=ERROR` (L0: `blur_score=0.0`، `is_blurry=False`، `phash_hex="0"*16`؛ L1: `metadata_state=STRIPPED_UNKNOWN`؛ L2: `pixel_risk=0.0`؛ L3: `extraction=None`/`narrative_fa=None` با `model`/`mock` کلاینت؛ L4: خالی) تا بقیه ادامه دهند و امتیازدهی وزن لایه خطادار را حذف/بازنرمال کند. `context` لایه ۳ خلاصه کیفی شواهد L0/L2 است (تاری/سند مشابه/«الگوی ناهمگن موضعی» بدون تعداد یا عبارت «ناحیه مشکوک»/خطای لایه) (ADR-028). آرشیو فقط در `layer0_quality.analyze` (جست‌وجوی تکراری قبل از ثبت) به‌روزرسانی می‌شود و در خطای L0 دست‌نخورده می‌ماند. خروجی: `scoring.score` روی L4 و `AnalysisReport.layer4` امتیازدهی‌شده، `findings` تجمیع پنج لایه با ترتیب شدت نزولی سپس لایه صعودی پایدار، `plain_report_fa` از `ReportComposer`، `risk_score`/`risk_level`/`decision` از L4 امتیازدهی‌شده، `durations_ms` با کلیدهای `layer0..layer4` (صحیح نامنفی با `perf_counter`)، `created_at` UTC. در گزارش فارسی، وقتی L1 `error` باشد وضعیت متادیتا «نامشخص (خطا در بررسی متادیتا)» نمایش داده می‌شود. لاگ‌گیری و شواهد (J3-fix + ADR-028): `register_secret(settings.vlm_api_key)`، لاگ شروع (`analysis start run_id=... filename=... bytes=... mock=... model=...`)، `logger.exception` با traceback در خطای load_image/ساخت کلاینت/fallback هر لایه، لاگ `layers completed` (وضعیت و `durations_ms`)، لاگ `analysis evidence` (run_id، `pixel_risk`، hotspots با bbox/score/method، اعداد استخراج‌شده `declared_total` و هر ردیف `quantity`/`unit_price`/`line_total`، یافته‌ها با layer/code/severity)، نوشتن `artifacts_dir/{run_id}/report.json` با `report.model_dump_json(indent=2)` (UTF-8؛ خطای `OSError` با `logger.exception` لاگ و تحلیل ادامه می‌یابد؛ مسیر موفق لاگ می‌شود) و `analysis done` (decision/risk/findings). کتابخانه خودش handler نمی‌سازد؛ فقط داشبورد `configure_logging` را صدا می‌زند.
- `logs.py` آماده است (J3-fix، ADR-027): `configure_logging(log_dir=Path("logs"), level="INFO") -> Path` هندلر چرخشی UTF-8 روی `logs/fraudguard.log` (۱MB × ۳ backup) به لاگر `fraudguard` با `propagate=False` و جایگزینی idempotent هندلر قبلی؛ `register_secret(value)` + `RedactingFormatter` که سکرت‌های ثبت‌شده و الگوهای `AIza...`/`sk-...`/`Bearer ...`/`api_key=...` را در پیام و traceback با `***` ماسک می‌کند؛ `read_log_tail(path, max_lines=100, max_bytes=32768)`. `logs/` در `.gitignore`.
- `app.py` آماده است (J1 + J2 + J3 + J3-fix، ADR-024/025/026/027): دو تب `st.tabs(["کارشناس", "آزمایشگاه"])`، `STATE_REPORT = "fg_report"`. **بدون سایدبار/تنظیمات** (`initial_sidebar_state="collapsed"`): `build_settings()` = `Settings()` (خواندن `.env` + override محیط)، `log_file_path(settings)`، `render_mode_notice_html(settings)` (حالت شبیه‌سازی / حالت واقعی با نام مدل / فهرست متغیرهای خالی `.env` بدون کلید). **تب کارشناس:** `st.radio(key="source_mode")` («بارگذاری فایل»/«انتخاب نمونه») با `file_uploader(key="invoice_upload")` یا `selectbox(key="sample_choice")` از `samples/` (نبود نمونه → `st.warning`)؛ هیچ ورودی اطلاعات ادعایی در UI نیست (`build_request(*, uploaded_bytes=None, sample_path=None)` فقط منبع را می‌گیرد؛ `AnalysisRequest.claim_id/declared_total/declared_date` در `schemas.py` دست‌نخورده است). دکمه `analyze_button` تا انتخاب منبع غیرفعال؛ با کلیک `run_analysis(request, settings=settings)` داخل `st.spinner` اجرا می‌شود؛ خطاهای `UnreadableImageError`/`FileNotFoundError`/`ValueError` و سایر خطاها → `st.error(...)` + `st.caption` مسیر فایل لاگ + `logger.exception` (بدون اثر جانبی/آرشیو/آرتیفکت). نتیجه در `st.session_state["fg_report"]` نگه داشته می‌شود و callback `_clear_on_input_change`/خطا آن را پاک می‌کند. نمایش: کارت نتیجه با **حکم صریح** (`verdict_label`: «بدون نشانه تقلب»/«نیازمند بررسی انسانی»/«مشکوک به تقلب») + تصمیم پیشنهادی/سطح ریسک/امتیاز/مدل VLM، کارت‌های آماری سه‌ستونی، خلاصه فارسی escape شده در `.fg-report`، **همه یافته‌ها** زیر «دلایل و یافته‌ها» (بدون سقف ۳) و overlay قرمز. **تب آزمایشگاه:** کارت خلاصه اجرا؛ جدول خط لوله با وضعیت/زمان `durations_ms` هر لایه و مدل/حالت/`latency_ms` لایه ۳؛ شبکه وزن‌های `layer4.weights_used`؛ جدول hotspotها (bbox/امتیاز/روش)؛ تصویر heatmap از `layer2.heatmap_path`؛ chipهای متادیتا + ناهنجاری‌های زمانی + جدول‌های EXIF/XMP؛ جدول سوابق تکراری `layer0.duplicate_candidates`؛ جدول آرشیو pHash از `settings.archive_path` (خطای `ArchiveError` → `st.warning`)؛ expander «JSON خام گزارش» با `report.model_dump_json(indent=2)` (بدون کلید API)؛ و expander «لاگ سیستم» با `read_log_tail(log_file_path(settings))` که در نبود گزارش هم نمایش داده می‌شود. `main()`: `st.set_page_config(...)` → `Settings()` → `configure_logging(settings.log_dir)` → `register_secret(settings.vlm_api_key)` → لاگ شروع (`dashboard start mock=... model=... base_url_set=... api_key_set=... log_file=...`) → CSS → هدر → نوار حالت → دو تب. helperهای خالص: `list_sample_files()`، `build_request()`، `verdict_label()`/`decision_label()`/`risk_label()`/`severity_label()`/`layer_status_label()`/`metadata_state_label()`، `format_score()`/`format_number_fa()`/`format_datetime_fa()`، `resolve_artifact_path()`/`resolve_overlay_path()`، `layer_overview_rows()` و رندرکننده‌های HTML جدول/کارت/وزن/hotspot/متادیتا/تکرار/آرشیو. CSS بازطراحی‌شده (گرادیان‌ها، تب‌های capsule، کارت‌ها/جدول‌ها/chipها، breakpoint زیر ۹۰۰px، بدون `fg-side-*` و با `fg-mode-note`/`fg-mode-warn`) و تم تیره/RTL/فونت وزیرمتن از ADR-024 حفظ شده است.
- `layers/layer2_pixel.py` آماده است: `analyze(rgb, settings, *, run_id, detectors=None) -> Layer2Report` — اعتبارسنجی `run_id` با `^[A-Za-z0-9_-]+$` و `rgb`، detectorهای پیش‌فرض `[ELADetector(), SRMDetector()]` (یا تزریقی که نتایج `ela` و `srm` بدهند)، `fuse`، نوشتن `artifacts_dir/{run_id}/heatmap.png` (رنگ JET) و `overlay.png` (کادر قرمز + برچسب امتیاز)، مسیرهای نسبی posix در گزارش (`artifacts/{run_id}/...` یا مشتق از نام پوشه وقتی `artifacts_dir` مطلق است)، یافته `L2_SUSPICIOUS_REGION` به ازای هر hotspot (HIGH اگر `score >= 60` وگرنه MEDIUM، `layer=2`، `evidence={"bbox": list(bbox), "score": score, "method": method}`)، `status=WARNING` در صورت وجود یافته وگرنه `OK`.
- قدم ۴ کامل است (I1..I6) و قدم ۵ در جریان است: J1 (اسکلت Streamlit، تم تیره، CSS راست‌به‌چپ، فونت وزیرمتن، هدر «ابزار کمک‌تصمیم»)، J2 (تب کارشناس: آپلود/نمونه، اجرای `pipeline.run_analysis`، کارت تصمیم/امتیاز، خلاصه فارسی، overlay قرمز) و J3 (تب آزمایشگاه + سایدبار session-only + حذف ورودی‌های اطلاعات ادعا از UI + بازطراحی ظاهر) و J3-fix (ADR-027: خواندن `.env` در داشبورد، لاگ‌گیری چرخشی امن، حذف سایدبار/تنظیمات، حکم صریح + همه دلایل، تست‌های واقعی‌تر) و J3-fix-2 (ADR-028: کف حکم REJECT برای تناقض‌های عددی HIGH + برچسب صریح دست‌کاری، کالیبراسیون L2 با آستانه مطلق ۰٫۴۵/حداقل امتیاز ۴۰/سقف ۳، نرمال‌سازی مبالغ VLM با `parse_money`، `report.json` + لاگ شواهد، context بدون شمارش، gitignore کردن `tdata/`) کامل شده‌اند و J4 (۳ نمونه دمو + اسکریپت بازتولیدپذیر) بعدی است؛ نقشه ویژگی‌های قدم ۵ (`J1..J6`) در §۶.۲ آمده است. قدم ۳ (قرارداد داده در `schemas.py`، تنظیمات `vlm_*`، `MockVLMClient`، `OpenAICompatibleVLMClient`، `layer3_vlm.analyze` و `.env.example`) نیز کامل است.
- تصمیم‌های ضمنی قدم ۱، ۲ و ۳ در ADR-017، ADR-018 و ADR-019 ثبت شده‌اند؛ پشتیبانی جهانی ارقام/تقویم (شمسی و میلادی) در ADR-020، جزئیات امتیازدهی تطبیقی در ADR-021، ساختار گزارش فارسی در ADR-022، خط لوله سرتاسری در ADR-023، اسکلت داشبورد در ADR-024، تب کارشناس در ADR-025، تب آزمایشگاه/سایدبار/بازطراحی/حذف اطلاعات ادعا در ADR-026، لاگ‌گیری/خواندن `.env`/ساده‌سازی داشبورد/تست‌های واقعی‌تر در ADR-027 و سخت‌گیری حکم/کالیبراسیون L2/نرمال‌سازی مبالغ/شواهد ماندگار در ADR-028 ثبت شده است.
- **ریشه‌یابی خطای «base_url, api_key and model must be non-empty» (حل شد):** داشبورد قبلاً `Settings(_env_file=None)` می‌ساخت و `.env` را نمی‌خواند؛ حالا `Settings()` می‌سازد و پیام خطای پیکربندی ناقص هم نام دقیق متغیر خالی را می‌گوید. برای دیدن جزئیات هر خطا، تب «آزمایشگاه» → expander «لاگ سیستم» یا فایل `logs/fraudguard.log` (gitignore شده) را ببینید.

## ۲. فایل‌های ساخته‌شده

```
insurance-fraud-mvp/
├── README.md             # راهنمای عمومی اجرا روی سیستم دیگر (عنوان MVP Vision)
├── .gitignore            # venv، کش‌ها، data/archive.json، artifacts/، logs/، .env، tdata/ (عکس‌های خصوصی)
├── .env.example          # نمونه ۶ متغیر FRAUDGUARD_VLM_* (بدون کلید واقعی)
├── app.py                # J1/J2/J3/J3-fix: داشبورد Streamlit (دو تب کارشناس/آزمایشگاه، بدون سایدبار، خواندن .env، حکم صریح + همه دلایل، نوار حالت، لاگ سیستم)
├── .streamlit/
│   └── config.toml       # J1: تم تیره + gatherUsageStats=false
├── pyproject.toml        # پکیج fraudguard، deps (شامل streamlit>=1.40)، pytest/ruff config
├── requirements.txt      # همگام با pyproject (فقط deploy)
├── docs/
│   ├── ARCHITECTURE.md
│   ├── PROGRESS.md
│   ├── DECISIONS.md      # ADR-001..028
│   ├── PENDING_FIXES.md  # بک‌لاگ اصلاحات این مرحله (P0/P1/P2) — قبل از J4
│   └── HANDOFF.md
├── src/fraudguard/
│   ├── __init__.py       # __version__ = "0.1.0"
│   ├── config.py         # Settings (pydantic-settings)
│   ├── schemas.py        # قرارداد داده لایه ۰ تا ۴ + AnalysisReport (Pydantic v2)
│   ├── imaging.py        # بارگذاری امن JPEG/PNG + pHash + فاصله همینگ
│   ├── archive.py        # آرشیو JSON اتمیک pHash (PhashArchive)
│   ├── persian.py        # نرمال‌سازی ارقام/حروف، پارس مبلغ بین‌المللی و تاریخ شمسی/میلادی
│   ├── scoring.py        # وزن تطبیقی، پنالتی، سطح ریسک و تصمیم + کف REJECT برای تناقض عددی HIGH (ADR-028)
│   ├── report.py         # ReportComposer: گزارش فارسی قطعی بدون محاسبه
│   ├── pipeline.py       # run_analysis: اجرای لایه‌های ۰ تا ۴، خطای نرم، آرشیو، AnalysisReport، لاگ‌گیری/شواهد، ذخیره report.json (ADR-028)
│   ├── logs.py           # لاگ‌گیری چرخشی UTF-8 + redaction سکرت‌ها + read_log_tail
│   ├── layers/
│   │   ├── __init__.py
│   │   ├── layer0_quality.py   # تاری + pHash + تکراری
│   │   ├── layer1_metadata.py  # EXIF/XMP، نشانه‌های باینری، پیام‌رسان، زمان
│   │   ├── layer2_pixel.py     # ELA+SRM+fusion، آرتیفکت‌ها، یافته L2_SUSPICIOUS_REGION
│   │   ├── layer3_vlm.py       # prompt فارسی، نرمال‌سازی مبالغ با parse_money (ADR-028)، ترمیم یک‌باره JSON، شکست نرم
│   │   └── layer4_audit.py     # ممیزی ریاضی Decimal + تاریخ شمسی/میلادی + یافته‌های L4_* + برچسب صریح دست‌کاری
│   ├── pixel/
│   │   ├── __init__.py
│   │   ├── base.py             # ABC + validate_rgb / block_mean / tail_score
│   │   ├── ela.py              # ELADetector
│   │   ├── srm.py              # SRMDetector
│   │   └── fusion.py           # fuse(): ادغام + آستانه مطلق ۰٫۴۵ + حداقل امتیاز ۴۰ + NMS + سقف ۳ + pixel_risk (ADR-028)
│   └── vlm/
│       ├── __init__.py
│       ├── base.py             # VLMClient (ABC) + VLMError
│       ├── mock.py             # MockVLMClient قطعی (sidecar یا seed هش)
│       └── openai_compatible.py  # OpenAICompatibleVLMClient (SDK openai)
└── tests/
    ├── test_smoke.py     # نسخه پکیج + J1: اجرای app.py با AppTest (با جداسازی .env/محیط)، CSS RTL/فونت/هدر
    ├── test_app.py       # J2/J3/J3-fix: ۲۰ تست — helperهای خالص (settings از .env، نوار حالت، حکم/کارت‌ها، جدول‌های آزمایشگاه، آرشیو) + سناریوهای AppTest واقعی‌تر (EXIF Photoshop + VLM اسکریپت‌شده، آپلود تکراری/آرشیو، .env واقعی/ناقص، عدم درز کلید، لاگ traceback)
    ├── test_logs.py      # J3-fix: idempotence، redaction سکرت/الگوها/traceback، read_log_tail، لاگ خطای لایه در pipeline
    ├── test_config.py    # defaults / env override / مقدار نامعتبر / missing_vlm_fields + J1: تم TOML و وابستگی streamlit
    ├── test_schemas.py   # round-trip، رد فیلد اضافه، validatorها
    ├── test_imaging.py   # بارگذاری، orientation، pHash، همینگ
    ├── test_archive.py   # آرشیو اتمیک، خرابی، هم‌زمانی
    ├── test_layer0_quality.py  # تاری، تکراری، آستانه، ثبت در آرشیو
    ├── test_layer1_metadata.py # EXIF/XMP، نشانه‌ها، پیام‌رسان، زمان
    ├── test_pixel.py           # قرارداد detector + ELA + SRM + fusion
    ├── test_layer2_pixel.py    # آرتیفکت‌ها، hotspot/یافته، overlay، run_id
    ├── test_vlm.py             # قرارداد VLM + MockVLMClient + OpenAICompatibleVLMClient + تست integration (deselected به‌صورت پیش‌فرض)
    ├── test_layer3_vlm.py      # لایه ۳: prompt، code fence، ترمیم JSON، شکست نرم
    ├── test_persian.py         # نرمال‌سازی، پارس مبلغ بین‌المللی و تاریخ شمسی/میلادی، قالب‌بندی فارسی
    ├── test_layer4_audit.py    # ممیزی ریاضی/تاریخ: تلورانس، خطوط، جمع، تاریخ‌ها، SKIPPED، JSON
    ├── test_scoring.py         # امتیازدهی: وزن‌ها، بازنرمال‌سازی، پنالتی تکراری/تاری، آستانه‌ها، تصمیم + کف REJECT (ADR-028)
    ├── test_report.py          # ReportComposer: بخش‌ها، ترتیب یافته‌ها، قالب اعداد، روایت VLM، خطای لایه
    └── test_pipeline_e2e.py    # run_analysis: E2E با mock/scripted، خطای نرم، آرشیو/آرتیفکت/report.json، تکراری/تاری، وزن‌ها، رگرسیون tdata (ADR-028)
```

## ۳. اجرا و تست

```powershell
cd "D:\Road DataScience\insu fru\insurance-fraud-mvp"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
# تست واقعی provider (نیازمند کلید در .env؛ بدون کلید skip می‌شود):
.\.venv\Scripts\python.exe -m pytest -m integration -v
# اجرای داشبورد (تب‌های کارشناس و آزمایشگاه؛ لاگ خطاها: logs/fraudguard.log):
.\.venv\Scripts\python.exe -m streamlit run app.py
```

**نصب وابستگی‌ها روی این شبکه ناپایدار است.** دستور `pip install -e ".[dev]"` به‌خاطر timeout در build isolation شکست خورد. مسیر کارساز:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-cache-dir --timeout 60 --retries 5 wheel pydantic-settings pytest pytest-cov ruff
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

هنگام افزودن وابستگی جدید، آن را با همین الگو نصب و هم‌زمان به `pyproject.toml` و `requirements.txt` اضافه کنید. `openai 3.72.0` در H4 با همین الگو نصب شد. `jdatetime 6.1.1` در I1 و `streamlit 1.68.0` در J1 با میرور نصب شدند؛ چون pypi مستقیم timeout داد:

```powershell
.\.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-cache-dir --timeout 60 --retries 3 --index-url https://mirror-pypi.runflare.com/simple/ --trusted-host mirror-pypi.runflare.com "jdatetime>=5.0"
```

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
| 1 | provider/مدل VLM برای دموی واقعی؟ (Gemini / OpenRouter / local) | ✅ Gemini با endpoint سازگار OpenAI و `gemini-4-hydrogen` (کیفیت بهتر در تست دستی)؛ Groq/`qwen/qwen3.8-27b` جایگزین رایگان؛ mock برای تست |
| 2 | زبان فونت UI: وزیرمتن از CDN یا فایل محلی؟ | ✅ CDN jsdelivr v33.003 با fallback به `Vazirmatn`/Tahoma (ADR-024)؛ در صورت نیاز آفلاین، woff2 محلی در گام بعد |
| 3 | نمونه‌های دمو با تصاویر ساختگی PIL کافی است یا اسکن واقعی (بدون داده حساس)؟ | ساختگی در قدم ۵؛ امکان جایگزینی دستی |
| 4 | آستانه تاری ۱۰۰ و همینگ ۸ مناسب دامنه است؟ | مقادیر پیش‌فرض config؛ در قدم ۵ با نمونه‌ها کالیبره شود |

## ۶. نقشه ویژگی‌های قدم ۳ (وضعیت در `PROGRESS.md`)

| # | ویژگی | وضعیت |
|---|---|---|
| H1 | اسکیمای لایه ۳ در `schemas.py` (`InvoiceItem`, `InvoiceExtraction`, `Layer3Report`) | ✅ Done |
| H2 | `vlm/base.py`: `VLMClient` (ABC) + `VLMError` + تنظیمات `vlm_*` در `config.py` | ✅ Done |
| H3 | `vlm/mock.py`: `MockVLMClient` قطعی با sidecar | ✅ Done |
| H4 | `vlm/openai_compatible.py`: کلاینت OpenAI-compatible + وابستگی `openai` | ✅ Done |
| H5 | `layers/layer3_vlm.py`: prompt، ترمیم JSON، شکست نرم | ✅ Done |
| H6 | `.env.example` + جمع‌بندی اسناد قدم ۳ و نقشه قدم ۴ | ✅ Done |

### اصول مشترک قدم ۳

- **WIP = 1** (ADR-016): هر H جدا پیاده، تست، اسناد و کامیت می‌شود؛ هیچ H از H قبلی جلو نزند.
- **هیچ تستی شبکه نمی‌زند:** H4 با SDK جعلی تزریقی تست می‌شود و تست اختیاری provider واقعی فقط با marker `integration` و `skipif` بدون کلید. Mock پیش‌فرض است (`vlm_mock_mode=True`).
- قراردادها فقط در `schemas.py` (`extra="forbid"`)؛ مدل‌های لایه ۳ در H1 اضافه می‌شوند.
- VLM هیچ محاسبه‌ای نمی‌کند (ADR-003/010): prompt صریحاً جمع/ضرب/محاسبه را ممنوع می‌کند و فقط `declared_total` چاپ‌شده خوانده می‌شود؛ روایت فارسی نباید عدد محاسبه‌شده داشته باشد.
- شکست نرم: خطای کلاینت (`VLMError`) یا JSON/اعتبارسنجی نامعتبر → `Layer3Report(status=LayerStatus.ERROR, extraction=None, narrative_fa=None)`؛ هیچ exception به بیرون درز نمی‌کند (به‌جز ورودی نامعتبر برنامه‌نویسانه مثل `image_bytes` خالی).
- ساختار پوشه: `src/fraudguard/vlm/__init__.py` (docstring کوتاه) + `base.py`, `mock.py`, `openai_compatible.py`.
- تست‌ها: `tests/test_vlm.py` (H2 تا H4) و `tests/test_layer3_vlm.py` (H5).

### دستورالعمل H1 — اسکیمای لایه ۳ (انجام‌شده)

**هدف:** فقط افزودن مدل‌های لایه ۳ به `src/fraudguard/schemas.py` و تست‌هایشان در `tests/test_schemas.py` (فایل جدید نساز). هیچ کلاس یا فایل دیگری در `src/` ساخته نشود.

1. در `schemas.py` (همگی ارث از `StrictModel`؛ docstring بالای فایل به «لایه‌های ۰ تا ۳» به‌روز شود):
   - `InvoiceItem`: `description: str`؛ `quantity: Decimal | None = None`؛ `unit_price: Decimal | None = None`؛ `line_total: Decimal | None = None`. مقادیر منفی/صفر مجازند (تشخیص در لایه ۴ است).
   - `InvoiceExtraction`: `vendor_name: str | None = None`؛ `invoice_number: str | None = None`؛ `issue_date_raw: str | None = None`؛ `items: list[InvoiceItem] = Field(default_factory=list)`؛ `declared_total: Decimal | None = None`؛ `stamps: list[str] = Field(default_factory=list)`؛ `handwritten: bool = False`. «ادعای VLM، نه حقیقت» در docstring مدل ثبت شود.
   - `Layer3Report`: `status: LayerStatus = LayerStatus.OK`؛ `extraction: InvoiceExtraction | None = None`؛ `narrative_fa: str | None = None`؛ `model: str`؛ `mock: bool`؛ `latency_ms: int = Field(default=0, ge=0)`؛ `findings: list[Finding] = Field(default_factory=list)`.
2. تست‌ها در `tests/test_schemas.py`: پیش‌فرض‌های `InvoiceExtraction`/`InvoiceItem`/`Layer3Report`؛ round-trip JSON با `Decimal`؛ رد فیلد اضافه در هر سه مدل؛ رد مقدار غیرعددی برای فیلدهای `Decimal`؛ پذیرش `extraction=None` برای حالت ERROR؛ `latency_ms` منفی → `ValidationError`؛ `Layer3Report.model_dump_json()` بدون خطا.
3. اجرای `pytest` و `ruff`، به‌روزرسانی `PROGRESS.md`/`HANDOFF.md`، کامیت `feat: add layer 3 data contracts`.

**معیار پذیرش H1:** همه تست‌های جدید و ۱۳۰ تست قبلی سبز؛ `ruff` پاک؛ `extra="forbid"` روی مدل‌های جدید.

### دستورالعمل H2 — `vlm/base.py` + تنظیمات (انجام‌شده)

**هدف:** `src/fraudguard/vlm/__init__.py`، `src/fraudguard/vlm/base.py`، افزودن ۶ فیلد `vlm_*` به `config.py` و تست‌ها در `tests/test_vlm.py` + `tests/test_config.py`.

- `config.py`: `vlm_mock_mode: bool = True`؛ `vlm_base_url: str = ""`؛ `vlm_api_key: str | None = None`؛ `vlm_model: str = ""`؛ `vlm_timeout_seconds: float = 30.0`؛ `vlm_max_retries: int = 1` (همه با env varهای `FRAUDGUARD_VLM_*`).
- `vlm/base.py`:
  ```python
  class VLMError(RuntimeError): ...

  class VLMClient(ABC):
      model: str
      is_mock: bool = False

      @abstractmethod
      def complete(
          self,
          *,
          image_bytes: bytes,
          mime_type: str,
          system_prompt: str,
          user_prompt: str,
      ) -> str: ...
  ```
  docstring: خروجی رشته خام مدل است که قرار است JSON باشد (اعتبارسنجی و ترمیم در لایه ۳ است).
- تست‌ها: ABC نمونه‌سازی نمی‌شود؛ subclass بدون `complete` انتزاعی می‌ماند؛ subclass کامل متن برمی‌گرداند؛ `VLMError` از `RuntimeError` ارث می‌برد؛ `test_config.py` پیش‌فرض‌ها و env override هر ۶ فیلد را پوشش دهد.
- اسناد + کامیت `feat: add VLM client contract and settings`.

### دستورالعمل H3 — `vlm/mock.py` (انجام‌شده)

**هدف:** فقط `src/fraudguard/vlm/mock.py` + تست‌ها در `tests/test_vlm.py`.

- `class MockVLMClient(VLMClient)`: `is_mock = True`؛ سازنده `MockVLMClient(model: str = "mock-vlm", sidecar_dir: Path | None = None)`.
- `complete(...)`:
  1. `digest = hashlib.sha256(image_bytes).hexdigest()`.
  2. اگر `sidecar_dir` داده شده و فایل `sidecar_dir / f"{digest}.mock.json"` وجود دارد، متن آن برگردانده شود (خطای خواندن → `VLMError`).
  3. وگرنه خروجی قطعی از `random.Random(int(digest[:16], 16))` (کتابخانه استاندارد) ساخته و با `json.dumps(payload, ensure_ascii=False)` برگردانده شود؛ payload ساختار `{"extraction": {...}, "narrative_fa": "..."}` مطابق `InvoiceExtraction` دارد. برای سازگاری با ممیزی لایه ۴: `line_total = quantity * unit_price` و `declared_total = sum(line_total)` با `Decimal`؛ `issue_date_raw` با فرمت `YYYY/MM/DD` شمسی‌نما؛ `narrative_fa` فارسی و بدون هیچ رقم یا محاسبه (ADR-010).
- تست‌ها: خروجی JSON معتبر و قابل اعتبارسنجی با `InvoiceItem`/`InvoiceExtraction`؛ اجرای دوباره روی همان بایت‌ها یکسان؛ بایت‌های مختلف خروجی متفاوت؛ `model == "mock-vlm"` و `is_mock is True`؛ sidecar در `tmp_path` متن sidecar را دقیقاً برمی‌گرداند؛ برابری `declared_total` با جمع ردیف‌ها در خروجی پیش‌فرض.
- اسناد + کامیت `feat: add deterministic mock VLM client`.

### دستورالعمل H4 — `vlm/openai_compatible.py` + وابستگی (انجام‌شده)

**هدف:** `src/fraudguard/vlm/openai_compatible.py`، افزودن وابستگی `openai` به `pyproject.toml` و `requirements.txt` (همگام)، نصب در `.venv` با همان الگوی `--no-cache-dir --timeout 60 --retries 5`، تست‌ها در `tests/test_vlm.py`. هیچ تستی شبکه نمی‌زند.

- `class OpenAICompatibleVLMClient(VLMClient)`: `is_mock = False`؛ سازنده keyword-only: `base_url: str`, `api_key: str`, `model: str`, `timeout: float = 30.0`, `max_retries: int = 1`, `client: Any | None = None`.
- اعتبارسنجی: `base_url` یا `api_key` یا `model` خالی → `ValueError`.
- اگر `client` تزریق نشود: `OpenAI(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=max_retries)` ساخته می‌شود؛ در تست، مسیر ساخت با monkeypatch کلاس `OpenAI` بررسی شود.
- `complete(...)`: پیام system با `system_prompt`؛ پیام user شامل بخش متنی `user_prompt` و بخش `image_url` با `url=f"data:{mime_type};base64,{b64}"`؛ فراخوانی `client.chat.completions.create(model=self.model, messages=..., response_format={"type": "json_object"}, temperature=0)`؛ برگرداندن `response.choices[0].message.content`؛ محتوای `None` یا هر خطای SDK → `VLMError`.
- تست‌ها با SDK جعلی تزریقی: بررسی آرگومان‌های `create` (مدل، `response_format`، وجود data URL با base64 درست، نقش‌های system/user)؛ برگرداندن content؛ `None` → `VLMError`؛ exception شبیه timeout → `VLMError`؛ پارامترهای خالی → `ValueError`؛ همگام‌بودن `pyproject.toml` و `requirements.txt`.
- اسناد + کامیت `feat: add OpenAI-compatible VLM client`.

### دستورالعمل H5 — `layers/layer3_vlm.py` (انجام‌شده)

**هدف:** فقط `src/fraudguard/layers/layer3_vlm.py` + تست‌ها در `tests/test_layer3_vlm.py`.

- `analyze(image_bytes: bytes, *, client: VLMClient, context: str | None = None, mime_type: str = "image/jpeg") -> Layer3Report`.
- `image_bytes` خالی → `ValueError`؛ بقیه خطاها شکست نرم.
- prompt فارسی: system نقش بازرس فاکتور بیمه و خروجی فقط JSON با کلیدهای `extraction` (فیلدهای `InvoiceExtraction`) و `narrative_fa`؛ صریحاً ممنوعیت جمع/ضرب/محاسبه (ADR-003) و تأکید بر خواندن فقط `declared_total` چاپ‌شده؛ اگر `context` داده شد در user prompt به‌عنوان «خلاصه شواهد لایه‌های ۰ و ۲» اضافه شود. وجود متن ممنوعیت محاسبه در prompt در تست بررسی شود.
- پاسخ: حذف code fence اختیاری ```json ... ``` و whitespace؛ `json.loads`؛ اعتبارسنجی با مدل خصوصی `_VLMResponse(StrictModel)` با `extraction: InvoiceExtraction` و `narrative_fa: str`.
- ترمیم: در صورت خطای JSON/اعتبارسنجی، **حداکثر یک بار** درخواست دوم با prompt + پیام ترمیم حاوی خلاصه خطا و پاسخ قبلی؛ موفقیت → `status=OK`؛ شکست دوباره → `status=ERROR`.
- خطای `VLMError` (شبکه/timeout): بدون تلاش ترمیم، مستقیم `status=ERROR`.
- خروجی موفق: `Layer3Report(status=LayerStatus.OK, extraction=extraction, narrative_fa=..., model=client.model, mock=client.is_mock, latency_ms=..., findings=[])`؛ خروجی خطا: `extraction=None`, `narrative_fa=None`، همان `model`/`mock`/`latency_ms`، `findings=[]`. `latency_ms` با `time.monotonic()` و `int(round(...))` و همیشه ≥ ۰.
- تست‌ها (همه با `MockVLMClient` یا کلاینت جعلی درون‌حافظه؛ بدون شبکه): موفق با mock → `status=OK`، extraction معتبر، narrative فارسی غیرخالی، `mock is True`، `model == "mock-vlm"`، `latency_ms >= 0`، `model_dump_json()` سالم؛ پاسخ داخل code fence → پارس می‌شود؛ پاسخ خراب بار اول و سالم بار دوم → موفق و دقیقاً ۲ فراخوانی؛ خراب در هر دو → `status=ERROR` با `extraction is None` و `narrative_fa is None`؛ `VLMError` → `status=ERROR` با فقط ۱ فراخوانی؛ `context` در prompt دیده می‌شود؛ bytes خالی → `ValueError`.
- اسناد + کامیت `feat: add layer 3 VLM analysis`.

### دستورالعمل دقیق H6 — `.env.example` + جمع‌بندی قدم ۳ (انجام‌شده)

- ساخت `.env.example` با ۶ متغیر `FRAUDGUARD_VLM_*` (مقادیر نمونه و توضیح کوتاه؛ بدون کلید واقعی).
- همگام‌سازی ۴ سند با کد واقعی: امضای `VLMClient.complete`/`OpenAICompatibleVLMClient`/`MockVLMClient`/`layer3_vlm.analyze`، فیلدهای `Layer3Report`/`InvoiceExtraction`/`InvoiceItem`، تنظیمات `vlm_*`، وابستگی `openai`؛ نسخه `ARCHITECTURE.md` به 0.4.
- ثبت ADR-019 در صورت وجود تصمیم ضمنی جدید (مثل ساختار sidecar، مدل خصوصی پاسخ، قاعده ترمیم).
- علامت ✅ قدم ۳ در `PROGRESS.md` و جدول نمای کلی؛ نوشتن نقشه ویژگی‌های قدم ۴ (`I1..`) در `HANDOFF.md` §۶.
- کامیت `docs: close step 3 and plan step 4`.

## ۶.۱. نقشه ویژگی‌های قدم ۴ (وضعیت در `PROGRESS.md`)

> قدم ۴: لایه ۴ (ممیزی ریاضی/شمسی) + امتیاز تطبیقی + گزارش فارسی + Orchestrator. WIP=1؛ شروع از I1.

| # | ویژگی | خروجی | تست |
|---|---|---|---|
| I1 | `persian.py`: نرمال‌سازی ارقام/حروف فارسی-عربی-لاتین، پارس مبلغ (`Decimal`) و تاریخ شمسی/میلادی (`jdatetime`/`datetime`)، قالب‌بندی فارسی | `persian.py` + وابستگی `jdatetime` | `test_persian.py` | ✅ Done |
| I2 | قرارداد لایه ۴ و گزارش نهایی + تنظیمات وزن/آستانه | `schemas.py` (`RiskLevel`, `Decision`, `Layer4Report`, `AnalysisReport`)، `config.py` | `test_schemas.py`, `test_config.py` | ✅ Done |
| I3 | ممیزی ریاضی و تاریخ: جمع ردیف‌ها، `line_total = quantity × unit_price`، مقادیر منفی/صفر، اختلاف با `declared_total`، اعتبار تاریخ شمسی/آینده/قدیمی | `layers/layer4_audit.py` + یافته‌های `L4_*` | `test_layer4_audit.py` | ✅ Done |
| I4 | امتیازدهی تطبیقی: وزن پایه/متادیتای سالم/پاک‌شده، بازنرمال‌سازی در خطای لایه، پنالتی تکراری و تاری، سطح ریسک و تصمیم | `scoring.py` | `test_scoring.py` | ✅ Done |
| I5 | گزارش فارسی قطعی (`ReportComposer`): همه اعداد از خروجی لایه ۴/امتیازدهی، بدون محاسبه در متن | `report.py` | `test_report.py` | ✅ Done |
| I6 | Orchestrator: اجرای لایه‌های ۰ تا ۴، خطای نرم هر لایه، زمان هر لایه، آرشیو، `AnalysisReport`؛ جمع‌بندی اسناد قدم ۴ | `pipeline.py`, `test_pipeline_e2e.py` | E2E با mock | ✅ Done |

**اصول مشترک قدم ۴:** همه محاسبات با `Decimal`؛ تاریخ فقط با `jdatetime`؛ هیچ عددی در روایت VLM محاسبه نمی‌شود؛ خطای هر لایه وزنش را صفر و بقیه را بازنرمال می‌کند؛ هیچ تستی شبکه نمی‌زند.

## ۶.۲. نقشه ویژگی‌های قدم ۵ (وضعیت در `PROGRESS.md`)

> قدم ۵: داشبورد Streamlit (دو تب کارشناس/آزمایشگاه) + ۳ نمونه دمو + README. WIP=1؛ J1، J2، J3، J3-fix و J3-fix-2 (ADR-028) کامل، README عمومی نوشته شد و پروژه تا همین‌جا روی GitHub (`mvp-vision`) پوش شد. **قبل از J4 ابتدا اصلاحات `docs/PENDING_FIXES.md` (P0: جلوگیری از approve اشتباه؛ P1: تفکیک جمع/مالیات/قابل پرداخت؛ P2: پاس دوم رونویسی ارقام) انجام شود.** هیچ تستی شبکه نمی‌زند و `run_analysis` با mock یا کلاینت اسکریپت‌شده اجرا می‌شود.

| # | ویژگی | خروجی | تست | وضعیت |
|---|---|---|---|---|
| J1 | اسکلت Streamlit: وابستگی `streamlit`، `.streamlit/config.toml` تم تیره، چیدمان RTL و فونت وزیرمتن (CDN با fallback وزیرمتن/Tahoma)، هدر «ابزار کمک‌تصمیم» | `app.py`, `.streamlit/config.toml`, `pyproject.toml`, `requirements.txt` | `test_config.py`/`test_smoke.py` به‌روز (۳ تست جدید) | ✅ Done |
| J2 | تب کارشناس: آپلود فایل یا انتخاب نمونه، ساخت `AnalysisRequest` و `Settings`، اجرای `pipeline.run_analysis`، کارت تصمیم/امتیاز، خلاصه فارسی، ۳ یافته اصلی، overlay قرمز | `app.py` (helperهای خالص جدا) | `test_app.py` — ۱۴ تست (مجموع ۳۵۴ passed) | ✅ Done |
| J3 | تب آزمایشگاه + سایدبار: JSON خام، جدول EXIF، heatmap تلفیقی، جدول hotspot، وزن‌های استفاده‌شده، مدل/زمان هر لایه، سوابق تکراری آرشیو، تنظیم `mock_mode`/provider/مدل/کلید (فقط حافظه سشن)/آستانه‌ها؛ حذف اطلاعات ادعای اختیاری از UI و بازطراحی ظاهر داشبورد (ADR-026) | `app.py` | `test_app.py` — ۲۲ تست (مجموع ۳۶۲ passed + ۱ deselected) | ✅ Done (سایدبار در J3-fix حذف شد) |
| J3-fix | بازخورد کاربر (ADR-027): لاگ‌گیری چرخشی امن + redaction، خواندن `.env` در داشبورد، پیام دقیق متغیرهای غایب VLM، حذف سایدبار/تنظیمات، نوار حالت فقط‌خواندنی، حکم صریح + همه دلایل، expander «لاگ سیستم»، تست‌های واقعی‌تر | `logs.py`, `config.py`, `pipeline.py`, `layer3_vlm.py`, `openai_compatible.py`, `app.py`, `.gitignore` | `test_logs.py` — ۴ تست؛ `test_app.py` — ۲۰ تست (مجموع ۳۶۶ passed + ۱ deselected) | ✅ Done |
| J3-fix-2 | سخت‌گیری صنعت بیمه (ADR-028): کف حکم REJECT برای یافته HIGH سه کد تناقض عددی با حفظ امتیاز/سطح وزنی، برچسب «نشانه احتمال دست‌کاری مبلغ در سند»، کالیبراسیون L2 (آستانه مطلق ۰٫۴۵/حداقل امتیاز ۴۰/سقف ۳/حذف p97)، نرمال‌سازی مبالغ VLM با `parse_money`، context بدون شمارش، `report.json` + لاگ شواهد، gitignore کردن `tdata/` | `scoring.py`, `layer4_audit.py`, `layer3_vlm.py`, `layer2_pixel.py`, `fusion.py`, `pipeline.py`, `.gitignore` | `test_scoring.py`, `test_layer4_audit.py`, `test_layer3_vlm.py`, `test_pixel.py`, `test_layer2_pixel.py`, `test_pipeline_e2e.py` (مجموع ۳۷۸ passed + ۱ deselected) | ✅ Done |
| J4 | ۳ نمونه دمو ساختگی با PIL + اسکریپت بازتولیدپذیر: سالم، ادیت‌شده با نشانه فتوشاپ، ردشده از واتساپ/تکراری | `scripts/make_demo_samples.py`, `samples/` | `test_demo_samples.py` (E2E mock روی نمونه‌ها) | ⬜ **بعدی** |
| J5 | `README.md`: معرفی، معماری، دستور نصب/اجرا (mock و provider واقعی)، اسکرین‌شات، محدودیت‌ها | `README.md` | — | ⬜ |
| J6 | جمع‌بندی اسناد قدم ۵، کالیبراسیون آستانه تاری/همینگ با نمونه‌ها (در صورت نیاز ADR جدید) و بازبینی نهایی | `docs/` | — | ⬜ |

**اصول مشترک قدم ۵:** هیچ تستی شبکه نمی‌زند و `app.py` در تست‌ها با mock یا کلاینت اسکریپت‌شده/جایگزین اجرا می‌شود؛ مسیر آرتیفکت/آرشیو در دمو زیر `data/` و `artifacts/` (gitignore) و لاگ‌ها زیر `logs/` (gitignore) هستند؛ کلید API فقط از `.env`/محیط خوانده می‌شود و هرگز در گیت/لاگ/HTML/JSON گزارش نوشته نمی‌شود (redaction در `logs.py`)؛ هیچ محاسبه عددی جدیدی در UI انجام نمی‌شود و اعداد نمایشی از `AnalysisReport` می‌آیند.

## ۷. قواعد ثابت سشن‌ها

- فقط قدم/ویژگی درخواست‌شده پیاده می‌شود؛ جلوتر نرو. WIP limit = 1 (ADR-016).
- در پایان هر ویژگی: تست سبز → به‌روزرسانی `PROGRESS.md` و `HANDOFF.md` → یک کامیت با پیام Conventional Commits و بدنه توضیحی.
- در پایان هر قدم هر ۴ سند به‌روز می‌شوند؛ بدون استثنا.
- هیچ قرارداد داده‌ای بدون ثبت در `schemas.py` بین لایه‌ها رد نمی‌شود.
- تست‌ها هرگز به شبکه وابسته نیستند؛ تست واقعی provider با marker `integration` و skip می‌شود.
- تصمیم جدید = ADR جدید در `DECISIONS.md`.
