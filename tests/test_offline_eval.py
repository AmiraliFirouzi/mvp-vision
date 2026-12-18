"""Tests for the offline/classical diagnostic evaluator (ADR-092)."""

from __future__ import annotations

import ast
import importlib.util
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fraudguard.offline_eval import (
    SCHEMA_VERSION,
    collect_image_paths,
    evaluate_inputs,
)

ROOT = Path(__file__).resolve().parents[1]
_TEXTS = [
    "Hospital Invoice",
    "Patient Name: Sara Mohammadi",
    "National ID: 1234567890",
    "Doctor: Ali Rezaei",
    "Service: Visit",
    "Date: 1405/09/26",
    "Total: 250000",
    "Insurance: 200000",
]


def _font(size: int = 28) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _doc_png(*, tamper: bool) -> bytes:
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    for index, text in enumerate(_TEXTS):
        if tamper and index == 1:
            rng = np.random.default_rng(1)
            patch = np.full((56, 700, 3), 255, dtype=np.float64)
            patch = np.clip(patch + rng.normal(0, 9, size=patch.shape), 0, 255)
            image.paste(Image.fromarray(patch.astype(np.uint8)), (35, y - 8))
            draw = ImageDraw.Draw(image)
            draw.text((45, y), text, font=_font(42), fill=(10, 40, 150))
        else:
            draw.text((45, y), text, font=_font(28), fill=(20, 20, 20))
        y += 68
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _write_docs(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "01_clean.png").write_bytes(_doc_png(tamper=False))
    (folder / "02_clean_copy.png").write_bytes(_doc_png(tamper=False))
    (folder / "03_tampered.png").write_bytes(_doc_png(tamper=True))
    return folder


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "evaluate_offline", ROOT / "scripts" / "evaluate_offline.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_collect_image_paths_expands_dirs_deterministically(tmp_path: Path) -> None:
    (tmp_path / "b.JPG").write_bytes(b"x")
    (tmp_path / "a.png").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("ignore", encoding="utf-8")
    sub = tmp_path / "nested"
    sub.mkdir()
    (sub / "c.jpeg").write_bytes(b"x")
    (sub / "d.gif").write_bytes(b"x")

    assert [p.name for p in collect_image_paths([tmp_path])] == [
        "a.png",
        "b.JPG",
        "c.jpeg",
    ]
    explicit = tmp_path / "a.png"
    assert collect_image_paths([explicit]) == [explicit]


def _repo_runtime_snapshot() -> dict[str, tuple[int, int]]:
    snapshot: dict[str, tuple[int, int]] = {}
    for base in (ROOT / "data", ROOT / "artifacts"):
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_file():
                stat = path.stat()
                snapshot[str(path)] = (stat.st_mtime_ns, stat.st_size)
    return snapshot


def test_evaluate_inputs_summary_and_offline_outputs(tmp_path: Path) -> None:
    folder = _write_docs(tmp_path / "docs")
    before = _repo_runtime_snapshot()

    result = evaluate_inputs([folder])

    assert result["schema_version"] == SCHEMA_VERSION
    assert result["mode"] == "offline_classical_diagnostic"
    assert "no accuracy claim" in result["note"]
    summary = result["summary"]
    assert summary["files_total"] == 3
    assert summary["files_read_ok"] == 3
    assert summary["files_with_errors"] == 0
    assert sum(summary["layer_statuses"]["layer2"].values()) == 3
    assert {
        "pixel_ela",
        "pixel_srm",
        "pixel_erasure",
        "pixel_copy_move",
        "pixel_resampling",
    } <= set(summary["detector_statuses"])
    assert summary["line_consistency_candidates"] >= 1
    assert any(
        key.startswith("2:L2_LINE_CONSISTENCY:") for key in summary["findings_by_code_severity"]
    )
    assert set(summary["public_statuses"]) >= {"CONTENT_REVIEW_REQUIRED"}
    assert set(summary["priorities"]) <= {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
    assert summary["metadata_states"].get("stripped_unknown") == 3
    assert result["by_variant"]["orig"]["files_total"] == 3
    records = result["files"]
    clean = next(r for r in records if r["file"] == "01_clean.png")
    tampered = next(r for r in records if r["file"] == "03_tampered.png")
    assert clean["line_consistency"]["candidate_count"] == 0
    assert clean["layer1"]["metadata_state"] == "stripped_unknown"
    assert clean["layer2"]["pixel_risk"] == 0.0
    assert clean["offline_policy"]["content_checked"] is False
    assert clean["offline_policy"]["public_status"] == "CONTENT_REVIEW_REQUIRED"
    assert "auxiliary_evidence_ids" in clean["offline_policy"]
    assert "files_with_auxiliary_evidence" in summary
    assert clean["metadata_summary"]["file_structure"]["format"] == "PNG"
    assert tampered["line_consistency"]["candidate_count"] >= 1
    assert tampered["line_consistency"]["candidates"][0]["bbox"]
    assert "line_consistency" in tampered["durations_ms"]
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    # Isolated evaluator must not touch repository runtime data/artifacts.
    assert _repo_runtime_snapshot() == before


def test_evaluate_inputs_marks_duplicate_and_reports_unreadable(tmp_path: Path) -> None:
    folder = _write_docs(tmp_path / "docs")
    (folder / "04_bad.jpg").write_bytes(b"definitely not an image")

    result = evaluate_inputs([folder])

    summary = result["summary"]
    assert summary["files_total"] == 4
    assert summary["files_read_ok"] == 3
    assert summary["files_with_errors"] == 1
    bad = next(r for r in result["files"] if r["file"] == "04_bad.jpg")
    assert bad["errors"] and "UnreadableImageError" in bad["errors"][0]
    assert "layer0" not in bad
    clean = next(r for r in result["files"] if r["file"] == "01_clean.png")
    duplicate = next(r for r in result["files"] if r["file"] == "02_clean_copy.png")
    assert clean["layer0"]["duplicate_candidates"] == 0
    assert duplicate["layer0"]["duplicate_candidates"] >= 1


def test_evaluate_inputs_empty_directory(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()

    result = evaluate_inputs([empty])

    assert result["files"] == []
    assert result["summary"]["files_total"] == 0
    assert result["summary"]["files_read_ok"] == 0


def test_cli_writes_json_and_returns_expected_status(tmp_path: Path) -> None:
    script = _load_script()
    folder = _write_docs(tmp_path / "docs")
    output = tmp_path / "out" / "offline.json"

    assert script.main([str(folder), "--output", str(output)]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["summary"]["files_total"] == 3
    (folder / "04_bad.jpg").write_bytes(b"not an image")
    assert script.main([str(folder), "--output", str(output)]) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert script.main([str(empty)]) == 2


def test_offline_eval_module_boundaries() -> None:
    forbidden_prefixes = ("fraudguard.vlm", "fraudguard.pipeline")
    for path in (
        ROOT / "src" / "fraudguard" / "offline_eval.py",
        ROOT / "scripts" / "evaluate_offline.py",
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
        for module in imported:
            assert not module.startswith(forbidden_prefixes), (path.name, module)
