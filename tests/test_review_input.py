"""Tests for the VLM-B review input builder (evidence package + image sheet)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    EvidencePackage,
    InvoiceExtraction,
    Severity,
    VerificationStatus,
)
from fraudguard.vlm.review_input import (
    build_review_sheet,
    build_review_text,
    collect_review_crops,
    prepare_vlm_review_input,
    stable_review_key,
)


def _png_bytes(
    size: tuple[int, int] = (60, 40), color: str = "white"
) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _rgb(width: int = 160, height: int = 120) -> np.ndarray:
    image = np.full((height, width, 3), 245, dtype=np.uint8)
    image[20:70, 30:90] = (10, 20, 30)
    return image


def _evidence(**overrides: object) -> EvidenceItem:
    payload: dict[str, object] = {
        "evidence_id": "ev-pixel-ela",
        "source": "pixel_ela",
        "code": "L2_DETECTOR_ELA",
        "status": CheckStatus.FOUND,
        "severity": Severity.HIGH,
        "summary_fa": "ناحیه مشکوک",
        "bbox": (30, 20, 60, 50),
        "evidence_kind": EvidenceKind.CLASSICAL_IMAGE,
        "lineage_id": "pixel:ela",
        "independence_group": "pixel:bbox:(30, 20, 60, 50)",
        "verification_status": VerificationStatus.NOT_REQUIRED,
    }
    payload.update(overrides)
    return EvidenceItem.model_validate(payload)


def _package(**overrides: object) -> EvidencePackage:
    payload: dict[str, object] = {
        "analysis_id": "run-review",
        "image_quality": {"blur_score": 100.0, "detector_scores": {"ela": 80.0}},
        "classical_evidence": [_evidence()],
        "missing_checks": ["typography"],
        "analysis_coverage": 0.875,
        "archive_matches": [{"doc_id": "old", "hamming_distance": 3}],
        "audit_checks": [
            {
                "check_name": "items_total",
                "actual_value": "10",
                "expected_value": "12",
                "difference": "-2",
                "tolerance": "1",
                "source_fields": ["extraction.items"],
                "status": "found",
            }
        ],
    }
    payload.update(overrides)
    return EvidencePackage.model_validate(payload)


def test_build_review_text_serializes_package_audit_missing_and_limitations() -> None:
    package = _package(
        classical_evidence=[
            _evidence(limitations_fa="ELA به‌تنهایی اثبات تقلب نیست."),
            _evidence(
                evidence_id="ev-pixel-erasure",
                source="pixel_erasure",
                code="L2_DETECTOR_ERASURE",
                status=CheckStatus.NOT_APPLICABLE,
                severity=Severity.INFO,
                summary_fa="قابل اجرا نبود",
                bbox=None,
                applicable=False,
                applicability_reason_fa="تصویر تخت دیجیتال است",
                limitations_fa="فقط وصله‌های تخت",
            ),
        ]
    )

    text = build_review_text(package)
    payload = json.loads(text)

    assert payload == package.model_dump(mode="json")
    assert payload["analysis_id"] == "run-review"
    assert payload["audit_checks"][0]["check_name"] == "items_total"
    assert payload["audit_checks"][0]["difference"] == "-2"
    assert payload["missing_checks"] == ["typography"]
    assert payload["analysis_coverage"] == 0.875
    assert payload["archive_matches"][0]["doc_id"] == "old"
    assert (
        payload["classical_evidence"][0]["limitations_fa"]
        == "ELA به‌تنهایی اثبات تقلب نیست."
    )
    assert payload["classical_evidence"][1]["applicable"] is False
    assert (
        payload["classical_evidence"][1]["applicability_reason_fa"]
        == "تصویر تخت دیجیتال است"
    )
    assert payload["image_quality"]["detector_scores"] == {"ela": 80.0}


def test_collect_review_crops_clamps_deduplicates_and_skips_outside_boxes() -> None:
    package = _package(
        classical_evidence=[
            _evidence(evidence_id="ev-1", bbox=(30, 20, 60, 50)),
            _evidence(evidence_id="ev-2", bbox=(30, 20, 60, 50)),
            _evidence(evidence_id="ev-3", bbox=(140, 100, 50, 50)),
            _evidence(evidence_id="ev-4", bbox=(200, 200, 10, 10)),
        ]
    )

    crops = collect_review_crops(package, _rgb())

    assert [crop.evidence_id for crop in crops] == ["ev-1", "ev-3"]
    assert crops[0].bbox == (30, 20, 60, 50)
    assert crops[1].bbox == (140, 100, 20, 20)
    assert crops[0].label == "crop:ev-1"


def test_collect_review_crops_respects_max_crops() -> None:
    items = [
        _evidence(evidence_id=f"ev-{index}", bbox=(index * 5, 0, 20, 20))
        for index in range(6)
    ]

    crops = collect_review_crops(
        _package(classical_evidence=items), _rgb(), max_crops=3
    )

    assert [crop.evidence_id for crop in crops] == ["ev-0", "ev-1", "ev-2"]


def test_build_review_sheet_includes_available_panels_and_is_valid_png() -> None:
    rgb = _rgb()
    crops = collect_review_crops(_package(), rgb)

    sheet_png, labels = build_review_sheet(
        rgb,
        overlay_png=_png_bytes(color="red"),
        heatmap_png=_png_bytes(color="blue"),
        crops=crops,
    )

    assert labels == ["original", "overlay", "heatmap", "crop:ev-pixel-ela"]
    assert sheet_png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(sheet_png)) as sheet:
        assert sheet.format == "PNG"
        assert sheet.width > 0
        assert sheet.height > 0
    plain_png, plain_labels = build_review_sheet(rgb, crops=crops)
    assert plain_labels == ["original", "crop:ev-pixel-ela"]
    assert plain_png != sheet_png


def test_prepare_vlm_review_input_uses_existing_files_and_skips_missing(
    tmp_path: Path,
) -> None:
    heatmap_path = tmp_path / "heatmap.png"
    overlay_path = tmp_path / "overlay.png"
    heatmap_path.write_bytes(_png_bytes(color="blue"))
    overlay_path.write_bytes(_png_bytes(color="red"))
    package = _package()

    with_files = prepare_vlm_review_input(
        package=package,
        rgb=_rgb(),
        heatmap_file=heatmap_path,
        overlay_file=overlay_path,
    )

    assert with_files.package is package
    assert with_files.panels == [
        "original",
        "overlay",
        "heatmap",
        "crop:ev-pixel-ela",
    ]
    assert len(with_files.crops) == 1
    assert json.loads(with_files.review_text)["missing_checks"] == ["typography"]
    assert with_files.sheet_png.startswith(b"\x89PNG")

    without_files = prepare_vlm_review_input(
        package=package,
        rgb=_rgb(),
        heatmap_file=tmp_path / "missing-heatmap.png",
        overlay_file=tmp_path / "missing-overlay.png",
    )
    assert without_files.panels == ["original", "crop:ev-pixel-ela"]


def test_stable_review_key_ignores_analysis_id_paths_and_archive_state() -> None:
    package = _package()
    first = stable_review_key(package)
    updated = package.model_copy(
        update={
            "analysis_id": "another-run-id",
            "image_quality": {
                **package.image_quality,
                "heatmap_path": "artifacts/another/heatmap.png",
                "overlay_path": "artifacts/another/overlay.png",
            },
            "classical_evidence": [
                package.classical_evidence[0].model_copy(
                    update={"image_artifact_path": "artifacts/another/overlay.png"}
                )
            ],
        }
    )
    assert stable_review_key(updated) == first

    changed = package.model_copy(
        update={"extraction": InvoiceExtraction(vendor_name="فروشندهٔ دیگر")}
    )
    assert stable_review_key(changed) != first


def test_prepare_vlm_review_input_uses_stable_analysis_id_independent_key() -> None:
    package = _package()
    rgb = _rgb()
    first = prepare_vlm_review_input(package=package, rgb=rgb)
    second = prepare_vlm_review_input(
        package=package.model_copy(update={"analysis_id": "other-analysis"}),
        rgb=rgb,
    )
    assert first.review_key
    assert first.review_key == second.review_key
    assert first.review_key == stable_review_key(package)
    assert len(first.review_key) == 64


def test_prepare_vlm_review_input_handles_corrupt_artifacts(tmp_path: Path) -> None:
    corrupt = tmp_path / "overlay.png"
    corrupt.write_bytes(b"not-an-image")

    result = prepare_vlm_review_input(
        package=_package(), rgb=_rgb(), overlay_file=corrupt
    )

    assert "overlay" not in result.panels
    assert result.sheet_png.startswith(b"\x89PNG")
