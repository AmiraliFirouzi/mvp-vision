"""Isolation tests for the standalone classical/VLM-free edition (ADR-098)."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OFFLINE_MODULES = (
    ROOT / "src" / "fraudguard" / "offline_config.py",
    ROOT / "src" / "fraudguard" / "offline_schemas.py",
    ROOT / "src" / "fraudguard" / "offline_policy.py",
    ROOT / "src" / "fraudguard" / "offline_report.py",
    ROOT / "src" / "fraudguard" / "offline_pipeline.py",
    ROOT / "src" / "fraudguard" / "offline_metadata.py",
    ROOT / "src" / "fraudguard" / "offline_overlay.py",
    ROOT / "src" / "fraudguard" / "offline_eval.py",
    ROOT / "src" / "fraudguard" / "pixel" / "roi_forensics.py",
    ROOT / "src" / "fraudguard" / "offline_api.py",
    ROOT / "src" / "fraudguard" / "offline_dashboard_css.py",
    ROOT / "api_no_vlm.py",
    ROOT / "app_no_vlm.py",
)
FORBIDDEN_MODULE_PREFIXES = (
    "fraudguard.vlm",
    "fraudguard.pipeline",
    "fraudguard.api",
    "fraudguard.config",
    "fraudguard.jobs",
    "fraudguard.layers.layer3_vlm",
    "fraudguard.layers.layer4_audit",
    "fraudguard.layers.typography",
    "fraudguard.pixel.text_consistency",
)
FORBIDDEN_IMPORTED_NAMES = frozenset(
    {
        "VLMClient",
        "missing_vlm_fields",
        "vlm_mock_sidecar_dir",
        "run_analysis",
        "Settings",
    }
)
ALLOWED_LAYER_NAMES = frozenset(
    {"layer0_quality", "layer1_metadata", "layer2_pixel"}
)


def test_offline_modules_have_no_vlm_or_config_imports_ast() -> None:
    for path in OFFLINE_MODULES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            names: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
                names = [alias.name for alias in node.names]
            for module in modules:
                assert not module.startswith(FORBIDDEN_MODULE_PREFIXES), (
                    path.name,
                    module,
                )
                if module == "fraudguard.layers":
                    assert set(names) <= ALLOWED_LAYER_NAMES, (path.name, names)
            for name in names:
                assert name not in FORBIDDEN_IMPORTED_NAMES, (path.name, name)
            if isinstance(node, ast.Call):
                func = node.func
                attr = func.attr if isinstance(func, ast.Attribute) else (
                    func.id if isinstance(func, ast.Name) else ""
                )
                assert attr != "run_analysis", path.name


def test_offline_imports_run_and_api_without_vlm_modules_or_network(
    tmp_path: Path,
) -> None:
    script = r"""
import importlib.util
import io
import socket
import sys
import tempfile
from pathlib import Path

def _blocked(*args, **kwargs):
    raise AssertionError("network access attempted")

socket.getaddrinfo = _blocked
socket.create_connection = _blocked

# These pure modules must not even pull fraudguard.config/pipeline/vlm.
import fraudguard.offline_config as offline_config
import fraudguard.offline_metadata as offline_metadata
import fraudguard.offline_overlay as offline_overlay
import fraudguard.offline_policy as offline_policy
import fraudguard.offline_schemas as offline_schemas

assert hasattr(offline_metadata, "inspect_file_structure")
assert hasattr(offline_overlay, "annotate_overlay")

early_forbidden = (
    "fraudguard.vlm",
    "fraudguard.pipeline",
    "fraudguard.api",
    "fraudguard.config",
    "fraudguard.jobs",
    "fraudguard.layers.layer3_vlm",
    "fraudguard.layers.layer4_audit",
    "fraudguard.layers.typography",
    "fraudguard.pixel.text_consistency",
)
for name in list(sys.modules):
    assert not any(
        name == prefix or name.startswith(prefix + ".")
        for prefix in early_forbidden
    ), name

settings = offline_config.OfflineSettings()
assert not any("vlm" in key.lower() for key in settings.model_dump())

import fraudguard.offline_pipeline as offline_pipeline
import fraudguard.offline_api as offline_api
from fraudguard.offline_schemas import OfflineAnalysisRequest

# Load dashboard and API entrypoint modules without executing Streamlit main or uvicorn.
for arg_index, module_name in ((1, "isolated_app_no_vlm"), (2, "isolated_api_no_vlm")):
    spec = importlib.util.spec_from_file_location(module_name, sys.argv[arg_index])
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module_name == "isolated_api_no_vlm":
        assert hasattr(module, "app")

from PIL import Image
buffer = io.BytesIO()
Image.new("RGB", (120, 90), "white").save(buffer, format="PNG")
with tempfile.TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)
    runtime_settings = offline_config.OfflineSettings(
        artifacts_dir=tmp_path / "artifacts",
        archive_path=tmp_path / "data" / "archive.json",
        log_dir=tmp_path / "logs",
    )
    report = offline_pipeline.run_offline_analysis(
        OfflineAnalysisRequest(file_bytes=buffer.getvalue()),
        settings=runtime_settings,
        run_id="isolation-run",
    )
    assert report.content_checked is False
    assert "محتوای سند" in report.public_result.message_fa
    assert "بررسی نشده" in report.public_result.message_fa
    from fastapi.testclient import TestClient
    client = TestClient(offline_api.create_offline_app(runtime_settings))
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 404

late_forbidden = early_forbidden[:3] + early_forbidden[4:]
for name in list(sys.modules):
    assert not any(
        name == prefix or name.startswith(prefix + ".")
        for prefix in late_forbidden
    ), name
print("OK")
"""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("FRAUDGUARD_")
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(ROOT / "app_no_vlm.py"),
            str(ROOT / "api_no_vlm.py"),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip().endswith("OK")
    assert not (tmp_path / ".env").exists()
