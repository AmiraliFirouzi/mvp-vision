"""Tests for offline-only structural file metadata inspection (ADR-101)."""

from __future__ import annotations

import io
import json
import zlib

from PIL import Image

from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_metadata import (
    detect_metadata_conflicts,
    inspect_file_structure,
)
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_schemas import OfflineAnalysisRequest
from fraudguard.schemas import (
    Layer1Report,
    LayerStatus,
    MetadataState,
    Severity,
)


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


def test_jpeg_structure_reports_compression_profile_facts() -> None:
    baseline = io.BytesIO()
    Image.new("RGB", (160, 120), "white").save(
        baseline, format="JPEG", quality=75
    )
    result = inspect_file_structure(baseline.getvalue(), "JPEG")
    jpeg = result["jpeg"]
    assert jpeg["progressive"] is False
    assert jpeg["chroma_subsampling"] == "4:2:0"
    assert jpeg["ijg_quality_estimate"] == 75
    assert jpeg["ijg_table_distance"] == 0
    assert jpeg["ijg_table_matches_standard"] is True

    progressive = io.BytesIO()
    Image.new("RGB", (160, 120), "white").save(
        progressive, format="JPEG", quality=80, progressive=True, subsampling=0
    )
    progressive_jpeg = inspect_file_structure(
        progressive.getvalue(), "JPEG"
    )["jpeg"]
    assert progressive_jpeg["progressive"] is True
    assert progressive_jpeg["chroma_subsampling"] == "4:4:4"
    assert progressive_jpeg["ijg_quality_estimate"] == 80
    assert progressive_jpeg["ijg_table_matches_standard"] is True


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


def test_metadata_conflicts_detect_software_and_date_mismatch() -> None:
    layer1 = Layer1Report(
        metadata_state=MetadataState.INTACT,
        exif={
            "Software": "Camera Firmware 1.0",
            "DateTimeOriginal": "2025:01:02 10:00:00",
        },
        xmp={
            "xmp:CreatorTool": "Retouch Studio 2.5",
            "photoshop:DateCreated": "2025-01-05T10:00:00Z",
        },
    )

    findings = detect_metadata_conflicts(layer1)

    assert len(findings) == 1
    finding = findings[0]
    assert finding.code == "L1_METADATA_CONFLICT"
    assert finding.severity is Severity.MEDIUM
    assert finding.layer == 1
    conflicts = finding.evidence["conflicts"]
    assert {item["type"] for item in conflicts} == {
        "software_mismatch",
        "date_mismatch",
    }
    date_conflict = next(
        item for item in conflicts if item["type"] == "date_mismatch"
    )
    assert date_conflict["delta_hours"] == "72.0"
    assert "کالیبره‌نشده" in finding.detail_fa
    assert "جعل قطعی" not in finding.detail_fa


def test_metadata_conflicts_ignore_matching_or_small_date_delta() -> None:
    matching = Layer1Report(
        metadata_state=MetadataState.INTACT,
        exif={
            "Software": "Adobe Photoshop 2024",
            "DateTimeOriginal": "2025:01:02 10:00:00",
        },
        xmp={
            "xmp:CreatorTool": "Adobe Photoshop",
            "xmp:CreateDate": "2025-01-03T09:00:00Z",
        },
    )
    assert detect_metadata_conflicts(matching) == []

    empty = Layer1Report(metadata_state=MetadataState.STRIPPED_UNKNOWN)
    assert detect_metadata_conflicts(empty) == []


def test_offline_pipeline_adds_metadata_conflict_as_weak_evidence(
    tmp_path,
) -> None:
    xmp = (
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description rdf:about="" '
        b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        b'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" '
        b'xmp:CreatorTool="Retouch Studio 2.5" '
        b'photoshop:DateCreated="2025-01-05T10:00:00Z"/>'
        b"</rdf:RDF></x:xmpmeta>"
    )
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    exif[305] = "Camera Firmware 1.0"
    exif[306] = "2025:01:02 10:00:00"
    exif[36867] = "2025:01:02 10:00:00"
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), "white").save(
        buffer, format="JPEG", quality=90, exif=exif, xmp=xmp
    )
    settings = OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )

    report = run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=buffer.getvalue()),
        settings=settings,
        run_id="off-meta-conflict",
    )

    conflict_findings = [
        finding
        for finding in report.findings
        if finding.code == "L1_METADATA_CONFLICT"
    ]
    assert len(conflict_findings) == 1
    assert conflict_findings[0].severity is Severity.MEDIUM
    assert report.layer1.status is LayerStatus.WARNING
    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.metadata_summary.metadata_conflicts_count == 1
    evidence = next(
        item
        for item in report.evidence_package.classical_evidence
        if item.code == "L1_METADATA_CONFLICT"
    )
    assert evidence.status.value == "found"
    assert evidence.severity is Severity.MEDIUM
    assert evidence.evidence_id in report.internal_result.weak_evidence_ids
    strong_ids = {
        evidence_id
        for group in report.internal_result.strong_evidence_groups
        for evidence_id in group
    }
    assert evidence.evidence_id not in strong_ids
    assert report.content_checked is False
