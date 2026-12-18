"""Tests for offline-only structural file metadata inspection (ADR-101)."""

from __future__ import annotations

import io
import json
import zlib

from PIL import Image

from fraudguard.offline_metadata import inspect_file_structure


def _jpeg_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (160, 120), "white").save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (160, 120), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _segment(marker: int, payload: bytes) -> bytes:
    return b"\xff" + bytes([marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return (
        len(data).to_bytes(4, "big")
        + chunk_type
        + data
        + crc.to_bytes(4, "big")
    )


def test_jpeg_structure_counts_segments_quantization_and_trailing_bytes() -> None:
    base = _jpeg_bytes()
    comment_payload = b"PRIVATE-COMMENT-VALUE"
    xmp_payload = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta/>"
    raw = (
        base[:2]
        + _segment(0xFE, comment_payload)
        + _segment(0xE1, xmp_payload)
        + _segment(0xE2, b"APP2-PRIVATE")
        + base[2:]
    )
    trailing = b"TRAIL\xff\xd9TAIL"
    raw += trailing

    result = inspect_file_structure(raw, "JPEG")

    assert result["format"] == "JPEG"
    assert result["size_bytes"] == len(raw)
    assert result["trailing_bytes"] == len(trailing)
    jpeg = result["jpeg"]
    assert jpeg["eoi_found"] is True
    assert jpeg["segments"]["jpeg:com"] == 1
    assert jpeg["segments"]["jpeg:app1:xmp"] == 1
    assert jpeg["segments"]["jpeg:app2"] == 1
    assert jpeg["segments"].get("jpeg:app0", 0) >= 1
    assert jpeg["comment_count"] == 1
    assert jpeg["comment_bytes"] == len(comment_payload)
    assert jpeg["quantization_table_count"] >= 1
    assert jpeg["luma_quantization_sum"] > 0
    assert jpeg["luma_quantization_min"] <= jpeg["luma_quantization_max"]
    assert "chroma_quantization_sum" in jpeg
    serialized = json.dumps(result)
    assert "PRIVATE-COMMENT-VALUE" not in serialized
    assert "APP2-PRIVATE" not in serialized
    assert "TRAIL" not in serialized


def test_png_structure_lists_chunks_text_keys_and_trailing_bytes() -> None:
    base = _png_bytes()
    iend_start = base.rfind(b"IEND") - 4
    text_chunk = _png_chunk(b"tEXt", b"Software\x00PRIVATE-PNG-VALUE")
    trailing = b"AFTER-IEND"
    raw = base[:iend_start] + text_chunk + base[iend_start:] + trailing

    result = inspect_file_structure(raw, "PNG")

    assert result["format"] == "PNG"
    assert result["size_bytes"] == len(raw)
    assert result["trailing_bytes"] == len(trailing)
    png = result["png"]
    assert png["iend_found"] is True
    assert png["text_keys"] == ["Software"]
    assert png["chunks"]["IHDR"] == 1
    assert png["chunks"]["IDAT"] >= 1
    assert png["chunks"]["IEND"] == 1
    assert png["chunks"]["tEXt"] == 1
    serialized = json.dumps(result)
    assert "PRIVATE-PNG-VALUE" not in serialized
    assert "AFTER-IEND" not in serialized


def test_unknown_and_malformed_inputs_are_handled_without_crashing() -> None:
    unknown = inspect_file_structure(b"not-an-image")
    assert unknown == {
        "format": "UNKNOWN",
        "size_bytes": len(b"not-an-image"),
        "trailing_bytes": 0,
    }
    empty = inspect_file_structure(b"", None)
    assert empty["format"] == "UNKNOWN"

    truncated_jpeg = inspect_file_structure(b"\xff\xd8\xff\xe0\x00\x10short", None)
    assert truncated_jpeg["format"] == "JPEG"
    assert truncated_jpeg["trailing_bytes"] == 0
    assert truncated_jpeg["jpeg"]["eoi_found"] is False
    assert truncated_jpeg["jpeg"]["quantization_table_count"] == 0
