"""Tests for layer 1: EXIF/XMP extraction, binary markers, messenger heuristic, timestamps."""

import io
import struct

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.imaging import UnreadableImageError
from fraudguard.layers.layer1_metadata import analyze
from fraudguard.schemas import LayerStatus, MetadataState, Severity

XMP_CANVA = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
    b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreatorTool="Canva"/>'
    b"</rdf:RDF></x:xmpmeta>"
)


def _rgb() -> np.ndarray:
    return np.full((32, 32, 3), 120, dtype=np.uint8)


def _jpeg_bytes(exif: Image.Exif | None = None, xmp: bytes | None = None) -> bytes:
    buffer = io.BytesIO()
    kwargs: dict[str, object] = {"format": "JPEG", "quality": 90}
    if exif is not None:
        kwargs["exif"] = exif
    if xmp is not None:
        kwargs["xmp"] = xmp
    Image.fromarray(_rgb()).save(buffer, **kwargs)
    return buffer.getvalue()


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(_rgb()).save(buffer, format="PNG")
    return buffer.getvalue()


def _camera_exif(**extra: str) -> Image.Exif:
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    for tag, value in extra.items():
        exif[int(tag)] = value
    return exif


def test_png_without_metadata_is_stripped_unknown() -> None:
    report = analyze(_png_bytes(), filename="scan.png")

    assert report.metadata_state is MetadataState.STRIPPED_UNKNOWN
    assert report.exif == {}
    assert report.xmp == {}
    assert report.status is LayerStatus.WARNING
    assert [f.code for f in report.findings] == ["L1_METADATA_MISSING"]
    assert report.findings[0].severity is Severity.MEDIUM
    assert report.findings[0].layer == 1
    assert report.model_dump_json()


def test_camera_exif_is_intact() -> None:
    report = analyze(_jpeg_bytes(exif=_camera_exif()), filename="photo.jpg")

    assert report.metadata_state is MetadataState.INTACT
    assert report.exif["Make"] == "Canon"
    assert report.exif["Model"] == "EOS R6"
    assert report.findings == []
    assert report.status is LayerStatus.OK


def test_photoshop_software_marks_edited() -> None:
    exif = _camera_exif(**{"305": "Adobe Photoshop 25.0"})

    report = analyze(_jpeg_bytes(exif=exif), filename="edited.jpg")

    assert report.metadata_state is MetadataState.EDITED
    assert "Adobe Photoshop" in report.editor_markers
    assert [f.code for f in report.findings] == ["L1_EDITOR_MARKERS"]
    assert report.findings[0].severity is Severity.HIGH
    assert report.status is LayerStatus.WARNING


def test_appended_marker_bytes_are_detected() -> None:
    raw = _jpeg_bytes() + b"Adobe Photoshop 7.0"

    report = analyze(raw, filename="plain.jpg")

    assert "Adobe Photoshop" in report.editor_markers
    assert report.metadata_state is MetadataState.EDITED


def test_gimp_marker_is_detected() -> None:
    report = analyze(_png_bytes() + b"GIMP 2.10", filename="x.png")

    assert "GIMP" in report.editor_markers
    assert report.metadata_state is MetadataState.EDITED


def test_paint_net_software_tag_is_detected() -> None:
    exif = _camera_exif(**{"305": "Paint.NET v5.0.12"})

    report = analyze(_jpeg_bytes(exif=exif), filename="paintnet.jpg")

    assert "Paint.NET" in report.editor_markers
    assert report.metadata_state is MetadataState.EDITED
    assert [f.code for f in report.findings] == ["L1_EDITOR_MARKERS"]


def test_paint_net_png_text_chunk_marker_is_detected() -> None:
    report = analyze(
        _png_bytes() + b"tEXtSoftware\x00Paint.NET v4.3.12", filename="paintnet.png"
    )

    assert "Paint.NET" in report.editor_markers
    assert report.metadata_state is MetadataState.EDITED


def test_windows_paint_ai_c2pa_invismark_marker_is_detected() -> None:
    report = analyze(
        _png_bytes() + b"caBXcom.microsoft.invismark.1", filename="paint-ai.png"
    )

    assert "com.microsoft.invismark.1" in report.editor_markers
    assert report.metadata_state is MetadataState.EDITED
    assert [f.code for f in report.findings] == ["L1_EDITOR_MARKERS"]


def test_messenger_filename_without_exif() -> None:
    report = analyze(_jpeg_bytes(), filename="IMG-20250101-WA0001.jpg")

    assert report.metadata_state is MetadataState.STRIPPED_MESSENGER
    assert "WhatsApp filename" in report.messenger_markers
    assert [f.code for f in report.findings] == ["L1_METADATA_STRIPPED_MESSENGER"]
    assert report.findings[0].severity is Severity.LOW


def test_messenger_binary_marker() -> None:
    report = analyze(_jpeg_bytes() + b"WhatsApp", filename=None)

    assert report.metadata_state is MetadataState.STRIPPED_MESSENGER
    assert "WhatsApp" in report.messenger_markers


def test_telegram_filename() -> None:
    report = analyze(_jpeg_bytes(), filename="photo_2025-01-01_10-00-00.jpg")

    assert report.metadata_state is MetadataState.STRIPPED_MESSENGER
    assert "Telegram filename" in report.messenger_markers


def test_xmp_creator_tool_canva() -> None:
    report = analyze(_jpeg_bytes(xmp=XMP_CANVA), filename="canva.jpg")

    assert report.xmp["xmp:CreatorTool"] == "Canva"
    assert report.metadata_state is MetadataState.EDITED
    assert "Canva" in report.editor_markers


def test_timestamp_delta_anomaly() -> None:
    exif = _camera_exif(
        **{"36867": "2025:01:01 10:00:00", "306": "2025:01:03 12:00:00"}
    )

    report = analyze(_jpeg_bytes(exif=exif), filename="delta.jpg")

    assert report.metadata_state is MetadataState.INTACT
    assert [a.field for a in report.timestamp_anomalies] == ["DateTime"]
    assert [f.code for f in report.findings] == ["L1_TIMESTAMP_ANOMALY"]
    assert report.findings[0].severity is Severity.MEDIUM
    assert report.status is LayerStatus.WARNING


def test_future_timestamp_anomaly() -> None:
    exif = _camera_exif(**{"36867": "2999:01:01 10:00:00"})

    report = analyze(_jpeg_bytes(exif=exif), filename="future.jpg")

    assert [a.field for a in report.timestamp_anomalies] == ["DateTimeOriginal"]
    assert "آینده" in report.timestamp_anomalies[0].reason_fa


def test_old_timestamp_anomaly() -> None:
    exif = _camera_exif(**{"36867": "1999:12:31 23:59:59"})

    report = analyze(_jpeg_bytes(exif=exif), filename="old.jpg")

    assert [a.field for a in report.timestamp_anomalies] == ["DateTimeOriginal"]
    assert "1999" in report.timestamp_anomalies[0].reason_fa


def test_close_timestamps_are_not_anomalies() -> None:
    exif = _camera_exif(
        **{"36867": "2025:01:01 10:00:00", "306": "2025:01:01 12:00:00"}
    )

    report = analyze(_jpeg_bytes(exif=exif), filename="ok.jpg")

    assert report.timestamp_anomalies == []
    assert report.findings == []
    assert report.status is LayerStatus.OK


def test_garbage_bytes_raise_unreadable() -> None:
    with pytest.raises(UnreadableImageError):
        analyze(b"definitely not an image", filename="bad.jpg")


def _patterned_rgb(*, invert: bool = False) -> np.ndarray:
    img = Image.new("RGB", (64, 64), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, 30, 30], fill="black")
    draw.rectangle([36, 36, 60, 60], fill="black")
    draw.line([(4, 60), (60, 4)], fill="black", width=3)
    draw.ellipse([20, 20, 44, 44], outline="black", width=2)
    rgb = np.asarray(img, dtype=np.uint8).copy()
    if invert:
        rgb = 255 - rgb
    return rgb


def _jpeg_from_rgb(
    rgb: np.ndarray, *, exif: bytes | None = None, quality: int = 90
) -> bytes:
    buffer = io.BytesIO()
    kwargs: dict[str, object] = {"format": "JPEG", "quality": quality}
    if exif is not None:
        kwargs["exif"] = exif
    Image.fromarray(rgb).save(buffer, **kwargs)
    return buffer.getvalue()


def _tiff_with_thumbnail(
    thumbnail_bytes: bytes, *, make: bytes = b"Canon\x00", model: bytes = b"EOS R6\x00"
) -> bytes:
    entries0 = [(0x010F, 2, len(make), make), (0x0110, 2, len(model), model)]
    ifd0_size = 2 + len(entries0) * 12 + 4
    data_start = 8 + ifd0_size
    data0_len = sum(len(value) for _, _, _, value in entries0)
    ifd1_offset = data_start + data0_len
    ifd1_size = 2 + 3 * 12 + 4
    thumbnail_offset = ifd1_offset + ifd1_size
    out = b"II*\x00" + struct.pack("<I", 8)
    out += struct.pack("<H", len(entries0))
    cursor = data_start
    for tag, typ, count, value in entries0:
        out += struct.pack("<HHI", tag, typ, count) + struct.pack("<I", cursor)
        cursor += len(value)
    out += struct.pack("<I", ifd1_offset)
    for _, _, _, value in entries0:
        out += value
    ifd1 = [
        (0x0103, 3, 1, 6),
        (0x0201, 4, 1, thumbnail_offset),
        (0x0202, 4, 1, len(thumbnail_bytes)),
    ]
    out += struct.pack("<H", len(ifd1))
    for tag, typ, count, value in ifd1:
        out += struct.pack("<HHI", tag, typ, count) + struct.pack("<I", value)
    out += struct.pack("<I", 0)
    out += thumbnail_bytes
    return out


def test_exif_thumbnail_mismatch_is_high_finding() -> None:
    main_rgb = _patterned_rgb()
    thumbnail = _jpeg_from_rgb(_patterned_rgb(invert=True), quality=85)
    exif = b"Exif\x00\x00" + _tiff_with_thumbnail(thumbnail)
    raw = _jpeg_from_rgb(main_rgb, exif=exif)

    report = analyze(raw, filename="thumb_mismatch.jpg")

    assert report.metadata_state is MetadataState.INTACT
    assert [f.code for f in report.findings] == ["L1_THUMBNAIL_MISMATCH"]
    finding = report.findings[0]
    assert finding.severity is Severity.HIGH
    assert finding.layer == 1
    assert finding.evidence["hamming_distance"] > 12
    assert "main_phash" in finding.evidence
    assert "thumbnail_phash" in finding.evidence
    assert report.status is LayerStatus.WARNING


def test_exif_thumbnail_matching_main_image_has_no_finding() -> None:
    main_rgb = _patterned_rgb()
    thumbnail_rgb = np.asarray(
        Image.fromarray(main_rgb).resize((32, 32), Image.Resampling.LANCZOS),
        dtype=np.uint8,
    )
    thumbnail = _jpeg_from_rgb(thumbnail_rgb, quality=85)
    exif = b"Exif\x00\x00" + _tiff_with_thumbnail(thumbnail)
    raw = _jpeg_from_rgb(main_rgb, exif=exif)

    report = analyze(raw, filename="thumb_match.jpg")

    assert report.metadata_state is MetadataState.INTACT
    assert report.findings == []
    assert report.status is LayerStatus.OK
