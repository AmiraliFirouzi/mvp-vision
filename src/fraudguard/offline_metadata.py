"""Offline-only container/file-structure metadata inspection (no VLM imports).

Extracts objective structural facts from JPEG/PNG bytes (segment/chunk
inventory, quantization-table summary, comment counts, text-chunk keys,
trailing bytes after EOI/IEND) for review/technical display. Values are
metadata-key names and numbers only; no pixel content or PII is added.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

from PIL import Image

from fraudguard.schemas import Finding, Layer1Report, Severity

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MAX_PRIMARY_DATE_DELTA = timedelta(hours=24)
_EXIF_DATE_FIELDS = ("DateTimeOriginal", "DateTimeDigitized", "DateTime")
_XMP_DATE_FIELDS = ("photoshop:DateCreated", "xmp:CreateDate")
_XMP_CREATOR_FIELDS = ("xmp:CreatorTool", "photoshop:CreatorTool")
_IJG_LUMA_TABLE = (
    16, 11, 10, 16, 24, 40, 51, 61,
    12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56,
    14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77,
    24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101,
    72, 92, 95, 98, 112, 100, 103, 99,
)
_CHROMA_SUBSAMPLING_LABELS = {0: "4:4:4", 1: "4:2:2", 2: "4:2:0"}


def _ijg_luma_table(quality: int) -> tuple[int, ...]:
    scale = 5000 // quality if quality < 50 else 200 - 2 * quality
    return tuple(
        max(1, min(255, (value * scale + 50) // 100))
        for value in _IJG_LUMA_TABLE
    )


def _estimate_ijg_quality(luma: list[int]) -> tuple[int, int]:
    """Return nearest IJG quality (1..100) and L1 table distance."""
    if len(luma) != 64:
        return 0, -1
    best_quality = 1
    best_distance: int | None = None
    for quality in range(1, 101):
        table = _ijg_luma_table(quality)
        distance = sum(abs(int(a) - b) for a, b in zip(luma, table, strict=True))
        if best_distance is None or distance < best_distance:
            best_quality = quality
            best_distance = distance
    return best_quality, int(best_distance or 0)


def _jpeg_label(marker: int, payload: bytes) -> str:
    if marker == 0xFE:
        return "jpeg:com"
    if marker == 0xE1:
        if payload.startswith(b"Exif\x00\x00"):
            return "jpeg:app1:exif"
        if (
            payload.startswith(b"http://ns.adobe.com/xap/1.0/")
            or payload.startswith(b"http://ns.adobe.com/xmp/extension/")
            or b"<x:xmpmeta" in payload[:128]
        ):
            return "jpeg:app1:xmp"
    if marker == 0xED and payload.startswith(b"Photoshop 3.0\x00"):
        return "jpeg:app13:photoshop"
    if 0xE0 <= marker <= 0xEF:
        return f"jpeg:app{marker - 0xE0}"
    return f"jpeg:marker_{marker:02x}"


def _jpeg_structure(raw: bytes) -> dict[str, Any]:
    segments: dict[str, int] = {}
    comment_count = 0
    comment_bytes = 0
    position = 2
    length = len(raw)
    scan_start: int | None = None
    eoi_position: int | None = None
    while position + 1 < length:
        if raw[position] != 0xFF:
            break
        while position < length and raw[position] == 0xFF:
            position += 1
        if position >= length:
            break
        marker = raw[position]
        position += 1
        if marker in (0x00, 0xD8):
            break
        if marker == 0xD9:
            eoi_position = position - 2
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if position + 2 > length:
            break
        segment_length = int.from_bytes(raw[position : position + 2], "big")
        if segment_length < 2 or position + segment_length > length:
            break
        payload = raw[position + 2 : position + segment_length]
        position += segment_length
        if marker == 0xDA:
            scan_start = position
            break
        if 0xE0 <= marker <= 0xEF or marker == 0xFE:
            label = _jpeg_label(marker, payload)
            segments[label] = segments.get(label, 0) + 1
            if marker == 0xFE:
                comment_count += 1
                comment_bytes += len(payload)
    if scan_start is not None:
        found = raw.find(b"\xff\xd9", scan_start)
        if found != -1:
            eoi_position = found
    if eoi_position is None:
        eoi_position = raw.rfind(b"\xff\xd9")
    trailing_bytes = max(0, length - (eoi_position + 2)) if eoi_position != -1 else 0
    return {
        "segments": dict(sorted(segments.items())),
        "comment_count": comment_count,
        "comment_bytes": comment_bytes,
        "eoi_found": eoi_position != -1,
        "trailing_bytes": trailing_bytes,
    }


def _png_structure(raw: bytes) -> dict[str, Any]:
    chunks: dict[str, int] = {}
    text_keys: list[str] = []
    position = len(_PNG_SIGNATURE)
    length = len(raw)
    saw_iend = False
    while position + 8 <= length:
        chunk_length = int.from_bytes(raw[position : position + 4], "big")
        chunk_type_bytes = raw[position + 4 : position + 8]
        try:
            chunk_type = chunk_type_bytes.decode("ascii")
        except UnicodeDecodeError:
            break
        if not chunk_type.isalpha():
            break
        data_start = position + 8
        data_end = data_start + chunk_length
        crc_end = data_end + 4
        if crc_end > length:
            break
        data = raw[data_start:data_end]
        position = crc_end
        chunks[chunk_type] = chunks.get(chunk_type, 0) + 1
        if chunk_type == "IEND":
            saw_iend = True
            break
        if chunk_type in {"tEXt", "iTXt", "zTXt"}:
            key_bytes = data.split(b"\x00", 1)[0][:48]
            try:
                key = key_bytes.decode("latin-1")
            except UnicodeDecodeError:
                key = ""
            if key and key not in text_keys:
                text_keys.append(key)
    trailing_bytes = length - position if saw_iend and position < length else 0
    return {
        "chunks": dict(sorted(chunks.items())),
        "text_keys": sorted(text_keys),
        "iend_found": saw_iend,
        "trailing_bytes": trailing_bytes,
    }


def _first_nonempty(mapping: dict[str, str], keys: tuple[str, ...]) -> tuple[str, str]:
    for key in keys:
        value = str(mapping.get(key, "")).strip()
        if value:
            return key, value
    return "", ""


def _parse_exif_datetime(value: str) -> datetime | None:
    try:
        return datetime.strptime(value.strip(), "%Y:%m:%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _parse_xmp_datetime(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _shorten(value: str, limit: int = 120) -> str:
    collapsed = " ".join(value.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1] + "…"


def _normalized_software(value: str) -> str:
    return " ".join(value.strip().casefold().split())


def detect_metadata_conflicts(layer1: Layer1Report) -> list[Finding]:
    """Offline-only EXIF/XMP cross-source conflict facts (weak, uncalibrated).

    Compares EXIF ``Software`` against XMP ``CreatorTool`` and primary EXIF
    creation time against XMP ``CreateDate``/``DateCreated`` when both sides
    exist. Returns at most one ``L1_METADATA_CONFLICT`` MEDIUM finding with
    objective values; never strong evidence and never a fraud/health verdict.
    """
    exif = layer1.exif if isinstance(layer1.exif, dict) else {}
    xmp = layer1.xmp if isinstance(layer1.xmp, dict) else {}
    conflicts: list[dict[str, str]] = []
    detail_parts: list[str] = []

    exif_software = str(exif.get("Software", "")).strip()
    xmp_key, xmp_creator = _first_nonempty(xmp, _XMP_CREATOR_FIELDS)
    if exif_software and xmp_creator:
        left = _normalized_software(exif_software)
        right = _normalized_software(xmp_creator)
        if left and right and left not in right and right not in left:
            exif_short = _shorten(exif_software)
            xmp_short = _shorten(xmp_creator)
            conflicts.append(
                {
                    "type": "software_mismatch",
                    "exif_field": "Software",
                    "exif_value": exif_short,
                    "xmp_field": xmp_key,
                    "xmp_value": xmp_short,
                }
            )
            detail_parts.append(
                f"نرم‌افزار EXIF («{exif_short}») با ابزار سازندهٔ XMP «{xmp_key}» "
                f"(«{xmp_short}») هم‌خوان نیست."
            )

    exif_date_key, exif_date_value = _first_nonempty(exif, _EXIF_DATE_FIELDS)
    xmp_date_key, xmp_date_value = _first_nonempty(xmp, _XMP_DATE_FIELDS)
    if exif_date_value and xmp_date_value:
        exif_dt = _parse_exif_datetime(exif_date_value)
        xmp_dt = _parse_xmp_datetime(xmp_date_value)
        if exif_dt is not None and xmp_dt is not None:
            delta = abs(exif_dt - xmp_dt)
            if delta > _MAX_PRIMARY_DATE_DELTA:
                hours = round(delta.total_seconds() / 3600.0, 1)
                conflicts.append(
                    {
                        "type": "date_mismatch",
                        "exif_field": exif_date_key,
                        "exif_value": _shorten(exif_date_value),
                        "xmp_field": xmp_date_key,
                        "xmp_value": _shorten(xmp_date_value),
                        "delta_hours": str(hours),
                    }
                )
                detail_parts.append(
                    f"زمان {exif_date_key} («{_shorten(exif_date_value)}») با "
                    f"{xmp_date_key} («{_shorten(xmp_date_value)}») حدود {hours} "
                    "ساعت اختلاف دارد."
                )

    if not conflicts:
        return []
    detail_fa = (
        "؛ ".join(detail_parts)
        + " این شاهد کمکی و کالیبره‌نشده است؛ متادیتا می‌تواند توسط ابزارها "
        "بازنویسی یا با منطقهٔ زمانی متفاوت ثبت شود و به‌تنهایی نشانهٔ جعل نیست."
    )
    return [
        Finding(
            code="L1_METADATA_CONFLICT",
            severity=Severity.MEDIUM,
            title_fa="ناهم‌خوانی متادیتای EXIF و XMP",
            detail_fa=detail_fa,
            evidence={
                "method": "offline_metadata_consistency",
                "conflicts": conflicts,
            },
            layer=1,
        )
    ]


def inspect_file_structure(raw: bytes, image_format: str | None = None) -> dict[str, Any]:
    """Return JSON-safe structural metadata facts for JPEG/PNG bytes."""
    fmt = (image_format or "").upper()
    if raw[:2] == b"\xff\xd8":
        fmt = "JPEG"
    elif raw.startswith(_PNG_SIGNATURE):
        fmt = "PNG"
    result: dict[str, Any] = {
        "format": fmt or "UNKNOWN",
        "size_bytes": len(raw),
        "trailing_bytes": 0,
    }
    if fmt == "JPEG":
        try:
            from PIL import JpegImagePlugin

            with Image.open(io.BytesIO(raw)) as image:
                stats: dict[str, object] = {
                    "progressive": bool(
                        image.info.get("progressive")
                        or image.info.get("progression")
                    )
                }
                try:
                    sampling = JpegImagePlugin.get_sampling(image)
                except Exception:
                    sampling = None
                chroma_label = _CHROMA_SUBSAMPLING_LABELS.get(sampling)
                if chroma_label is not None:
                    stats["chroma_subsampling"] = chroma_label
                quantization = getattr(image, "quantization", None)
                if isinstance(quantization, dict):
                    stats["quantization_table_count"] = len(quantization)
                    luma = quantization.get(0)
                    chroma = quantization.get(1)
                    if luma is not None:
                        luma_values = [int(value) for value in luma]
                        stats["luma_quantization_sum"] = int(sum(luma_values))
                        stats["luma_quantization_min"] = int(min(luma_values))
                        stats["luma_quantization_max"] = int(max(luma_values))
                        estimate, distance = _estimate_ijg_quality(luma_values)
                        if distance >= 0:
                            stats["ijg_quality_estimate"] = estimate
                            stats["ijg_table_distance"] = distance
                            stats["ijg_table_matches_standard"] = distance == 0
                    if chroma is not None:
                        chroma_values = [int(value) for value in chroma]
                        stats["chroma_quantization_sum"] = int(sum(chroma_values))
                else:
                    stats["quantization_table_count"] = 0
        except Exception:
            stats = {"quantization_table_count": 0}
        structure = _jpeg_structure(raw)
        result["trailing_bytes"] = int(structure["trailing_bytes"])
        result["jpeg"] = {**stats, **structure}
    elif fmt == "PNG":
        structure = _png_structure(raw)
        result["trailing_bytes"] = int(structure["trailing_bytes"])
        result["png"] = structure
    return result
