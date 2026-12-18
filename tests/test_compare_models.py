"""Offline tests for scripts/compare_vlm_models.py (no network)."""

from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path
from types import ModuleType, SimpleNamespace

from fraudguard.schemas import LayerStatus

ROOT = Path(__file__).resolve().parents[1]


def _load_script() -> ModuleType:
    script_path = ROOT / "scripts" / "compare_vlm_models.py"
    spec = importlib.util.spec_from_file_location("compare_vlm_models", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_report() -> SimpleNamespace:
    return SimpleNamespace(
        public_result=SimpleNamespace(status=SimpleNamespace(value="NO_SIGNIFICANT_SIGNAL")),
        internal_result=SimpleNamespace(
            verdict=SimpleNamespace(value="NO_SIGNIFICANT_SIGNAL"),
            priority=SimpleNamespace(value="LOW"),
            analysis_status=SimpleNamespace(value="COMPLETE"),
        ),
        layer3=SimpleNamespace(status=LayerStatus.OK, latency_ms=12),
        findings=[],
    )


def test_compare_models_runs_all_pairs_with_isolated_archives(tmp_path: Path) -> None:
    script = _load_script()
    image_a = tmp_path / "a.jpg"
    image_b = tmp_path / "b.jpg"
    image_a.write_bytes(b"image-a")
    image_b.write_bytes(b"image-b")
    secret = "custom-compare-secret-12345"
    calls: list[dict[str, object]] = []

    def fake_runner(
        request: object,
        *,
        settings: object,
        run_id: str,
        today: date | None = None,
    ) -> SimpleNamespace:
        calls.append(
            {
                "model": settings.vlm_model,
                "mock_mode": settings.vlm_mock_mode,
                "typography": settings.vlm_typography_check,
                "store_raw_vlm": settings.store_raw_vlm,
                "run_id": run_id,
                "archive_path": settings.archive_path,
                "api_key": settings.vlm_api_key,
                "file_path": request.file_path,
                "today": today,
            }
        )
        return _fake_report()

    results = script.compare_models(
        [image_a, image_b],
        models=["model-a", "model-b"],
        base_url="https://example.invalid/v1",
        api_key=secret,
        output_dir=tmp_path / "out",
        typography_check=False,
        today=date(2026, 12, 17),
        runner=fake_runner,
    )

    assert len(calls) == 4
    assert [call["model"] for call in calls] == [
        "model-a",
        "model-a",
        "model-b",
        "model-b",
    ]
    assert all(call["mock_mode"] is False for call in calls)
    assert all(call["typography"] is False for call in calls)
    assert all(call["store_raw_vlm"] is False for call in calls)
    assert all(call["api_key"] == secret for call in calls)
    archives = [Path(str(call["archive_path"])) for call in calls]
    assert len(set(archives)) == 4
    assert all(not archive.exists() for archive in archives)
    assert [result["status"] for result in results] == ["ok"] * 4
    assert all(
        result["public_status"] == "NO_SIGNIFICANT_SIGNAL" for result in results
    )
    assert all(
        result["internal_verdict"] == "NO_SIGNIFICANT_SIGNAL"
        for result in results
    )
    assert all("decision" not in result for result in results)
    assert all(result["vlm_raw_path"] is None for result in results)
    assert secret not in json.dumps(results, ensure_ascii=False)


def test_compare_models_raw_vlm_storage_is_opt_in(tmp_path: Path) -> None:
    script = _load_script()
    image = tmp_path / "a.jpg"
    image.write_bytes(b"image-a")
    captured: list[bool] = []

    def fake_runner(
        request: object,
        *,
        settings: object,
        run_id: str,
        today: date | None = None,
    ) -> SimpleNamespace:
        captured.append(settings.store_raw_vlm)
        if settings.store_raw_vlm:
            raw_path = settings.artifacts_dir / run_id / "vlm_raw.json"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text("{}", encoding="utf-8")
        return _fake_report()

    default_results = script.compare_models(
        [image],
        models=["model-a"],
        base_url="https://example.invalid/v1",
        api_key="k",
        output_dir=tmp_path / "out-default",
        runner=fake_runner,
    )
    opt_in_results = script.compare_models(
        [image],
        models=["model-a"],
        base_url="https://example.invalid/v1",
        api_key="k",
        output_dir=tmp_path / "out-opt-in",
        store_raw_vlm=True,
        runner=fake_runner,
    )

    assert captured == [False, True]
    assert default_results[0]["vlm_raw_path"] is None
    assert str(opt_in_results[0]["vlm_raw_path"]).endswith(
        f"{opt_in_results[0]['run_id']}/vlm_raw.json"
    )


def test_compare_models_redacts_runner_errors(tmp_path: Path) -> None:
    script = _load_script()
    image = tmp_path / "a.jpg"
    image.write_bytes(b"image")
    secret = "custom-compare-secret-12345"

    def failing_runner(*args: object, **kwargs: object) -> object:
        raise RuntimeError(f"provider rejected {secret}")

    results = script.compare_models(
        [image],
        models=["model-a"],
        base_url="https://example.invalid/v1",
        api_key=secret,
        output_dir=tmp_path / "out",
        runner=failing_runner,
    )

    assert results[0]["status"] == "error"
    assert secret not in json.dumps(results, ensure_ascii=False)
    assert "***" in str(results[0]["error"])
