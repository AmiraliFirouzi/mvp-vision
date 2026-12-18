"""Tests for offline-only overlay annotation of line candidates (ADR-102)."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fraudguard.offline_overlay import (
    HOTSPOT_COLOR_BGR,
    LINE_BOX_COLOR_BGR,
    annotate_overlay,
    render_overlay_preview,
)
from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Hotspot,
    Severity,
    VerificationStatus,
)

_AMBER_RGB = (LINE_BOX_COLOR_BGR[2], LINE_BOX_COLOR_BGR[1], LINE_BOX_COLOR_BGR[0])
_RED_RGB = (
    HOTSPOT_COLOR_BGR[2],
    HOTSPOT_COLOR_BGR[1],
    HOTSPOT_COLOR_BGR[0],
)


def _amber_mask(rgb: np.ndarray) -> np.ndarray:
    return (
        (rgb[:, :, 0] > 200)
        & (rgb[:, :, 1] > 150)
        & (rgb[:, :, 1] < 245)
        & (rgb[:, :, 2] < 90)
    )


def _candidate(
    *,
    bbox: tuple[int, int, int, int] | None = (10, 20, 30, 15),
    line_index: int | None = 7,
) -> EvidenceItem:
    raw_metrics: dict[str, object] = {"candidate_rule": "extreme_geometry"}
    if line_index is not None:
        raw_metrics["line_index"] = line_index
    return EvidenceItem(
        evidence_id="ev-pixel-line-7",
        source="pixel_line_consistency",
        code="L2_LINE_CONSISTENCY",
        status=CheckStatus.FOUND,
        severity=Severity.MEDIUM,
        summary_fa="candidate",
        raw_metrics=raw_metrics,
        bbox=bbox,
        evidence_kind=EvidenceKind.CLASSICAL_IMAGE,
        lineage_id="pixel:line_consistency",
        independence_group="pixel:bbox:(10, 20, 30, 15)",
        verification_status=VerificationStatus.NOT_REQUIRED,
    )


def _blank_overlay(path: Path) -> Path:
    Image.new("RGB", (100, 80), "white").save(path, format="PNG")
    return path


def test_annotate_overlay_draws_amber_box_at_candidate_bbox(tmp_path: Path) -> None:
    overlay = _blank_overlay(tmp_path / "overlay.png")

    drawn = annotate_overlay(overlay, [_candidate()])

    assert drawn == 1
    rgb = np.asarray(Image.open(overlay).convert("RGB"))
    assert tuple(int(value) for value in rgb[20, 10]) == _AMBER_RGB
    assert tuple(int(value) for value in rgb[34, 39]) == _AMBER_RGB
    assert tuple(int(value) for value in rgb[25, 15]) == (255, 255, 255)


def test_annotate_overlay_clamps_and_skips_invalid_candidates(tmp_path: Path) -> None:
    overlay = _blank_overlay(tmp_path / "overlay.png")

    drawn = annotate_overlay(
        overlay,
        [
            _candidate(bbox=(95, 75, 30, 20), line_index=None),
            _candidate(bbox=None, line_index=2),
            _candidate(bbox=(200, 200, 5, 5), line_index=3),
        ],
    )

    assert drawn == 1
    rgb = np.asarray(Image.open(overlay).convert("RGB"))
    assert tuple(int(value) for value in rgb[75, 95]) == _AMBER_RGB
    assert tuple(int(value) for value in rgb[79, 99]) == _AMBER_RGB


def test_annotate_overlay_no_candidates_keeps_file_and_missing_raises(
    tmp_path: Path,
) -> None:
    overlay = _blank_overlay(tmp_path / "overlay.png")
    before = overlay.read_bytes()

    assert annotate_overlay(overlay, [_candidate(bbox=None)]) == 0
    assert overlay.read_bytes() == before

    with pytest.raises(OSError):
        annotate_overlay(tmp_path / "missing.png", [_candidate()])


def test_render_overlay_preview_keeps_boxes_visible_on_highres_document(
    tmp_path: Path,
) -> None:
    base = tmp_path / "document.png"
    Image.new("RGB", (1240, 1754), "white").save(base, format="PNG")
    hotspot = Hotspot(bbox=(100, 120, 80, 60), score=72.4, method="erasure")
    candidate = _candidate(bbox=(286, 390, 175, 19), line_index=7)

    preview = render_overlay_preview(
        base, hotspots=[hotspot], line_candidates=[candidate]
    )

    rgb = np.asarray(Image.open(io.BytesIO(preview)).convert("RGB"))
    assert rgb.shape[:2] == (1200, 848)
    assert int(_amber_mask(rgb).sum()) > 300
    red_mask = (
        (rgb[:, :, 0] > 200)
        & (rgb[:, :, 1] < 80)
        & (rgb[:, :, 2] < 80)
    )
    assert int(red_mask.sum()) > 300
    # The saved PNG bytes are a valid image (not a JPEG thumbnail).
    assert preview[:8] == b"\x89PNG\r\n\x1a\n"


def test_render_overlay_preview_handles_no_boxes_and_missing_source(
    tmp_path: Path,
) -> None:
    base = tmp_path / "document.png"
    Image.new("RGB", (100, 80), "white").save(base, format="PNG")

    preview = render_overlay_preview(
        base, hotspots=[], line_candidates=[]
    )
    rgb = np.asarray(Image.open(io.BytesIO(preview)).convert("RGB"))
    assert rgb.shape == (80, 100, 3)
    assert not _amber_mask(rgb).any()

    with pytest.raises(OSError):
        render_overlay_preview(tmp_path / "missing.png")
