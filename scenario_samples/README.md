# سناریوهای ساختگی تست آفلاین

این پوشه شامل هشت تصویر کاملاً ساختگی و بدون دادهٔ شخصی واقعی است که با اسکریپت `scripts/make_offline_scenarios.py` تولید می‌شوند. برای تست دستی داشبورد آفلاین (`app_no_vlm.py`) می‌توانید هر فایل را در تب «ثبت و پیگیری سند» بارگذاری کنید یا اسکریپت را دوباره اجرا کنید:

```powershell
.\.venv\Scripts\python.exe scripts\make_offline_scenarios.py scenario_samples
```

| فایل | سناریو | رفتار مورد انتظار در نسخهٔ آفلاین |
|---|---|---|
| `clean_camera_baseline.jpg` | سند تمیز با EXIF دوربین، Baseline JPEG کیفیت ۹۲ | متادیتا `INTACT`، بدون یافته/کاندید/hotspot، اولویت `LOW`، پروفایل `Baseline`/`4:2:0`/تخمین IJG=۹۲ (تطابق استاندارد)، وضعیت عمومی «در حال بررسی» و `content_checked=False` |
| `progressive_camera_444.jpg` | سند تمیز Progressive JPEG با زیرنمونه‌برداری `4:4:4` | پروفایل `Progressive`/`4:4:4`/تخمین IJG=۸۸، متادیتای سالم، بدون شاهد قوی/ضعیف، اولویت `LOW` |
| `exif_xmp_conflict.jpg` | EXIF با `Software=Camera Firmware 1.0` و زمان ۲۰۲۵/۰۱/۰۲ در برابر XMP با `CreatorTool=Retouch Studio 2.5` و زمان ۲۰۲۵/۰۱/۰۵ | یافتهٔ `L1_METADATA_CONFLICT` با شدت `MEDIUM` و شاهد ضعیف غیرقوی (`weak_evidence_ids`) و چیپ «ناهم‌خوانی EXIF/XMP: ۱»؛ بدون شاهد قوی |
| `metadata_stripped_messenger.jpg` | JPEG کیفیت ۷۰ بدون EXIF/XMP با نشانگر `WhatsApp` در انتهای فایل | متادیتا `STRIPPED_MESSENGER`، یافتهٔ `L1_METADATA_STRIPPED_MESSENGER` (`LOW`)، `trailing_bytes=8`، تخمین IJG=۷۰، بدون شاهد قوی |
| `font_mismatch_name_line.png` | سند تمیز با یک خط نام دست‌کاری‌شده (فونت بزرگ‌تر/آبی روی وصلهٔ نویزی) | کاندید `L2_LINE_CONSISTENCY` (`MEDIUM` غیرقوی) روی خط ۲، کادر نارنجی روی overlay، اولویت `MEDIUM`، بدون شاهد قوی، `content_checked=False` |
| `paint_erased_patch.jpg` | سند عکاسی‌شده با نویز سنسور و وصلهٔ سفید مسطح روی رقم مبلغ | hotspot `erasure` با امتیاز بالا، یافتهٔ `L2_SUSPICIOUS_REGION` (`HIGH`) و شاهد قوی کلاسیک؛ کاندید کمکی `L2_NOISE_INCONSISTENCY` نیز روی وصلهٔ مسطح بدون اثر در اولویت/شاهد قوی؛ وضعیت عمومی «در حال بررسی» / `CLASSICAL_SUSPICION`، همچنان بدون بررسی محتوا |
| `scanned_clean_paper.jpg` | سند اسکن/عکاسی‌شدهٔ تمیز با نویز یکنواخت پس‌زمینه | بدون یافتهٔ `L2_NOISE_INCONSISTENCY`؛ شاهد قوی خالی، `content_checked=False` |
| `scanned_noisy_patch.jpg` | سند اسکن‌شده با وصلهٔ مستطیلی نویزی‌تر در پس‌زمینه | یافتهٔ `L2_NOISE_INCONSISTENCY` با شدت `MEDIUM` و شاهد `pixel_noise_map` با `auxiliary=True` در `auxiliary_evidence_ids` (نه weak/strong)؛ اولویت `LOW`، وضعیت عمومی «در حال بررسی» و `content_checked=False` |

**محدودیت‌ها:** این تصاویر ساختگی فقط برای تست رفتاری/رگرسیون‌اند و مبنای سنجش دقت واقعی یا کالیبراسیون نیستند؛ در همهٔ خروجی‌ها `content_checked=False` است و سند سالم اعلام نمی‌شود. شناسایی محتوای کد ملی/ارقام فارسی بدون OCR انجام نمی‌شود.
