"""End-to-end synthetic scenario tests for the offline/VLM-free edition (ADR-109)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from PIL import Image

from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_schemas import OfflineAnalysisRequest
from fraudguard.schemas import LayerStatus, MetadataState, Severity

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_DIR = ROOT / "scenario_samples"
_AMBER_RGB = (255, 200, 0)


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "make_offline_scenarios", ROOT / "scripts" / "make_offline_scenarios.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def scenario_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    script = _load_script()
    folder = tmp_path_factory.mktemp("offline_scenarios")
    generated = script.generate_scenarios(folder)
    return {path.name: path for path in generated}


def _run_scenario(path: Path, tmp_path: Path):
    settings = OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / f"{path.stem}.json",
        log_dir=tmp_path / "logs",
    )
    report = run_offline_analysis(
        OfflineAnalysisRequest(file_path=path),
        settings=settings,
        run_id=f"sc-{path.stem}",
        source="offline_scenario",
    )
    return report, tmp_path / "artifacts" / f"sc-{path.stem}"


def test_clean_camera_baseline_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["clean_camera_baseline.jpg"], tmp_path
    )

    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.metadata_summary.metadata_conflicts_count == 0
    assert report.findings == []
    assert report.line_consistency_candidates == []
    assert report.hotspots == []
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.weak_evidence_ids == []
    assert report.internal_result.auxiliary_evidence_ids == []
    assert report.internal_result.priority.value == "LOW"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False
    jpeg = report.metadata_summary.file_structure["jpeg"]
    assert jpeg["progressive"] is False
    assert jpeg["chroma_subsampling"] == "4:2:0"
    assert jpeg["ijg_quality_estimate"] == 92
    assert jpeg["ijg_table_distance"] == 0
    assert jpeg["ijg_table_matches_standard"] is True
    assert jpeg["trailing_bytes"] == 0


def test_progressive_camera_444_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["progressive_camera_444.jpg"], tmp_path
    )

    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.metadata_summary.metadata_conflicts_count == 0
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.weak_evidence_ids == []
    assert report.internal_result.priority.value == "LOW"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False
    jpeg = report.metadata_summary.file_structure["jpeg"]
    assert jpeg["progressive"] is True
    assert jpeg["chroma_subsampling"] == "4:4:4"
    assert jpeg["ijg_quality_estimate"] == 88
    assert jpeg["ijg_table_matches_standard"] is True


def test_exif_xmp_conflict_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["exif_xmp_conflict.jpg"], tmp_path
    )

    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.layer1.status is LayerStatus.WARNING
    assert report.metadata_summary.metadata_conflicts_count == 1
    conflict = next(
        finding
        for finding in report.findings
        if finding.code == "L1_METADATA_CONFLICT"
    )
    assert conflict.severity is Severity.MEDIUM
    evidence = next(
        item
        for item in report.evidence_package.classical_evidence
        if item.code == "L1_METADATA_CONFLICT"
    )
    assert evidence.status.value == "found"
    assert evidence.severity is Severity.MEDIUM
    assert evidence.raw_metrics.get("method") == "offline_metadata_consistency"
    assert evidence.evidence_id in report.internal_result.weak_evidence_ids
    assert evidence.evidence_id not in report.internal_result.auxiliary_evidence_ids
    assert evidence.evidence_id not in {
        item
        for group in report.internal_result.strong_evidence_groups
        for item in group
    }
    assert report.internal_result.priority.value == "MEDIUM"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False


def test_stripped_messenger_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["metadata_stripped_messenger.jpg"], tmp_path
    )

    assert report.layer1.metadata_state is MetadataState.STRIPPED_MESSENGER
    assert "WhatsApp" in report.layer1.messenger_markers
    codes = {finding.code for finding in report.findings}
    assert "L1_METADATA_STRIPPED_MESSENGER" in codes
    assert report.internal_result.strong_evidence_groups == []
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False
    jpeg = report.metadata_summary.file_structure["jpeg"]
    assert jpeg["ijg_quality_estimate"] == 70
    assert jpeg["ijg_table_distance"] == 0
    assert jpeg["trailing_bytes"] == 8


def test_font_mismatch_name_line_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, run_dir = _run_scenario(
        scenario_files["font_mismatch_name_line.png"], tmp_path
    )

    candidates = report.line_consistency_candidates
    assert candidates
    candidate = next(
        item for item in candidates if item.code == "L2_LINE_CONSISTENCY"
    )
    assert candidate.severity is Severity.MEDIUM
    assert candidate.status.value == "found"
    assert candidate.bbox is not None
    assert candidate.evidence_id in report.internal_result.weak_evidence_ids
    strong_ids = {
        evidence_id
        for group in report.internal_result.strong_evidence_groups
        for evidence_id in group
    }
    assert candidate.evidence_id not in strong_ids
    assert report.internal_result.strong_evidence_groups == []
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.internal_result.priority.value == "MEDIUM"
    assert report.content_checked is False
    overlay = np.asarray(
        Image.open(run_dir / "overlay.png").convert("RGB")
    )
    x, y, _w, _h = candidate.bbox
    assert tuple(int(channel) for channel in overlay[y, x]) == _AMBER_RGB


def test_paint_erased_patch_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["paint_erased_patch.jpg"], tmp_path
    )

    hotspots = report.hotspots
    assert any(
        hotspot.method == "erasure" and hotspot.score >= 60.0
        for hotspot in hotspots
    )
    assert any(
        finding.code == "L2_SUSPICIOUS_REGION"
        and finding.severity is Severity.HIGH
        for finding in report.findings
    )
    assert report.internal_result.strong_evidence_groups
    assert report.layer2.pixel_risk > 0.0
    assert report.public_result.status.value == "CLASSICAL_REVIEW_SUGGESTED"
    assert report.internal_result.verdict.value == "CLASSICAL_SUSPICION"
    assert report.internal_result.priority.value == "MEDIUM"
    assert report.content_checked is False
    erasure = next(
        item
        for item in report.evidence_package.classical_evidence
        if item.source == "pixel_erasure"
    )
    assert erasure.raw_metrics.get("auxiliary", False) is False
    assert "ev-pixel-erasure" in {
        evidence_id
        for group in report.internal_result.strong_evidence_groups
        for evidence_id in group
    }


def test_scanned_clean_paper_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["scanned_clean_paper.jpg"], tmp_path
    )

    codes = {finding.code for finding in report.findings}
    assert "L2_NOISE_INCONSISTENCY" not in codes
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.priority.value == "LOW"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False


def test_scanned_noisy_patch_scenario(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["scanned_noisy_patch.jpg"], tmp_path
    )

    noise_finding = next(
        finding
        for finding in report.findings
        if finding.code == "L2_NOISE_INCONSISTENCY"
    )
    assert noise_finding.severity is Severity.MEDIUM
    assert noise_finding.evidence.get("signal") == "high_noise"
    assert noise_finding.evidence.get("auxiliary") is True
    evidence = next(
        item
        for item in report.evidence_package.classical_evidence
        if item.source == "pixel_noise_map"
    )
    assert evidence.status.value == "found"
    assert evidence.severity is Severity.MEDIUM
    assert evidence.raw_metrics.get("auxiliary") is True
    assert evidence.bbox is not None
    assert evidence.evidence_id in report.internal_result.auxiliary_evidence_ids
    assert evidence.evidence_id not in report.internal_result.weak_evidence_ids
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.priority.value == "LOW"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False


def test_national_id_same_style_edit_scenario_is_conservative(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["national_id_same_style_edit.jpg"], tmp_path
    )

    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.findings == []
    assert report.line_consistency_candidates == []
    assert report.hotspots == []
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.priority.value == "LOW"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False


def test_national_id_different_style_edit_scenario_stays_conservative(
    scenario_files: dict[str, Path], tmp_path: Path
) -> None:
    report, _ = _run_scenario(
        scenario_files["national_id_different_style_edit.jpg"], tmp_path
    )

    assert report.layer1.metadata_state is MetadataState.INTACT
    assert report.findings == []
    assert report.line_consistency_candidates == []
    assert report.hotspots == []
    assert report.internal_result.strong_evidence_groups == []
    assert report.internal_result.priority.value == "LOW"
    assert report.public_result.status.value == "CONTENT_REVIEW_REQUIRED"
    assert report.content_checked is False


def test_scenario_samples_directory_contains_all_scenarios() -> None:
    script = _load_script()
    expected = [name for name, _builder in script.SCENARIO_BUILDERS]
    assert SCENARIO_DIR.is_dir()
    committed = sorted(
        path.name
        for path in SCENARIO_DIR.iterdir()
        if path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )
    assert committed == sorted(expected)
    assert (SCENARIO_DIR / "README.md").is_file()
    assert all((SCENARIO_DIR / name).stat().st_size > 0 for name in expected)
