"""Tests for optional robustness variants in the offline diagnostic evaluator (ADR-093)."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from fraudguard.offline_eval import (
    ROBUSTNESS_VARIANTS,
    SUPPORTED_VARIANTS,
    apply_variant,
    evaluate_inputs,
)

ROOT = Path(__file__).resolve().parents[1]


def _sample_image_bytes() -> bytes:
    image = Image.new("RGB", (420, 300), "white")
    draw = ImageDraw.Draw(image)
    for index in range(6):
        y = 35 + index * 38
        draw.rectangle([30, y, 320, y + 10], fill=(20, 20, 20))
        draw.rectangle([30, y + 16, 220, y + 20], fill=(60, 60, 60))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "evaluate_offline", ROOT / "scripts" / "evaluate_offline.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_apply_variant_transforms_and_rejects_unknown() -> None:
    raw = _sample_image_bytes()
    assert apply_variant(raw, "orig") == raw
    jpeg = apply_variant(raw, "jpeg_q60")
    with Image.open(io.BytesIO(jpeg)) as image:
        assert image.format == "JPEG"
        assert image.size == (420, 300)
    half = apply_variant(raw, "downscale_half")
    with Image.open(io.BytesIO(half)) as image:
        assert image.format == "PNG"
        assert image.size == (210, 150)
    messenger = apply_variant(raw, "messenger_like")
    with Image.open(io.BytesIO(messenger)) as image:
        assert image.format == "JPEG"
        assert image.size == (252, 180)
    for variant in ("blur_gaussian", "rotate_small", "brightness_contrast"):
        transformed = apply_variant(raw, variant)
        with Image.open(io.BytesIO(transformed)) as image:
            assert image.format == "PNG"
            assert image.size == (420, 300)
        assert transformed != raw
        assert apply_variant(raw, variant) == transformed
    with pytest.raises(ValueError):
        apply_variant(raw, "unknown")


def test_evaluate_inputs_robustness_variants(tmp_path: Path) -> None:
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "invoice.png").write_bytes(_sample_image_bytes())

    result = evaluate_inputs([folder], variants=ROBUSTNESS_VARIANTS)

    assert result["variants"] == list(SUPPORTED_VARIANTS)
    assert result["summary"]["files_total"] == len(ROBUSTNESS_VARIANTS)
    assert result["summary"]["files_read_ok"] == len(ROBUSTNESS_VARIANTS)
    assert result["summary"]["files_with_errors"] == 0
    assert set(result["by_variant"]) == set(ROBUSTNESS_VARIANTS)
    records = result["files"]
    assert [record["variant"] for record in records] == list(ROBUSTNESS_VARIANTS)
    by_variant = {record["variant"]: record for record in records}
    assert by_variant["orig"]["format"] == "PNG"
    assert (by_variant["orig"]["width"], by_variant["orig"]["height"]) == (420, 300)
    assert by_variant["jpeg_q60"]["format"] == "JPEG"
    assert (by_variant["jpeg_q60"]["width"], by_variant["jpeg_q60"]["height"]) == (
        420,
        300,
    )
    assert by_variant["downscale_half"]["format"] == "PNG"
    assert (
        by_variant["downscale_half"]["width"],
        by_variant["downscale_half"]["height"],
    ) == (210, 150)
    for record in records:
        assert "layer2" in record
        assert "line_consistency" in record
        assert "durations_ms" in record
        assert record["errors"] == []
    json.dumps(result, ensure_ascii=False, allow_nan=False)


def test_evaluate_inputs_rejects_invalid_variants(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        evaluate_inputs([tmp_path], variants=())
    with pytest.raises(ValueError):
        evaluate_inputs([tmp_path], variants=("bogus",))


def test_cli_robustness_flag_includes_variants(tmp_path: Path) -> None:
    script = _load_script()
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "invoice.png").write_bytes(_sample_image_bytes())
    output = tmp_path / "out.json"

    assert script.main([str(folder), "--robustness", "--output", str(output)]) == 0

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["variants"] == list(ROBUSTNESS_VARIANTS)
    assert payload["summary"]["files_total"] == len(ROBUSTNESS_VARIANTS)
    assert np.isfinite(payload["summary"]["line_consistency_candidates"])
