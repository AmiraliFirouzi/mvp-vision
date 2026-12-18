"""Tests for the standalone classical/VLM-free FastAPI service (ADR-097)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from fraudguard.archive import PhashArchive
from fraudguard.offline_api import (
    UPLOAD_FORMAT_MESSAGE,
    UPLOAD_INVALID_MESSAGE,
    UPLOAD_REQUIRED_MESSAGE,
    UPLOAD_TOO_LARGE_MESSAGE,
    create_offline_app,
    detect_image_format,
)
from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_schemas import OfflinePublicStatus

AUTH = {"Authorization": "Bearer secret-token"}
_INVALID_ID = "does_not_exist"


def _settings(tmp_path: Path, **overrides: Any) -> OfflineSettings:
    values: dict[str, Any] = {
        "artifacts_dir": tmp_path / "artifacts",
        "archive_path": tmp_path / "data" / "archive.json",
        "log_dir": tmp_path / "logs",
        "internal_api_token": "secret-token",
    }
    values.update(overrides)
    return OfflineSettings(**values)


def _client(settings: OfflineSettings) -> TestClient:
    return TestClient(create_offline_app(settings))


def _image(fmt: str = "PNG") -> bytes:
    image = Image.new("RGB", (360, 260), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, 349, 249], outline="black", width=3)
    for index in range(5):
        y = 55 + index * 30
        draw.line([(30, y), (330, y)], fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def test_health_ready_and_docs_disabled_by_default(tmp_path: Path) -> None:
    client = _client(_settings(tmp_path))
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "mode": "offline_classical_no_vlm",
        "content_checked": False,
    }
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["mode"] == "offline_classical_no_vlm"
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_upload_returns_conservative_public_result_and_internal_report(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    client = _client(settings)
    response = client.post(
        "/v1/offline-analyses",
        files={"file": ("invoice.png", _image(), "image/png")},
        data={"claim_id": " CLM-9 "},
    )

    assert response.status_code == 201
    payload = response.json()
    assert set(payload) == {"status", "message_fa", "analysis_id"}
    analysis_id = payload["analysis_id"]
    assert payload["status"] == OfflinePublicStatus.CONTENT_REVIEW_REQUIRED.value
    assert "محتوای سند" in payload["message_fa"]
    assert "بررسی نشده" in payload["message_fa"]
    assert "سالم" not in payload["message_fa"]
    assert response.headers["location"] == f"/v1/offline-analyses/{analysis_id}/public"

    public = client.get(f"/v1/offline-analyses/{analysis_id}/public")
    assert public.status_code == 200
    assert public.json() == payload

    run_dir = tmp_path / "artifacts" / analysis_id
    assert (run_dir / "report.json").is_file()
    assert (run_dir / "document.png").is_file()
    assert (run_dir / "heatmap.png").is_file()
    assert (run_dir / "overlay.png").is_file()
    entries = PhashArchive(settings.archive_path).entries()
    assert len(entries) == 1
    assert entries[0].doc_id == analysis_id
    assert entries[0].claim_id == "CLM-9"
    assert entries[0].source == "offline_api"

    unauthorized = client.get(f"/internal/v1/offline-analyses/{analysis_id}")
    assert unauthorized.status_code == 401
    wrong = client.get(
        f"/internal/v1/offline-analyses/{analysis_id}",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert wrong.status_code == 401
    internal = client.get(
        f"/internal/v1/offline-analyses/{analysis_id}", headers=AUTH
    )
    assert internal.status_code == 200
    body = internal.json()
    assert body["analysis_id"] == analysis_id
    assert body["mode"] == "offline_classical_no_vlm"
    assert body["content_checked"] is False
    report = body["report"]
    assert report["analysis_id"] == analysis_id
    assert report["content_checked"] is False
    assert report["internal_result"]["verdict"] == "CONTENT_REVIEW_REQUIRED"
    assert report["public_result"]["status"] == payload["status"]
    assert "layer3" not in report and "layer4" not in report
    assert not any("vlm" in key.lower() for key in report)
    assert "secret-token" not in internal.text


def test_internal_route_is_disabled_without_configured_token(tmp_path: Path) -> None:
    client = _client(_settings(tmp_path, internal_api_token=None))
    response = client.get(
        f"/internal/v1/offline-analyses/{_INVALID_ID}", headers=AUTH
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "internal API is not configured"


def test_input_validation_and_corrupt_images_leave_no_side_effects(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    client = _client(settings)

    empty = client.post(
        "/v1/offline-analyses",
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert empty.status_code == 400
    assert empty.json()["detail"] == UPLOAD_REQUIRED_MESSAGE

    not_image = client.post(
        "/v1/offline-analyses",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert not_image.status_code == 415
    assert not_image.json()["detail"] == UPLOAD_FORMAT_MESSAGE

    corrupt = client.post(
        "/v1/offline-analyses",
        files={"file": ("bad.jpg", b"\xff\xd8\xffbroken", "image/jpeg")},
    )
    assert corrupt.status_code == 400
    assert corrupt.json()["detail"] == UPLOAD_INVALID_MESSAGE
    assert not (tmp_path / "artifacts").exists()
    assert not (tmp_path / "data").exists()

    small_settings = _settings(tmp_path, max_upload_bytes=1024)
    small_client = _client(small_settings)
    too_large = small_client.post(
        "/v1/offline-analyses",
        files={"file": ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * 2000, "image/png")},
    )
    assert too_large.status_code == 413
    assert too_large.json()["detail"] == UPLOAD_TOO_LARGE_MESSAGE
    assert detect_image_format(b"\x89PNG\r\n\x1a\nrest") == "PNG"
    assert detect_image_format(b"\xff\xd8\xffrest") == "JPEG"
    assert detect_image_format(b"GIF89a") is None


def test_public_missing_corrupt_and_invalid_stored_reports(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = _client(settings)

    assert client.get(f"/v1/offline-analyses/{_INVALID_ID}/public").status_code == 404
    assert client.get("/v1/offline-analyses/bad%20id/public").status_code == 404

    corrupt_dir = tmp_path / "artifacts" / "corrupt-run"
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "report.json").write_text("{broken", encoding="utf-8")
    corrupt = client.get("/v1/offline-analyses/corrupt-run/public")
    assert corrupt.status_code == 503
    assert corrupt.json()["status"] == OfflinePublicStatus.TEMPORARILY_UNAVAILABLE.value
    assert "محتوای سند" in corrupt.json()["message_fa"]

    empty_dir = tmp_path / "artifacts" / "no-public"
    empty_dir.mkdir(parents=True)
    (empty_dir / "report.json").write_text(
        '{"analysis_id":"no-public","content_checked":false}', encoding="utf-8"
    )
    empty_public = client.get("/v1/offline-analyses/no-public/public")
    assert empty_public.status_code == 503
    assert empty_public.json()["status"] == OfflinePublicStatus.TEMPORARILY_UNAVAILABLE.value

    internal_corrupt = client.get(
        "/internal/v1/offline-analyses/corrupt-run", headers=AUTH
    )
    assert internal_corrupt.status_code == 500
