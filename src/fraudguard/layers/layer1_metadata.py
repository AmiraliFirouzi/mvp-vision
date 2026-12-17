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
    305: "Software",
    306: "DateTime",
    315: "Artist",
    316: "HostComputer",
    36867: "DateTimeOriginal",
    36868: "DateTimeDigitized",
}
_TIMESTAMP_FIELDS = ("DateTimeOriginal", "DateTimeDigitized", "DateTime")
_EXIF_IFD = 0x8769

_EDITOR_MARKERS: tuple[str, ...] = (
    "Adobe Photoshop",
    "Photoshop 3.0",
    "8BIM",
    "Adobe_CM",
    "GIMP",
    "Canva",
    "Photopea",
    "Pixlr",
    "Snapseed",
    "PicsArt",
    "Lightroom",
    "Windows Photo",
    "Paint.NET",
    "com.microsoft.invismark.1",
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
    "http://ns.adobe.com/photoshop/1.0/": "photoshop",
    "http://ns.adobe.com/camera-raw-settings/1.0/": "crs",
}


def analyze(raw: bytes, *, filename: str | None = None) -> Layer1Report:
    exif, xmp = _read_exif_and_xmp(raw)
    editor_markers = _editor_markers(raw)
    messenger_markers = _messenger_markers(raw, filename)
    state = _metadata_state(exif, editor_markers, messenger_markers)
    anomalies = _timestamp_anomalies(exif)

    findings: list[Finding] = []
    if editor_markers:
        findings.append(
            Finding(
                code="L1_EDITOR_MARKERS",
                severity=Severity.HIGH,
                title_fa="نشانه نرم‌افزار ویرایش در فایل",
                detail_fa="نشانه‌های نرم‌افزار ویرایش تصویر پیدا شد: " + "، ".join(editor_markers),
                evidence={"markers": editor_markers},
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


def _read_exif_and_xmp(raw: bytes) -> tuple[dict[str, str], dict[str, str]]:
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
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise UnreadableImageError(f"cannot read image metadata: {exc}") from exc
    return exif, _parse_xmp(xmp_raw)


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


def _editor_markers(raw: bytes) -> list[str]:
    lowered = raw.lower()
    return [name for name in _EDITOR_MARKERS if name.lower().encode() in lowered]


def _messenger_markers(raw: bytes, filename: str | None) -> list[str]:
    lowered = raw.lower()
    markers = [name for name in _MESSENGER_BINARY_MARKERS if name.lower().encode() in lowered]
    if filename:
        base = Path(filename).name
        for name, pattern in _MESSENGER_FILENAME_PATTERNS:
            if pattern.search(base):
                markers.append(name)
    return sorted(set(markers))


def _metadata_state(
    exif: dict[str, str], editor_markers: list[str], messenger_markers: list[str]
) -> MetadataState:
    if editor_markers:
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
