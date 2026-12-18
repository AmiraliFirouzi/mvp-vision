"""Layer 1: raw-file forensics — EXIF/XMP, binary signatures, messenger heuristic, timestamps.

Metadata stripping is a soft signal (ADR-004); only editor signatures are strong evidence.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError

from fraudguard.imaging import UnreadableImageError, compute_phash, hamming_distance
from fraudguard.schemas import (
    Finding,
    Layer1Report,
    LayerStatus,
    MetadataState,
    Severity,
    TimestampAnomaly,
)

MAX_TIMESTAMP_DELTA = timedelta(hours=24)
MIN_YEAR = 2000
THUMBNAIL_MISMATCH_DISTANCE = 12

_EXIF_TAGS: dict[int, str] = {
    270: "ImageDescription",
    271: "Make",
    272: "Model",
    274: "Orientation",
    282: "XResolution",
    283: "YResolution",
    296: "ResolutionUnit",
    305: "Software",
    306: "DateTime",
    315: "Artist",
    316: "HostComputer",
    36864: "ExifVersion",
    36867: "DateTimeOriginal",
    36868: "DateTimeDigitized",
    40961: "ColorSpace",
    40962: "PixelXDimension",
    40963: "PixelYDimension",
    42035: "LensMake",
    42036: "LensModel",
}
_TIMESTAMP_FIELDS = ("DateTimeOriginal", "DateTimeDigitized", "DateTime")
_EXIF_IFD = 0x8769

_EDITOR_MARKERS: tuple[str, ...] = (
    "Adobe Photoshop",
    "Photoshop 3.0",
    "8BIM",
    "Adobe_CM",
    "Adobe Illustrator",
    "Affinity Photo",
    "Affinity Designer",
    "Affinity Publisher",
    "GIMP",
    "Krita",
    "Inkscape",
    "CorelDRAW",
    "Corel PHOTO-PAINT",
    "Canva",
    "Photopea",
    "Pixlr",
    "Snapseed",
    "PicsArt",
    "Lightroom",
    "PhotoScape",
    "Luminar",
    "Topaz",
    "Windows Photo",
    "Paint.NET",
    "com.microsoft.invismark.1",
)
_EDIT_ACTIONS: frozenset[str] = frozenset(
    {
        "saved",
        "edited",
        "converted",
        "derived",
        "cropped",
        "resized",
        "rotated",
        "flipped",
        "filtered",
        "formatted",
        "retouched",
        "updated",
        "version updated",
        "orientation changed",
        "color mode changed",
        "composited",
    }
)
_MESSENGER_BINARY_MARKERS: tuple[str, ...] = ("WhatsApp",)
_MESSENGER_FILENAME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("WhatsApp filename", re.compile(r"^IMG-.*-WA\d*", re.IGNORECASE)),
    ("Telegram filename", re.compile(r"^photo_\d{4}-\d{2}-\d{2}", re.IGNORECASE)),
)

_XMP_NAMESPACES: dict[str, str] = {
    "http://ns.adobe.com/xap/1.0/": "xmp",
    "http://ns.adobe.com/xap/1.0/mm/": "xmpMM",
    "http://ns.adobe.com/xap/1.0/sType/ResourceEvent#": "stEvt",
    "http://ns.adobe.com/xap/1.0/sType/ResourceRef#": "stRef",
    "http://ns.adobe.com/photoshop/1.0/": "photoshop",
    "http://ns.adobe.com/camera-raw-settings/1.0/": "crs",
    "http://purl.org/dc/elements/1.1/": "dc",
}
_HISTORY_FIELDS: dict[str, str] = {
    "action": "action",
    "softwareagent": "software_agent",
    "when": "when",
    "instanceid": "instance_id",
}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def analyze(raw: bytes, *, filename: str | None = None) -> Layer1Report:
    exif, xmp, xmp_raw, image_size = _read_exif_and_xmp(raw)
    xmp_history = _parse_xmp_history(xmp_raw)
    edit_events = _edit_history_events(xmp_history)
    regions = _metadata_regions(raw)
    editor_markers, marker_locations = _editor_markers(regions)
    messenger_markers = _messenger_markers(raw, filename, regions=regions)
    state = _metadata_state(
        exif,
        editor_markers,
        messenger_markers,
        history_edited=bool(edit_events),
    )
    anomalies = _timestamp_anomalies(exif)
    dimension_mismatch = _dimension_mismatch(exif, image_size)

    findings: list[Finding] = []
    if editor_markers:
        findings.append(
            Finding(
                code="L1_EDITOR_MARKERS",
                severity=Severity.HIGH,
                title_fa="نشانه نرم‌افزار ویرایش در فایل",
                detail_fa="نشانه‌های نرم‌افزار ویرایش تصویر پیدا شد: " + "، ".join(editor_markers),
                evidence={
                    "markers": editor_markers,
                    "marker_locations": marker_locations,
                },
                layer=1,
            )
        )
    if dimension_mismatch is not None:
        findings.append(
            Finding(
                code="L1_DIMENSION_MISMATCH",
                severity=Severity.MEDIUM,
                title_fa="ناهمخوانی ابعاد اعلام‌شده در EXIF با تصویر",
                detail_fa=(
                    "ابعاد ثبت‌شده در EXIF (عرض "
                    f"{dimension_mismatch['declared_width']} × ارتفاع "
                    f"{dimension_mismatch['declared_height']}) با ابعاد واقعی تصویر (عرض "
                    f"{dimension_mismatch['actual_width']} × ارتفاع "
                    f"{dimension_mismatch['actual_height']}) هماهنگ نیست؛ این می‌تواند "
                    "نشانهٔ تغییر اندازه یا به‌روزنشدن متادیتا باشد."
                ),
                evidence=dimension_mismatch,
                layer=1,
            )
        )
    if edit_events:
        agents = sorted(
            {
                event.get("software_agent", "").strip()
                for event in edit_events
                if event.get("software_agent", "").strip()
            }
        )
        actions = sorted(
            {
                event.get("action", "").strip()
                for event in edit_events
                if event.get("action", "").strip()
            }
        )
        agent_text = f" (نرم‌افزار: {'، '.join(agents)})" if agents else ""
        findings.append(
            Finding(
                code="L1_EDIT_HISTORY",
                severity=Severity.MEDIUM,
                title_fa="تاریخچهٔ ویرایش/ذخیرهٔ مجدد در متادیتای XMP",
                detail_fa=(
                    f"تاریخچهٔ XMP شامل {len(edit_events)} رویداد ویرایش یا ذخیرهٔ مجدد است"
                    f"{agent_text}؛ این شاهد کمکی است و به‌تنهایی جعل را ثابت نمی‌کند."
                ),
                evidence={
                    "event_count": len(edit_events),
                    "actions": actions,
                    "software_agents": agents,
                    "events": edit_events[:5],
                },
                layer=1,
            )
        )
    if state is MetadataState.STRIPPED_MESSENGER:
        findings.append(
            Finding(
                code="L1_METADATA_STRIPPED_MESSENGER",
                severity=Severity.LOW,
                title_fa="متادیتا حذف شده (احتمالاً پیام‌رسان)",
                detail_fa=(
                    "فایل متادیتای دوربین ندارد و نشانه‌های پیام‌رسان دیده می‌شود؛ "
                    "این وضعیت به‌تنهایی نشانه جعل نیست."
                ),
                evidence={"markers": messenger_markers},
                layer=1,
            )
        )
    elif state is MetadataState.STRIPPED_UNKNOWN:
        findings.append(
            Finding(
                code="L1_METADATA_MISSING",
                severity=Severity.MEDIUM,
                title_fa="متادیتای دوربین موجود نیست",
                detail_fa=(
                    "فایل هیچ تگ دوربین (Make/Model) ندارد و نشانه پیام‌رسان هم پیدا نشد."
                ),
                evidence={},
                layer=1,
            )
        )
    for anomaly in anomalies:
        findings.append(
            Finding(
                code="L1_TIMESTAMP_ANOMALY",
                severity=Severity.MEDIUM,
                title_fa="ناهنجاری در زمان‌های فایل",
                detail_fa=anomaly.reason_fa,
                evidence={"field": anomaly.field, "value": anomaly.value},
                layer=1,
            )
        )
    thumbnail = _thumbnail_mismatch(raw)
    if thumbnail is not None:
        main_phash, thumbnail_phash, distance = thumbnail
        findings.append(
            Finding(
                code="L1_THUMBNAIL_MISMATCH",
                severity=Severity.HIGH,
                title_fa="ناهمخوانی تصویر بندانگشتی EXIF با تصویر اصلی",
                detail_fa=(
                    "تصویر بندانگشتی ذخیره‌شده در EXIF با تصویر اصلی هماهنگ نیست "
                    f"(فاصله همینگ {distance} از ۶۴)؛ این نشانه قوی ویرایش تصویر اصلی "
                    "بدون به‌روزرسانی thumbnail است."
                ),
                evidence={
                    "hamming_distance": distance,
                    "main_phash": main_phash,
                    "thumbnail_phash": thumbnail_phash,
                },
                layer=1,
            )
        )

    return Layer1Report(
        status=LayerStatus.WARNING if findings else LayerStatus.OK,
        metadata_state=state,
        exif=exif,
        xmp=xmp,
        xmp_history=xmp_history,
        editor_markers=editor_markers,
        messenger_markers=messenger_markers,
        timestamp_anomalies=anomalies,
        findings=findings,
    )


def _to_text(value: object) -> str:
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value)
    return text.strip("\x00 ")


def _read_exif_and_xmp(
    raw: bytes,
) -> tuple[dict[str, str], dict[str, str], object | None, tuple[int, int]]:
    try:
        with Image.open(io.BytesIO(raw)) as img:
            root_exif = img.getexif()
            exif: dict[str, str] = {}
            for ifd in (root_exif, root_exif.get_ifd(_EXIF_IFD)):
                for tag, name in _EXIF_TAGS.items():
                    value = ifd.get(tag)
                    if value is not None and name not in exif:
                        exif[name] = _to_text(value)
            xmp_raw = img.info.get("xmp")
            if xmp_raw is None:
                for key, value in getattr(img, "text", {}).items():
                    if "xmp" in key.lower():
                        xmp_raw = value
                        break
            image_size = (int(img.width), int(img.height))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise UnreadableImageError(f"cannot read image metadata: {exc}") from exc
    return exif, _parse_xmp(xmp_raw), xmp_raw, image_size


def _thumbnail_mismatch(raw: bytes) -> tuple[str, str, int] | None:
    """Compare the main image pHash with any JPEG thumbnail embedded in EXIF IFD1."""
    try:
        with Image.open(io.BytesIO(raw)) as img:
            ifd1 = img.getexif().get_ifd(-1)
            offset = ifd1.get(0x0201)
            length = ifd1.get(0x0202)
            if (
                not isinstance(offset, int)
                or not isinstance(length, int)
                or offset <= 0
                or length <= 0
            ):
                return None
            blob = img.info.get("exif")
            if not isinstance(blob, (bytes, bytearray)):
                return None
            base = 6 if bytes(blob[:6]) == b"Exif\x00\x00" else 0
            start = base + offset
            end = start + length
            if start < 0 or end > len(blob):
                return None
            thumbnail_bytes = bytes(blob[start:end])
            main_rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
            with Image.open(io.BytesIO(thumbnail_bytes)) as thumbnail_img:
                thumbnail_rgb = np.asarray(thumbnail_img.convert("RGB"), dtype=np.uint8)
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
    ):
        return None
    try:
        main_phash = compute_phash(main_rgb)
        thumbnail_phash = compute_phash(thumbnail_rgb)
    except ValueError:
        return None
    distance = hamming_distance(main_phash, thumbnail_phash)
    if distance <= THUMBNAIL_MISMATCH_DISTANCE:
        return None
    return main_phash, thumbnail_phash, distance


def _parse_xmp(xmp_raw: object) -> dict[str, str]:
    if not xmp_raw:
        return {}
    text = xmp_raw.decode("utf-8", errors="replace") if isinstance(xmp_raw, bytes) else str(xmp_raw)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return {}
    result: dict[str, str] = {}
    for element in root.iter():
        for raw_key, raw_value in element.attrib.items():
            if not raw_key.startswith("{"):
                continue
            uri, _, local = raw_key[1:].partition("}")
            prefix = _XMP_NAMESPACES.get(uri)
            if prefix:
                result[f"{prefix}:{local}"] = _to_text(raw_value)
        if element.text and element.text.strip() and element.tag.startswith("{"):
            uri, _, local = element.tag[1:].partition("}")
            prefix = _XMP_NAMESPACES.get(uri)
            if prefix:
                result[f"{prefix}:{local}"] = _to_text(element.text)
    return result


def _xml_local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _xmp_raw_text(xmp_raw: object) -> str:
    if isinstance(xmp_raw, bytes | bytearray):
        return bytes(xmp_raw).decode("utf-8", errors="replace")
    return str(xmp_raw)


def _parse_xmp_history(xmp_raw: object) -> list[dict[str, str]]:
    """Extract structured ``xmpMM:History`` events (saved/edited/etc.)."""
    if not xmp_raw:
        return []
    text = _xmp_raw_text(xmp_raw)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    events: list[dict[str, str]] = []
    for element in root.iter():
        if _xml_local_name(element.tag).lower() != "history":
            continue
        for item in element.iter():
            if item is element or _xml_local_name(item.tag).lower() != "li":
                continue
            event: dict[str, str] = {}
            for raw_key, raw_value in item.attrib.items():
                field = _HISTORY_FIELDS.get(_xml_local_name(raw_key).lower())
                if field is not None and field not in event:
                    value = _to_text(raw_value)
                    if value:
                        event[field] = value
            for child in item.iter():
                if child is item:
                    continue
                field = _HISTORY_FIELDS.get(_xml_local_name(child.tag).lower())
                if field is None or field in event:
                    continue
                value = _to_text(child.text or "")
                if not value:
                    for raw_key, raw_value in child.attrib.items():
                        if _xml_local_name(raw_key).lower() == field.replace("_", ""):
                            value = _to_text(raw_value)
                            break
                if value:
                    event[field] = value
            if event:
                events.append(event)
    return events


def _edit_history_events(history: list[dict[str, str]]) -> list[dict[str, str]]:
    events: list[dict[str, str]] = []
    for event in history:
        action = " ".join(event.get("action", "").lower().split())
        if action in _EDIT_ACTIONS:
            events.append(event)
    return events


def _jpeg_segment_label(marker: int, payload: bytes) -> str:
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
    return f"jpeg:app{marker - 0xE0}"


def _jpeg_metadata_regions(raw: bytes) -> list[tuple[str, bytes]] | None:
    """Return marker segments, comments and trailing bytes (not scan data)."""
    if len(raw) < 4 or raw[:2] != b"\xff\xd8":
        return None
    regions: list[tuple[str, bytes]] = []
    position = 2
    length = len(raw)
    while position + 1 < length:
        if raw[position] != 0xFF:
            return None
        while position < length and raw[position] == 0xFF:
            position += 1
        if position >= length:
            return None
        marker = raw[position]
        position += 1
        if marker in (0x00, 0xD8):
            return None
        if marker == 0xD9:
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if position + 2 > length:
            return None
        segment_length = int.from_bytes(raw[position : position + 2], "big")
        if segment_length < 2 or position + segment_length > length:
            return None
        payload = raw[position + 2 : position + segment_length]
        position += segment_length
        if marker == 0xDA:
            break
        if 0xE0 <= marker <= 0xEF or marker == 0xFE:
            regions.append((_jpeg_segment_label(marker, payload), payload))
    eoi_position = raw.rfind(b"\xff\xd9")
    if eoi_position != -1 and eoi_position + 2 < length:
        regions.append(("jpeg:trailing", raw[eoi_position + 2 :]))
    return regions


def _png_metadata_regions(raw: bytes) -> list[tuple[str, bytes]] | None:
    """Return non-pixel PNG chunk payloads and trailing bytes (not IDAT)."""
    if not raw.startswith(_PNG_SIGNATURE):
        return None
    header_end = len(_PNG_SIGNATURE)
    if len(raw) < header_end + 12:
        return None
    regions: list[tuple[str, bytes]] = []
    position = header_end
    length = len(raw)
    saw_iend = False
    while position + 8 <= length:
        chunk_length = int.from_bytes(raw[position : position + 4], "big")
        try:
            chunk_type = raw[position + 4 : position + 8].decode("ascii")
        except UnicodeDecodeError:
            return None
        if not chunk_type.isalpha():
            return None
        data_start = position + 8
        data_end = data_start + chunk_length
        crc_end = data_end + 4
        if crc_end > length:
            return None
        payload = raw[data_start:data_end]
        position = crc_end
        if chunk_type == "IEND":
            saw_iend = True
            break
        if chunk_type not in {"IHDR", "IDAT"}:
            regions.append((f"png:{chunk_type}", payload))
    if not saw_iend:
        return None
    if position < length:
        regions.append(("png:trailing", raw[position:]))
    return regions


def _metadata_regions(raw: bytes) -> list[tuple[str, bytes]]:
    """Locate metadata containers safely; fall back to whole-file scan on parse failure."""
    if raw[:2] == b"\xff\xd8":
        regions = _jpeg_metadata_regions(raw)
        if regions is not None:
            return regions
    if raw.startswith(_PNG_SIGNATURE):
        regions = _png_metadata_regions(raw)
        if regions is not None:
            return regions
    return [("whole_file", raw)]


def _editor_markers(
    regions: list[tuple[str, bytes]],
) -> tuple[list[str], dict[str, list[str]]]:
    locations: dict[str, list[str]] = {}
    for label, payload in regions:
        lowered = payload.lower()
        for name in _EDITOR_MARKERS:
            if name.lower().encode() in lowered:
                marker_locations = locations.setdefault(name, [])
                if label not in marker_locations:
                    marker_locations.append(label)
    ordered = [name for name in _EDITOR_MARKERS if name in locations]
    return ordered, {name: locations[name] for name in ordered}


def _messenger_markers(
    raw: bytes,
    filename: str | None,
    *,
    regions: list[tuple[str, bytes]] | None = None,
) -> list[str]:
    active_regions = regions if regions is not None else _metadata_regions(raw)
    markers: list[str] = []
    for _label, payload in active_regions:
        lowered = payload.lower()
        for name in _MESSENGER_BINARY_MARKERS:
            if name.lower().encode() in lowered:
                markers.append(name)
    if filename:
        base = Path(filename).name
        for name, pattern in _MESSENGER_FILENAME_PATTERNS:
            if pattern.search(base):
                markers.append(name)
    return sorted(set(markers))


def _dimension_mismatch(
    exif: dict[str, str], image_size: tuple[int, int]
) -> dict[str, int | str] | None:
    try:
        declared_width = int(exif.get("PixelXDimension", "").strip())
        declared_height = int(exif.get("PixelYDimension", "").strip())
    except (TypeError, ValueError):
        return None
    if declared_width <= 0 or declared_height <= 0:
        return None
    actual_width, actual_height = image_size
    orientation = exif.get("Orientation", "").strip()
    if (declared_width, declared_height) == (actual_width, actual_height):
        return None
    if orientation in {"5", "6", "7", "8"} and (declared_width, declared_height) == (
        actual_height,
        actual_width,
    ):
        return None
    return {
        "declared_width": declared_width,
        "declared_height": declared_height,
        "actual_width": actual_width,
        "actual_height": actual_height,
        "orientation": orientation or "unknown",
    }


def _metadata_state(
    exif: dict[str, str],
    editor_markers: list[str],
    messenger_markers: list[str],
    *,
    history_edited: bool = False,
) -> MetadataState:
    if editor_markers or history_edited:
        return MetadataState.EDITED
    if not exif.get("Make") and not exif.get("Model"):
        if messenger_markers:
            return MetadataState.STRIPPED_MESSENGER
        return MetadataState.STRIPPED_UNKNOWN
    return MetadataState.INTACT


def _parse_exif_datetime(value: str) -> datetime | None:
    try:
        return datetime.strptime(value.strip(), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _timestamp_anomalies(exif: dict[str, str]) -> list[TimestampAnomaly]:
    anomalies: list[TimestampAnomaly] = []
    now = datetime.now(UTC).replace(tzinfo=None)
    parsed: dict[str, datetime] = {}
    for name in _TIMESTAMP_FIELDS:
        if name not in exif:
            continue
        value = exif[name]
        moment = _parse_exif_datetime(value)
        if moment is None:
            continue
        parsed[name] = moment
        if moment > now:
            anomalies.append(
                TimestampAnomaly(
                    field=name, value=value, reason_fa="زمان ثبت‌شده در فایل در آینده است."
                )
            )
        elif moment.year < MIN_YEAR:
            anomalies.append(
                TimestampAnomaly(
                    field=name,
                    value=value,
                    reason_fa=f"سال ثبت‌شده ({moment.year}) قدیمی‌تر از حد مجاز است.",
                )
            )
    original = parsed.get("DateTimeOriginal")
    modified = parsed.get("DateTime")
    if original and modified and abs(modified - original) > MAX_TIMESTAMP_DELTA:
        anomalies.append(
            TimestampAnomaly(
                field="DateTime",
                value=exif["DateTime"],
                reason_fa="فاصله زمان ویرایش (DateTime) با زمان عکاسی بیش از ۲۴ ساعت است.",
            )
        )
    return anomalies
