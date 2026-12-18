"""Optional DocTamper/DTD plugin detector (stage 6 / ADR-077).

The DTD model is an external, pre-trained document-tampering localization
model. It is **not** a dependency of the core environment: this module only
runs an isolated worker script with a separate Python environment (configured
via ``FRAUDGUARD_DOCTAMPER_WORKER_PYTHON`` and
``FRAUDGUARD_DOCTAMPER_MODEL_DIR``), reads its binary mask, and exposes a
strict auxiliary evidence contract for VLM-B/internal review:

``mask_path``, ``integrity_score``, ``largest_component_bbox``,
``tampered_area_ratio``, ``component_count``, ``applicable``, ``limitations``.

The output is never a fraud probability and never affects fusion/policy:
``score=0.0`` and a zero heatmap keep the detector auxiliary. Every failure
(missing model/worker, unsupported non-JPEG input, worker crash, timeout,
invalid JSON/mask) degrades softly to ``applicable=False`` with a Persian
reason and a limitation note; layer 2 maps execution failures (worker crash,
timeout, invalid output) to ``CheckStatus.ERROR`` while disabled, unsupported
format and missing configuration stay ``CheckStatus.NOT_APPLICABLE``.
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from fraudguard.pixel.base import BasePixelForensicsDetector, validate_rgb
from fraudguard.schemas import PixelForensicsResult

logger = logging.getLogger(__name__)

_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAX_ERROR_CHARS = 300


def detect_image_format(data: bytes) -> str | None:
    """Return ``JPEG``/``PNG`` from magic bytes only (None for other data)."""
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    return None

LIMITATIONS_FA = (
    "DTD/DocTamper یک مدل از پیش آموزش‌دیده برای مکان‌یابی دست‌کاری متن در اسناد "
    "(غالباً JPEG با ضرایب DCT) است؛ خروجی آن «ماسک کاندید» کمکی برای VLM-B و تیم "
    "بررسی است و احتمال تقلب یا آستانهٔ قطعی جعل نیست. روی اسناد فارسی/بیمه‌ای "
    "احتمال Domain Shift، مثبت/منفی کاذب و حساسیت به کیفیت JPEG، اسکن مجدد، "
    "فشرده‌سازی شدید و نواحی کوچک وجود دارد؛ مجوز مدل و دیتاست باید پیش از "
    "استقرار تجاری بررسی شود."
)
DISABLED_REASON_FA = (
    "افزونهٔ DocTamper/DTD غیرفعال است (FRAUDGUARD_DOCTAMPER_ENABLED=false)."
)
NOT_CONFIGURED_REASON_FA = (
    "افزونهٔ DocTamper پیکربندی نشده است؛ FRAUDGUARD_DOCTAMPER_MODEL_DIR و "
    "FRAUDGUARD_DOCTAMPER_WORKER_PYTHON باید به مسیرهای معتبر اشاره کنند."
)
FORMAT_REASON_FA = (
    "روش DocTamper/DTD فقط روی تصاویر JPEG با ضرایب DCT قابل اجراست؛ برای این "
    "ورودی (یا بدون بایت اصلی JPEG) قابل اجرا نیست."
)
WORKER_FAILED_REASON_FA = (
    "اجرای worker مدل DocTamper ناموفق بود؛ تحلیل اصلی بدون این شاهد ادامه می‌دهد."
)
WORKER_NOT_APPLICABLE_REASON_FA = (
    "worker مدل DocTamper خروجی قابل اجرا نداد؛ تحلیل اصلی بدون این شاهد ادامه می‌دهد."
)
INVALID_OUTPUT_REASON_FA = (
    "خروجی worker مدل DocTamper نامعتبر بود (JSON یا ماسک ناسازگار)؛ تحلیل اصلی "
    "بدون این شاهد ادامه می‌دهد."
)
TIMEOUT_REASON_FA = (
    "اجرای worker مدل DocTamper از سقف زمان تعیین‌شده بیشتر شد و متوقف شد؛ تحلیل "
    "اصلی بدون این شاهد ادامه می‌دهد."
)


def default_worker_script() -> Path:
    """Return ``scripts/doctamper_worker.py`` relative to the repository root."""
    return Path(__file__).resolve().parents[3] / "scripts" / "doctamper_worker.py"


def _display_path(artifacts_dir: Path, run_id: str, filename: str) -> str:
    base = Path(artifacts_dir.name) if artifacts_dir.is_absolute() else artifacts_dir
    return (base / run_id / filename).as_posix()


def _truncate(text: str, limit: int = _MAX_ERROR_CHARS) -> str:
    cleaned = " ".join(text.split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."


def _mask_statistics(
    binary: np.ndarray, *, min_component_area: int
) -> dict[str, Any]:
    height, width = binary.shape
    total_pixels = max(1, height * width)
    area_ratio = float(binary.sum()) / total_pixels
    component_count = 0
    largest_bbox: list[int] | None = None
    if binary.any():
        count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
        candidates: list[int] = []
        for label in range(1, count):
            area = int(stats[label, cv2.CC_STAT_AREA])
            if area >= min_component_area:
                candidates.append(label)
        component_count = len(candidates)
        if candidates:
            best = max(candidates, key=lambda label: int(stats[label, cv2.CC_STAT_AREA]))
            largest_bbox = [
                int(stats[best, cv2.CC_STAT_LEFT]),
                int(stats[best, cv2.CC_STAT_TOP]),
                int(stats[best, cv2.CC_STAT_WIDTH]),
                int(stats[best, cv2.CC_STAT_HEIGHT]),
            ]
    return {
        "integrity_score": round(1.0 - area_ratio, 6),
        "tampered_area_ratio": round(area_ratio, 6),
        "component_count": component_count,
        "largest_component_bbox": largest_bbox,
    }


def _focus_overlap(
    binary: np.ndarray,
    focus_regions: Mapping[str, Sequence[int]] | None,
) -> list[dict[str, Any]]:
    """Measure mask overlap with caller-provided focus boxes (e.g. amount/date)."""
    if not focus_regions:
        return []
    height, width = binary.shape
    total_mask = max(1, int(binary.sum()))
    overlaps: list[dict[str, Any]] = []
    for field, raw_box in sorted(focus_regions.items()):
        if len(raw_box) != 4:
            continue
        x, y, w, h = (int(value) for value in raw_box)
        left = max(0, x)
        top = max(0, y)
        right = min(width, x + w)
        bottom = min(height, y + h)
        if right <= left or bottom <= top:
            continue
        region = binary[top:bottom, left:right]
        inside = int(region.sum())
        area = max(1, int(region.size))
        overlaps.append(
            {
                "field": str(field),
                "bbox": [left, top, right - left, bottom - top],
                "mask_pixels": inside,
                "region_overlap_ratio": round(inside / area, 4),
                "mask_share": round(inside / total_mask, 4),
            }
        )
    return overlaps


class DocTamperDetector(BasePixelForensicsDetector):
    """Auxiliary external DTD mask detector executed in an isolated worker."""

    name = "doctamper"
    auxiliary = True

    def __init__(
        self,
        *,
        enabled: bool = False,
        model_dir: Path | str | None = None,
        worker_python: Path | str | None = None,
        worker_script: Path | str | None = None,
        source_bytes: bytes | None = None,
        artifacts_dir: Path | str | None = None,
        run_id: str | None = None,
        image_format: str | None = None,
        timeout_seconds: float = 180.0,
        min_component_area: int = 16,
        focus_regions: Mapping[str, Sequence[int]] | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        if isinstance(min_component_area, bool) or min_component_area < 1:
            raise ValueError("min_component_area must be an integer >= 1")
        self.focus_regions = (
            {str(key): list(value) for key, value in focus_regions.items()}
            if focus_regions
            else None
        )
        self.enabled = bool(enabled)
        self.model_dir = Path(model_dir) if model_dir is not None else None
        self.worker_python = (
            Path(worker_python) if worker_python is not None else None
        )
        self.worker_script = (
            Path(worker_script) if worker_script is not None else default_worker_script()
        )
        self.source_bytes = bytes(source_bytes) if source_bytes is not None else None
        self.artifacts_dir = (
            Path(artifacts_dir) if artifacts_dir is not None else None
        )
        self.run_id = run_id
        self.image_format = (
            image_format.strip().upper()
            if isinstance(image_format, str) and image_format.strip()
            else None
        )
        self.timeout_seconds = float(timeout_seconds)
        self.min_component_area = int(min_component_area)

    def _base_metrics(self) -> dict[str, Any]:
        return {
            "method": "doctamper_dtd",
            "model": "DTD-DocTamper",
            "mask_path": None,
            "integrity_score": None,
            "largest_component_bbox": None,
            "tampered_area_ratio": 0.0,
            "component_count": 0,
            "applicable": False,
            "limitations": LIMITATIONS_FA,
            "domain_shift_risk": "high_for_persian_insurance_documents",
            "image_format": self.image_format,
            "min_component_area": self.min_component_area,
            "focus_overlap": [],
        }

    def _not_applicable(
        self,
        rgb: np.ndarray,
        reason: str,
        metrics: dict[str, Any],
        *,
        worker_error: str | None = None,
        failed: bool = False,
    ) -> PixelForensicsResult:
        height, width = rgb.shape[:2]
        if worker_error:
            metrics["worker_error"] = _truncate(worker_error)
        metrics["applicable"] = False
        metrics["execution_failed"] = bool(failed)
        return PixelForensicsResult(
            method=self.name,
            score=0.0,
            heatmap=np.zeros((height, width), dtype=np.float32),
            applicable=False,
            applicability_reason_fa=reason,
            limitations_fa=LIMITATIONS_FA,
            raw_metrics=metrics,
        )

    def _missing_config(self) -> list[str]:
        missing: list[str] = []
        if self.model_dir is None or not self.model_dir.is_dir():
            missing.append("FRAUDGUARD_DOCTAMPER_MODEL_DIR")
        if self.worker_python is None or not self.worker_python.is_file():
            missing.append("FRAUDGUARD_DOCTAMPER_WORKER_PYTHON")
        if self.worker_script is None or not self.worker_script.is_file():
            missing.append("FRAUDGUARD_DOCTAMPER_WORKER_SCRIPT")
        return missing

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        metrics = self._base_metrics()
        height, width = rgb.shape[:2]
        if not self.enabled:
            logger.info("doctamper skipped: disabled")
            return self._not_applicable(rgb, DISABLED_REASON_FA, metrics)
        if self.image_format != "JPEG" or not self.source_bytes:
            logger.info(
                "doctamper not applicable: format=%s source=%s",
                self.image_format,
                bool(self.source_bytes),
            )
            return self._not_applicable(rgb, FORMAT_REASON_FA, metrics)
        if not self.source_bytes.startswith(_JPEG_MAGIC):
            logger.info("doctamper not applicable: source bytes are not JPEG")
            return self._not_applicable(rgb, FORMAT_REASON_FA, metrics)
        missing = self._missing_config()
        if missing:
            metrics["missing_config"] = missing
            logger.warning("doctamper not configured: missing=%s", ",".join(missing))
            return self._not_applicable(rgb, NOT_CONFIGURED_REASON_FA, metrics)

        assert self.model_dir is not None and self.worker_python is not None
        assert self.worker_script is not None
        started = time.perf_counter()
        try:
            with tempfile.TemporaryDirectory(prefix="fg_doctamper_") as temp_dir:
                temp_root = Path(temp_dir)
                input_path = temp_root / "input.jpg"
                output_dir = temp_root / "out"
                output_dir.mkdir(parents=True, exist_ok=True)
                input_path.write_bytes(self.source_bytes)
                command = [
                    str(self.worker_python),
                    str(self.worker_script),
                    "--input",
                    str(input_path),
                    "--output-dir",
                    str(output_dir),
                    "--model-dir",
                    str(self.model_dir),
                ]
                completed = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
                result_path = output_dir / "result.json"
                payload: Any = None
                if result_path.is_file():
                    try:
                        payload = json.loads(result_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        payload = None
                if not isinstance(payload, dict):
                    detail = completed.stderr or completed.stdout or f"exit={completed.returncode}"
                    logger.warning(
                        "doctamper worker produced no valid result json exit=%s",
                        completed.returncode,
                    )
                    return self._not_applicable(
                        rgb,
                        WORKER_FAILED_REASON_FA,
                        metrics,
                        worker_error=detail,
                        failed=True,
                    )
                if payload.get("applicable") is not True:
                    error = str(payload.get("error") or "worker reported not applicable")
                    logger.info("doctamper worker not applicable: %s", _truncate(error))
                    return self._not_applicable(
                        rgb,
                        WORKER_NOT_APPLICABLE_REASON_FA,
                        metrics,
                        worker_error=error,
                        failed=True,
                    )
                if completed.returncode != 0:
                    detail = completed.stderr or f"exit={completed.returncode}"
                    return self._not_applicable(
                        rgb,
                        WORKER_FAILED_REASON_FA,
                        metrics,
                        worker_error=detail,
                        failed=True,
                    )
                mask_name = payload.get("mask_file", "mask.png")
                if (
                    not isinstance(mask_name, str)
                    or not mask_name
                    or Path(mask_name).name != mask_name
                    or not mask_name.lower().endswith(".png")
                ):
                    return self._not_applicable(
                        rgb,
                        INVALID_OUTPUT_REASON_FA,
                        metrics,
                        worker_error="bad mask_file",
                        failed=True,
                    )
                mask_file = output_dir / mask_name
                if not mask_file.is_file():
                    return self._not_applicable(
                        rgb,
                        INVALID_OUTPUT_REASON_FA,
                        metrics,
                        worker_error="missing mask file",
                        failed=True,
                    )
                try:
                    with Image.open(mask_file) as mask_image:
                        mask_array = np.asarray(mask_image.convert("L"))
                except Exception as exc:
                    return self._not_applicable(
                        rgb,
                        INVALID_OUTPUT_REASON_FA,
                        metrics,
                        worker_error=str(exc),
                        failed=True,
                    )
                if mask_array.shape != (height, width):
                    return self._not_applicable(
                        rgb,
                        INVALID_OUTPUT_REASON_FA,
                        metrics,
                        worker_error=(
                            f"mask shape {mask_array.shape} != image {(height, width)}"
                        ),
                        failed=True,
                    )
                binary = (mask_array > 127).astype(np.uint8)
                stats = _mask_statistics(
                    binary, min_component_area=self.min_component_area
                )

                mask_display_path: str | None = None
                if self.artifacts_dir is not None and self.run_id:
                    run_dir = self.artifacts_dir / self.run_id
                    run_dir.mkdir(parents=True, exist_ok=True)
                    destination = run_dir / "doctamper_mask.png"
                    Image.fromarray(binary * 255, mode="L").save(destination, format="PNG")
                    mask_display_path = _display_path(
                        self.artifacts_dir, self.run_id, "doctamper_mask.png"
                    )
                elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000.0)))
                metrics.update(
                    {
                        "applicable": True,
                        "mask_path": mask_display_path,
                        **stats,
                        "focus_overlap": _focus_overlap(binary, self.focus_regions),
                        "worker_duration_ms": payload.get("duration_ms"),
                        "duration_ms": elapsed_ms,
                        "mean_tampered_probability": payload.get(
                            "mean_tampered_probability"
                        ),
                        "dct_source": payload.get("dct_source"),
                        "qt_quality": payload.get("qt_quality"),
                        "device": payload.get("device"),
                        "patch_count": payload.get("patch_count"),
                        "mask_width": width,
                        "mask_height": height,
                    }
                )
                logger.info(
                    "doctamper done components=%d area_ratio=%.4f duration_ms=%d",
                    stats["component_count"],
                    stats["tampered_area_ratio"],
                    elapsed_ms,
                )
                return PixelForensicsResult(
                    method=self.name,
                    score=0.0,
                    heatmap=np.zeros((height, width), dtype=np.float32),
                    applicable=True,
                    limitations_fa=LIMITATIONS_FA,
                    raw_metrics=metrics,
                )
        except subprocess.TimeoutExpired:
            logger.warning("doctamper worker timed out after %.2fs", self.timeout_seconds)
            return self._not_applicable(
                rgb,
                TIMEOUT_REASON_FA,
                metrics,
                worker_error=f"timeout>{self.timeout_seconds}s",
                failed=True,
            )
        except Exception as exc:
            logger.warning(
                "doctamper worker failed: %s: %s",
                type(exc).__name__,
                _truncate(str(exc)),
            )
            return self._not_applicable(
                rgb,
                WORKER_FAILED_REASON_FA,
                metrics,
                worker_error=f"{type(exc).__name__}: {exc}",
                failed=True,
            )
