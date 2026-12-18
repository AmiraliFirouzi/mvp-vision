"""Tests for the public/internal FastAPI layer (zero-training plan §13)."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from fraudguard.api import (
    SlidingWindowRateLimiter,
    _without_legacy_decision_fields,
    create_app,
    detect_image_format,
    parse_declared_total,
)
from fraudguard.config import Settings
from fraudguard.vlm.base import VLMClient

CLEAN_DATE = "1405/09/26"
AUTH = {"Authorization": "Bearer secret-token"}


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "vlm_script_check": False,
        "vlm_review_enabled": False,
        "vlm_typography_check": False,
        "artifacts_dir": tmp_path / "artifacts",
        "archive_path": tmp_path / "archive.json",
        "reviews_path": tmp_path / "reviews.json",
        "log_dir": tmp_path / "logs",
        "internal_api_token": "secret-token",
        "cors_allowed_origins": ("https://app.example",),
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _invoice_image(fmt: str = "PNG", *, size: tuple[int, int] = (360, 260)) -> bytes:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 10, size[0] - 11, size[1] - 11], outline="black", width=3)
    for index in range(6):
        y = 50 + index * 30
        if y >= size[1] - 10:
            break
        draw.line([(30, y), (size[0] - 30, y)], fill="black", width=2)
        draw.rectangle([30, y - 14, 120, y - 4], fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def _payload() -> str:
    return json.dumps(
        {
            "extraction": {
                "vendor_name": "داروخانه نمونه",
                "invoice_number": "A-123",
                "issue_date_raw": CLEAN_DATE,
                "items": [
                    {
                        "description": "قرص استامینوفن",
                        "quantity": "2",
                        "unit_price": "125000.50",
                        "line_total": "250001.00",
                    }
                ],
                "declared_total": "250001.00",
                "stamps": ["مهر داروخانه"],
                "handwritten": False,
            },
            "field_metadata": {
                "payable_total": {
                    "value_raw": "250001.00",
                    "value_normalized": "250001.00",
                    "bbox_normalized": [0.2, 0.8, 0.5, 0.08],
                    "read_status": "READABLE",
                    "lineage_id": "vlm-a-extraction",
                }
            },
        },
        ensure_ascii=False,
    )


class _ScriptedClient(VLMClient):
    is_mock = False

    def __init__(self, response: str) -> None:
        self.model = "api-scripted-vlm"
        self._response = response
        self.calls = 0

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.calls += 1
        return self._response


def _upload_analysis(
    client: TestClient,
    image_bytes: bytes,
    *,
    filename: str = "invoice.png",
    content_type: str = "image/png",
    extra: dict[str, str] | None = None,
) -> Any:
    data: dict[str, str] = {
        "declared_total": "250001.00",
        "declared_date": CLEAN_DATE,
        "claim_id": "CLM-100",
    }
    if extra:
        data.update(extra)
    return client.post(
        "/v1/analyses",
        files={"file": (filename, image_bytes, content_type)},
        data=data,
    )


def test_stored_legacy_scoring_fields_are_not_exposed() -> None:
    cleaned = _without_legacy_decision_fields(
        {
            "run_id": "old-run",
            "decision": "approve",
            "risk_score": 8.4,
            "risk_level": "low",
            "layer4": {
                "math_ok": True,
                "weights_used": {"l4": 0.36},
                "risk_score": 8.4,
                "risk_level": "low",
                "decision": "approve",
            },
            "public_result": {"status": "UNDER_REVIEW"},
        }
    )
    assert set(cleaned) == {"run_id", "layer4", "public_result"}
    assert cleaned["layer4"] == {"math_ok": True}


def test_public_analysis_returns_only_public_result_and_internal_report(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings, client=_ScriptedClient(_payload()))
    client = TestClient(app)
    image_bytes = _invoice_image("PNG")

    response = _upload_analysis(client, image_bytes)

    assert response.status_code == 200, response.text
    public = response.json()
    assert set(public) == {"status", "message_fa", "analysis_id"}
    analysis_id = public["analysis_id"]
    assert len(analysis_id) == 32
    int(analysis_id, 16)
    assert public["message_fa"]
    assert public["status"] in {
        "RESUBMIT_REQUIRED",
        "UNDER_REVIEW",
        "NO_SIGNIFICANT_SIGNAL",
        "TEMPORARILY_UNAVAILABLE",
    }
    for forbidden in (
        "threshold",
        "prompt",
        "evidence",
        "raw_metrics",
        "artifacts",
        "model",
        "policy",
        "secret-token",
    ):
        assert forbidden not in response.text.lower()

    public_get = client.get(f"/v1/analyses/{analysis_id}/public")
    assert public_get.status_code == 200
    assert public_get.json() == public

    internal_url = f"/internal/v1/analyses/{analysis_id}"
    assert client.get(internal_url).status_code == 401
    wrong = client.get(internal_url, headers={"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401
    assert wrong.headers.get("www-authenticate") == "Bearer"
    good = client.get(internal_url, headers=AUTH)
    assert good.status_code == 200
    internal = good.json()
    assert internal["analysis_id"] == analysis_id
    assert internal["reviewed"] is False
    assert internal["latest_review"] is None
    assert internal["reviews"] == []
    assert internal["document_url"] == f"/internal/v1/analyses/{analysis_id}/document"
    report = internal["report"]
    assert report["run_id"] == analysis_id
    assert internal["total_duration_ms"] == sum(report["durations_ms"].values())
    assert report["source_document_id"] == hashlib.sha256(image_bytes).hexdigest()
    assert report["policy_version"] == "policy-v2"
    assert set(report["prompt_versions"]) == {
        "vlm_a_extraction",
        "vlm_a_crop_reread",
        "vlm_b_review",
        "typography_locator",
        "typography_comparator",
    }
    assert all(
        isinstance(value, str) and len(value) == 12
        for value in report["prompt_versions"].values()
    )
    assert report["public_result"] == public
    assert report["internal_result"]["verdict"]
    assert report["evidence_package"]["classical_evidence"]
    assert not any(
        key in report for key in ("decision", "risk_score", "risk_level")
    )
    assert not any(
        key in report["layer4"]
        for key in ("weights_used", "risk_score", "risk_level", "decision")
    )
    assert all(
        item["evidence_kind"]
        and item["lineage_id"]
        and item["independence_group"]
        and item["verification_status"]
        for item in report["evidence_package"]["classical_evidence"]
    )
    assert report["vlm_review_model"] is None
    assert report["vlm_review_mock"] is None

    stored_document = settings.artifacts_dir / analysis_id / "document.png"
    assert stored_document.read_bytes() == image_bytes
    document = client.get(internal["document_url"], headers=AUTH)
    assert document.status_code == 200
    assert document.content == image_bytes
    assert document.headers["content-type"].startswith("image/png")
    assert document.headers["content-disposition"].startswith("inline;")
    assert client.get(internal["document_url"]).status_code == 401

    cors = client.get(
        f"/v1/analyses/{analysis_id}/public",
        headers={"Origin": "https://app.example"},
    )
    assert cors.headers.get("access-control-allow-origin") == "https://app.example"
    other_origin = client.get(
        f"/v1/analyses/{analysis_id}/public",
        headers={"Origin": "https://evil.example"},
    )
    assert "access-control-allow-origin" not in other_origin.headers


def test_review_submission_flow_validation_and_latest_review(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings, client=_ScriptedClient(_payload()))
    client = TestClient(app)
    image_bytes = _invoice_image("PNG")
    response = _upload_analysis(client, image_bytes)
    assert response.status_code == 200, response.text
    analysis_id = response.json()["analysis_id"]
    internal_url = f"/internal/v1/analyses/{analysis_id}"
    review_url = f"/internal/v1/analyses/{analysis_id}/reviews"
    stored = client.get(internal_url, headers=AUTH).json()
    report = stored["report"]
    assert stored["reviewed"] is False
    evidence_ids = [
        item["evidence_id"]
        for item in report["evidence_package"]["classical_evidence"]
    ]
    assert evidence_ids
    confirmed = [evidence_ids[0]]
    rejected = [evidence_ids[1]] if len(evidence_ids) > 1 else []
    valid_body = {
        "reviewer_id": "rev-1",
        "document_verdict": "TAMPERED",
        "fraud_verdict": "UNKNOWN",
        "confirmed_evidence_ids": confirmed,
        "rejected_evidence_ids": rejected,
        "corrected_fields": {"payable_total": "250001.00"},
        "review_note": "بررسی دستی انجام شد.",
    }

    assert client.post(review_url, json=valid_body).status_code == 401
    assert (
        client.post(
            review_url,
            json=valid_body,
            headers={"Authorization": "Bearer wrong"},
        ).status_code
        == 401
    )
    missing_verdict = dict(valid_body)
    missing_verdict.pop("fraud_verdict")
    assert (
        client.post(review_url, json=missing_verdict, headers=AUTH).status_code == 422
    )
    assert (
        client.post(
            review_url,
            json={**valid_body, "reviewer_id": "   "},
            headers=AUTH,
        ).status_code
        == 422
    )
    assert (
        client.post(
            review_url,
            json={**valid_body, "confirmed_evidence_ids": ["ev-unknown"]},
            headers=AUTH,
        ).status_code
        == 400
    )
    overlapping = {**valid_body, "rejected_evidence_ids": confirmed}
    assert client.post(review_url, json=overlapping, headers=AUTH).status_code == 400

    created = client.post(review_url, json=valid_body, headers=AUTH)
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["review_id"]
    assert record["analysis_id"] == analysis_id
    assert record["source_document_id"] == hashlib.sha256(image_bytes).hexdigest()
    assert record["reviewer_id"] == "rev-1"
    assert record["document_verdict"] == "TAMPERED"
    assert record["fraud_verdict"] == "UNKNOWN"
    assert record["confirmed_evidence_ids"] == confirmed
    assert record["rejected_evidence_ids"] == rejected
    assert record["corrected_fields"] == {"payable_total": "250001.00"}
    assert record["review_note"] == "بررسی دستی انجام شد."
    reviewed_at = datetime.fromisoformat(record["reviewed_at"])
    assert reviewed_at.tzinfo is not None
    assert reviewed_at.astimezone(UTC).year >= 2026

    after_first = client.get(internal_url, headers=AUTH).json()
    assert after_first["reviewed"] is True
    assert after_first["latest_review"] == record
    assert after_first["reviews"] == [record]

    second_body = {
        "reviewer_id": "rev-2",
        "document_verdict": "INCONCLUSIVE",
        "fraud_verdict": "NOT_FRAUD",
    }
    second = client.post(review_url, json=second_body, headers=AUTH)
    assert second.status_code == 201, second.text
    second_record = second.json()
    assert second_record["confirmed_evidence_ids"] == []
    assert second_record["rejected_evidence_ids"] == []
    after_second = client.get(internal_url, headers=AUTH).json()
    assert after_second["reviewed"] is True
    assert after_second["latest_review"] == second_record
    assert after_second["reviews"] == [record, second_record]
    stored_reviews = json.loads(settings.reviews_path.read_text(encoding="utf-8"))
    assert stored_reviews["version"] == 1
    assert [item["review_id"] for item in stored_reviews["reviews"]] == [
        record["review_id"],
        second_record["review_id"],
    ]


def test_upload_validation_magic_bytes_size_pixel_limit_and_claim_total(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, max_upload_bytes=2048, max_image_pixels=5000)
    app = create_app(settings, client=_ScriptedClient(_payload()))
    client = TestClient(app)

    empty = client.post(
        "/v1/analyses", files={"file": ("empty.png", b"", "image/png")}
    )
    assert empty.status_code == 400

    disguised = client.post(
        "/v1/analyses",
        files={"file": ("fake.jpg", b"this is not an image", "image/jpeg")},
    )
    assert disguised.status_code == 415

    broken_jpeg = client.post(
        "/v1/analyses",
        files={"file": ("broken.jpg", b"\xff\xd8\xffnot-a-jpeg", "image/jpeg")},
    )
    assert broken_jpeg.status_code == 400
    assert str(tmp_path) not in broken_jpeg.text

    too_large = client.post(
        "/v1/analyses",
        files={"file": ("big.jpg", b"\xff\xd8\xff" + b"0" * 3000, "image/jpeg")},
    )
    assert too_large.status_code == 413

    too_many_pixels = client.post(
        "/v1/analyses",
        files={"file": ("large.png", _invoice_image("PNG", size=(100, 100)), "image/png")},
    )
    assert too_many_pixels.status_code == 400

    valid_small = _invoice_image("PNG", size=(60, 60))
    bad_total = _upload_analysis(
        client, valid_small, extra={"declared_total": "not-a-number"}
    )
    assert bad_total.status_code == 400
    assert str(tmp_path) not in bad_total.text


def test_rate_limit_window_resets_and_missing_public_analysis_is_404(
    tmp_path: Path,
) -> None:
    now = [0.0]
    limiter = SlidingWindowRateLimiter(2, 10.0, clock=lambda: now[0])
    assert limiter.allow("a") is True
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    assert limiter.allow("b") is True
    now[0] = 10.1
    assert limiter.allow("a") is True

    settings = _settings(tmp_path, rate_limit_requests=2, rate_limit_window_seconds=60)
    app = create_app(
        settings,
        client=_ScriptedClient(_payload()),
        clock=lambda: now[0],
    )
    client = TestClient(app)
    invalid = {"file": ("fake.jpg", b"not-an-image", "image/jpeg")}
    assert client.post("/v1/analyses", files=invalid).status_code == 415
    assert client.post("/v1/analyses", files=invalid).status_code == 415
    limited = client.post("/v1/analyses", files=invalid)
    assert limited.status_code == 429
    assert limited.headers.get("retry-after") == "60"
    now[0] = 71.0
    assert client.post("/v1/analyses", files=invalid).status_code == 415

    assert client.get("/v1/analyses/missing/public").status_code == 404
    assert client.get("/v1/analyses/bad.id/public").status_code == 404


def test_internal_routes_require_configured_bearer_token(tmp_path: Path) -> None:
    disabled = create_app(
        _settings(tmp_path / "disabled", internal_api_token=None),
        client=_ScriptedClient(_payload()),
    )
    client = TestClient(disabled)
    assert client.get("/internal/v1/analyses/abc").status_code == 503
    assert client.get("/internal/v1/analyses/abc/document").status_code == 503
    assert (
        client.post(
            "/internal/v1/analyses/abc/reviews",
            json={
                "reviewer_id": "rev",
                "document_verdict": "INCONCLUSIVE",
                "fraud_verdict": "UNKNOWN",
            },
        ).status_code
        == 503
    )

    protected = create_app(
        _settings(tmp_path / "protected"),
        client=_ScriptedClient(_payload()),
    )
    client = TestClient(protected)
    assert client.get("/internal/v1/analyses/abc").status_code == 401
    assert (
        client.get(
            "/internal/v1/analyses/abc", headers={"Authorization": "Basic abc"}
        ).status_code
        == 401
    )
    assert client.get("/internal/v1/analyses/abc", headers=AUTH).status_code == 404
    assert (
        client.get("/internal/v1/analyses/abc/document", headers=AUTH).status_code
        == 404
    )
    assert (
        client.post(
            "/internal/v1/analyses/abc/reviews",
            json={
                "reviewer_id": "rev",
                "document_verdict": "INCONCLUSIVE",
                "fraud_verdict": "UNKNOWN",
            },
            headers=AUTH,
        ).status_code
        == 404
    )
    assert client.get("/internal/v1/analyses/..%2Fescape/document", headers=AUTH).status_code in {
        401,
        404,
    }


def test_pipeline_configuration_failure_returns_public_unavailable_without_leaks(
    tmp_path: Path,
) -> None:
    settings = _settings(
        tmp_path,
        vlm_mock_mode=False,
        vlm_base_url="",
        vlm_api_key=None,
        vlm_model="",
        vlm_a_base_url="",
        vlm_a_api_key=None,
        vlm_a_model="",
        vlm_b_base_url="",
        vlm_b_api_key=None,
        vlm_b_model="",
    )
    app = create_app(settings)
    client = TestClient(app)

    response = _upload_analysis(client, _invoice_image("PNG", size=(80, 80)))

    assert response.status_code == 503
    payload = response.json()
    assert set(payload) == {"status", "message_fa", "analysis_id"}
    assert payload["status"] == "TEMPORARILY_UNAVAILABLE"
    assert payload["message_fa"]
    assert "FRAUDGUARD_VLM" not in response.text
    assert "missing" not in response.text.lower()
    assert str(tmp_path) not in response.text


def test_api_helpers_detect_magic_bytes_and_parse_declared_total() -> None:
    assert detect_image_format(b"\xff\xd8\xffrest") == "JPEG"
    assert detect_image_format(b"\x89PNG\r\n\x1a\nrest") == "PNG"
    assert detect_image_format(b"GIF89a") is None
    assert parse_declared_total(None) is None
    assert parse_declared_total("  ") is None
    assert str(parse_declared_total("۲۵۰٬۰۰۰")) == "250000"
    try:
        parse_declared_total("abc")
    except ValueError:
        pass
    else:  # pragma: no cover - assertion guard
        raise AssertionError("invalid amount must fail")
