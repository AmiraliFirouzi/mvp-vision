"""Tests for offline ROI forensic probes (JPEG ghost/grid/periodicity/similarity)."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from fraudguard.pixel.roi_forensics import (
    blockiness_profile,
    component_self_similarity,
    jpeg_ghost_curve,
    local_periodicity,
    probe_image_roi,
)

ROOT = Path(__file__).resolve().parents[1]


def _font(size: int = 24) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _jpeg_rgb(quality: int = 75) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    image = Image.new("RGB", (360, 220), "white")
    draw = ImageDraw.Draw(image)
    for index in range(4):
        draw.text(
            (20, 18 + index * 46),
            f"National ID: 001234567{index}",
            font=_font(22),
            fill=(20, 20, 20),
        )
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    rgb = np.asarray(
        Image.open(io.BytesIO(buffer.getvalue())).convert("RGB"), dtype=np.uint8
    )
    return rgb, (120, 62, 210, 30)


def test_jpeg_ghost_curve_returns_curve_and_argmin() -> None:
    rgb, box = _jpeg_rgb(quality=75)

    result = jpeg_ghost_curve(rgb, box, qualities=(50, 60, 75, 85, 95))

    assert result["qualities"] == [50, 60, 75, 85, 95]
    assert len(result["full_mae"]) == 5
    assert len(result["ink_mae"]) == 5
    assert result["min_full_mae"] == min(result["full_mae"])
    best_index = result["full_mae"].index(result["min_full_mae"])
    assert result["argmin_quality"] == result["qualities"][best_index]
    with pytest.raises(ValueError):
        jpeg_ghost_curve(rgb, (0, 0, 0, 10))
    with pytest.raises(ValueError):
        jpeg_ghost_curve(rgb, box, qualities=(0, 75))


def test_blockiness_periodicity_and_self_similarity_return_bounded_values() -> None:
    rgb, box = _jpeg_rgb(quality=75)

    block = blockiness_profile(rgb, box)
    assert isinstance(block["boundary_contrast_ratio"], float)
    assert len(block["column_phase"]) == 8
    assert len(block["row_phase"]) == 8
    assert block["phase_peak_ratio"] >= 0.0

    periodicity = local_periodicity(rgb, box)
    assert periodicity >= 0.0

    similarity = component_self_similarity(
        rgb, (10, 58, 350, 36), [(10, 12, 350, 36), (10, 105, 350, 36)]
    )
    assert similarity["target_component_count"] > 0
    assert similarity["substantial_component_count"] > 0
    assert 0.0 <= similarity["max_substantial_score"] <= 1.0
    assert 0.0 <= similarity["median_substantial_score"] <= 1.0


def test_probe_image_roi_is_json_safe_and_script_cli_works(tmp_path: Path) -> None:
    rgb, box = _jpeg_rgb(quality=75)
    result = probe_image_roi(rgb, box, ghost_qualities=(60, 75, 90))

    assert result["image_size"] == [360, 220]
    assert result["target_bbox"] == list(box)
    assert result["reference_line_count"] >= 0
    assert result["jpeg_ghost"]["argmin_quality"] in (60, 75, 90)
    json.dumps(result, ensure_ascii=False, allow_nan=False)

    image_path = tmp_path / "probe.jpg"
    Image.fromarray(rgb).save(image_path, format="JPEG", quality=75)
    output = tmp_path / "probe.json"
    spec = importlib.util.spec_from_file_location(
        "roi_forensics_probe", ROOT / "scripts" / "roi_forensics_probe.py"
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert (
        script.main(
            [
                str(image_path),
                "--bbox",
                "120,62,210,30",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["target_bbox"] == [120, 62, 210, 30]
    assert "probe.jpg" not in output.read_text(encoding="utf-8")
    assert script.main([str(tmp_path / "missing.jpg"), "--bbox", "1,2,3,4"]) == 2
