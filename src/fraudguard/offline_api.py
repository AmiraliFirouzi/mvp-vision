"""Standalone HTTP API for the classical (VLM-free) edition.

Synchronous and independent from the VLM API: it imports no ``fraudguard.api``,
``fraudguard.jobs``, ``fraudguard.pipeline``, ``fraudguard.config`` or VLM
modules and needs no keys/.env. ``POST /v1/offline-analyses`` validates and
runs the classical analyzer, stores its report under a safe analysis ID and
returns the conservative public result. Internal routes require a Bearer token.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import uuid
from functools import partial
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from fraudguard.imaging import UnreadableImageError, load_image
from fraudguard.logs import register_secret
from fraudguard.offline_config import OfflineSettings
from fraudguard.offline_pipeline import run_offline_analysis
from fraudguard.offline_policy import OFFLINE_PUBLIC_MESSAGES_FA
from fraudguard.offline_schemas import (
    OfflineAnalysisRequest,
    OfflinePublicResult,
    OfflinePublicStatus,
)

logger = logging.getLogger(__name__)

_ANALYSIS_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_NOT_FOUND_MESSAGE = "تحلیل آفلاین یافت نشد."
_INTERNAL_DISABLED_MESSAGE = "internal API is not configured"
_UNAUTHORIZED_MESSAGE = "unauthorized"
_STORE_ERROR_MESSAGE = "ذخیره‌سازی داخلی در دسترس نیست."
UPLOAD_TOO_LARGE_MESSAGE = "حجم فایل ارسالی بیش از حد مجاز است."
UPLOAD_REQUIRED_MESSAGE = "فایل تصویری ارسال نشده یا خالی است."
UPLOAD_FORMAT_MESSAGE = "فرمت فایل مجاز نیست؛ فقط تصویر JPEG یا PNG پذیرفته می‌شود."
UPLOAD_INVALID_MESSAGE = "فایل ارسالی قابل خواندن نیست یا محدودیت‌های تصویر را نقض می‌کند."


def detect_image_format(data: bytes) -> str | None:
    """Detect JPEG/PNG from magic bytes only (ignore filename and content type)."""
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    return None


def _validate_analysis_id(analysis_id: str) -> str:
    if not _ANALYSIS_ID_RE.fullmatch(analysis_id):
        raise HTTPException(status_code=404, detail=_NOT_FOUND_MESSAGE)
    return analysis_id


def _analysis_dir(artifacts_dir: Path, analysis_id: str) -> Path:
    _validate_analysis_id(analysis_id)
    root = artifacts_dir.resolve()
    candidate = (root / analysis_id).resolve()
    if root not in candidate.parents:
        raise HTTPException(status_code=404, detail=_NOT_FOUND_MESSAGE)
    return candidate


def _load_stored_report(artifacts_dir: Path, analysis_id: str) -> dict[str, Any]:
    run_dir = _analysis_dir(artifacts_dir, analysis_id)
    report_path = run_dir / "report.json"
    if not report_path.is_file():
        raise HTTPException(status_code=404, detail=_NOT_FOUND_MESSAGE)
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.exception("offline stored report read failed analysis_id=%s", analysis_id)
        raise HTTPException(status_code=500, detail=_STORE_ERROR_MESSAGE) from None
    if (
        not isinstance(payload, dict)
        or payload.get("analysis_id") != analysis_id
        or payload.get("content_checked") is not False
    ):
        raise HTTPException(status_code=404, detail=_NOT_FOUND_MESSAGE)
    return payload


def _public_unavailable(analysis_id: str) -> JSONResponse:
    result = OfflinePublicResult(
        status=OfflinePublicStatus.TEMPORARILY_UNAVAILABLE,
        message_fa=OFFLINE_PUBLIC_MESSAGES_FA[
            OfflinePublicStatus.TEMPORARILY_UNAVAILABLE
        ],
        analysis_id=analysis_id,
    )
    return JSONResponse(status_code=503, content=result.model_dump(mode="json"))


def create_offline_app(settings: OfflineSettings | None = None) -> FastAPI:
    """Build the FastAPI app for the classical/offline edition."""
    app_settings = settings if settings is not None else OfflineSettings()
    if app_settings.internal_api_token:
        register_secret(app_settings.internal_api_token)
    app = FastAPI(
        title="FraudGuard Offline (Classical) API",
        version="0.1.0",
        docs_url="/docs" if app_settings.api_docs_enabled else None,
        redoc_url="/redoc" if app_settings.api_docs_enabled else None,
        openapi_url="/openapi.json" if app_settings.api_docs_enabled else None,
    )
    app.state.offline_settings = app_settings

    def require_internal(request: Request) -> None:
        configured = (app_settings.internal_api_token or "").strip()
        if not configured:
            raise HTTPException(status_code=503, detail=_INTERNAL_DISABLED_MESSAGE)
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        provided = token.strip()
        if (
            scheme.lower() != "bearer"
            or not provided
            or not secrets.compare_digest(provided, configured)
        ):
            raise HTTPException(
                status_code=401,
                detail=_UNAUTHORIZED_MESSAGE,
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": "offline_classical_no_vlm",
            "content_checked": False,
        }

    @app.get("/ready")
    def ready() -> dict[str, Any]:
        return {
            "status": "ready",
            "mode": "offline_classical_no_vlm",
            "content_checked": False,
        }

    @app.post("/v1/offline-analyses", status_code=201)
    async def create_analysis(
        file: Annotated[UploadFile, File()],
        claim_id: Annotated[str | None, Form()] = None,
    ) -> JSONResponse:
        raw_bytes = await file.read(app_settings.max_upload_bytes + 1)
        if not raw_bytes:
            raise HTTPException(status_code=400, detail=UPLOAD_REQUIRED_MESSAGE)
        if len(raw_bytes) > app_settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail=UPLOAD_TOO_LARGE_MESSAGE)
        if detect_image_format(raw_bytes) is None:
            raise HTTPException(status_code=415, detail=UPLOAD_FORMAT_MESSAGE)
        normalized_claim_id = (
            claim_id.strip() if claim_id and claim_id.strip() else None
        )
        try:
            await run_in_threadpool(load_image, raw_bytes, app_settings)
        except UnreadableImageError:
            raise HTTPException(status_code=400, detail=UPLOAD_INVALID_MESSAGE) from None
        analysis_id = uuid.uuid4().hex
        try:
            report = await run_in_threadpool(
                partial(
                    run_offline_analysis,
                    OfflineAnalysisRequest(
                        file_bytes=raw_bytes, claim_id=normalized_claim_id
                    ),
                    settings=app_settings,
                    run_id=analysis_id,
                    source="offline_api",
                )
            )
        except Exception:
            logger.exception("offline analysis failed analysis_id=%s", analysis_id)
            return _public_unavailable(analysis_id)
        public = report.public_result
        return JSONResponse(
            status_code=201,
            content=public.model_dump(mode="json"),
            headers={"Location": f"/v1/offline-analyses/{analysis_id}/public"},
        )

    @app.get("/v1/offline-analyses/{analysis_id}/public")
    def get_public_result(analysis_id: str) -> JSONResponse:
        _validate_analysis_id(analysis_id)
        try:
            stored = _load_stored_report(app_settings.artifacts_dir, analysis_id)
        except HTTPException as exc:
            if exc.status_code == 500:
                return _public_unavailable(analysis_id)
            raise
        public_data = stored.get("public_result")
        if not isinstance(public_data, dict):
            return _public_unavailable(analysis_id)
        try:
            public = OfflinePublicResult.model_validate(public_data)
        except ValidationError:
            logger.warning("stored offline public_result invalid analysis_id=%s", analysis_id)
            return _public_unavailable(analysis_id)
        if public.analysis_id != analysis_id:
            return _public_unavailable(analysis_id)
        return JSONResponse(status_code=200, content=public.model_dump(mode="json"))

    @app.get(
        "/internal/v1/offline-analyses/{analysis_id}",
        dependencies=[Depends(require_internal)],
    )
    def get_internal_result(analysis_id: str) -> dict[str, Any]:
        stored = _load_stored_report(app_settings.artifacts_dir, analysis_id)
        return {
            "analysis_id": analysis_id,
            "mode": "offline_classical_no_vlm",
            "content_checked": False,
            "report": stored,
        }

    return app
