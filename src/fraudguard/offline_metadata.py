"""Offline-only container/file-structure metadata inspection (no VLM imports).

Extracts objective structural facts from JPEG/PNG bytes (segment/chunk
inventory, quantization-table summary, comment counts, text-chunk keys,
trailing bytes after EOI/IEND) for review/technical display. Values are
metadata-key names and numbers only; no pixel content or PII is added.
"""

from __future__ import annotations

import io
from typing import Any

from PIL import Image

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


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
            with Image.open(io.BytesIO(raw)) as image:
                quantization = getattr(image, "quantization", None)
                stats: dict[str, int] = {}
                if isinstance(quantization, dict):
                    stats["quantization_table_count"] = len(quantization)
                    luma = quantization.get(0)
                    chroma = quantization.get(1)
                    if luma is not None:
                        luma_values = [int(value) for value in luma]
                        stats["luma_quantization_sum"] = int(sum(luma_values))
                        stats["luma_quantization_min"] = int(min(luma_values))
                        stats["luma_quantization_max"] = int(max(luma_values))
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
