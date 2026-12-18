"""Tests for offline-only overlay annotation of line candidates (ADR-102)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from fraudguard.offline_overlay import (
    LINE_BOX_COLOR_BGR,
    annotate_overlay,
)
from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    EvidenceKind,
    Severity,
    VerificationStatus,
)

_AMBER_RGB = (LINE_BOX_COLOR_BGR[2], LINE_BOX_COLOR_BGR[1], LINE_BOX_COLOR_BGR[0])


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
