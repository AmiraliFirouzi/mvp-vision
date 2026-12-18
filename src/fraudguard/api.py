"""Public/internal HTTP API for the online analysis flow (zero-training plan §13).

``POST /v1/analyses`` accepts a JPEG/PNG upload (magic-bytes checked, size and
rate limited), runs the same ``run_analysis`` pipeline as the test dashboard and
returns only :class:`PublicResult`. Internal routes require a Bearer token and
expose the stored sanitized report, team reviews, the stored source document and
review submission (``/internal/v1/...``). No analysis logic lives in endpoints.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from fraudguard.config import Settings
from fraudguard.imaging import UnreadableImageError
from fraudguard.logs import register_secret
from fraudguard.persian import parse_money
from fraudguard.pipeline import run_analysis
from fraudguard.policy import PUBLIC_MESSAGES_FA
from fraudguard.reviews import (
    ReviewInput,
    ReviewStore,
    ReviewStoreError,
    ReviewValidationError,
    build_review_record,
)
from fraudguard.schemas import (
    AnalysisReport,
    AnalysisRequest,
    PublicResult,
    PublicStatus,
)
from fraudguard.vlm.base import VLMClient

logger = logging.getLogger(__name__)

_ANALYSIS_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MULTIPART_OVERHEAD_BYTES = 64 * 1024
_DOCUMENT_FILES: tuple[tuple[str, str], ...] = (
    ("document.jpg", "image/jpeg"),
    ("document.png", "image/png"),
)

UPLOAD_TOO_LARGE_MESSAGE = "حجم فایل ارسالی بیش از حد مجاز است."
UPLOAD_REQUIRED_MESSAGE = "فایل تصویری ارسال نشده یا خالی است."
UPLOAD_FORMAT_MESSAGE = "فرمت فایل مجاز نیست؛ فقط تصویر JPEG یا PNG پذیرفته می‌شود."
UPLOAD_INVALID_MESSAGE = "فایل ارسالی قابل خواندن نیست یا محدودیت‌های تصویر را نقض می‌کند."
DECLARED_TOTAL_MESSAGE = "مبلغ ادعاشده معتبر نیست؛ لطفاً یک مبلغ عددی وارد کنید."
RATE_LIMIT_MESSAGE = "تعداد درخواست‌ها بیش از حد مجاز است؛ لطفاً کمی بعد دوباره تلاش کنید."
NOT_FOUND_MESSAGE = "تحلیل یافت نشد."
DOCUMENT_NOT_FOUND_MESSAGE = "سند ثبت‌شده یافت نشد."
INTERNAL_DISABLED_MESSAGE = "internal API is not configured"
UNAUTHORIZED_MESSAGE = "unauthorized"
STORE_ERROR_MESSAGE = "ذخیره‌سازی داخلی در دسترس نیست."


def detect_image_format(data: bytes) -> str | None:
    """Detect JPEG/PNG from magic bytes only (ignore filename and content type)."""
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    return None


def parse_declared_total(value: str | None) -> Decimal | None:
    """Parse an optional claimed amount; blank means no claim."""
    if value is None or not value.strip():
        return None
    parsed = parse_money(value.strip())
    if parsed is None:
        raise ValueError(DECLARED_TOTAL_MESSAGE)
    return parsed


class SlidingWindowRateLimiter:
    """In-memory per-client sliding-window limiter (single-process MVP)."""

    def __init__(
        self,
        max_requests: int = 10,
        window_seconds: float = 60.0,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._clock = clock if clock is not None else time.monotonic
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            events = self._events.setdefault(key, deque())
            cutoff = now - self.window_seconds
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self.max_requests:
                return False
            events.append(now)
            return True


def _public_unavailable(analysis_id: str) -> JSONResponse:
    result = PublicResult(
        status=PublicStatus.TEMPORARILY_UNAVAILABLE,
        message_fa=PUBLIC_MESSAGES_FA[PublicStatus.TEMPORARILY_UNAVAILABLE],
        analysis_id=analysis_id,
    )
    return JSONResponse(status_code=503, content=result.model_dump(mode="json"))


def _validate_analysis_id(analysis_id: str) -> str:
    if not _ANALYSIS_ID_RE.fullmatch(analysis_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE)
    return analysis_id


def _analysis_dir(artifacts_dir: Path, analysis_id: str) -> Path:
    _validate_analysis_id(analysis_id)
    root = artifacts_dir.resolve()
    candidate = (root / analysis_id).resolve()
    if root not in candidate.parents:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE)
    return candidate


_LEGACY_REPORT_KEYS = frozenset({"decision", "risk_score", "risk_level"})
_LEGACY_LAYER4_KEYS = frozenset(
    {"weights_used", "risk_score", "risk_level", "decision"}
)


def _without_legacy_decision_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Hide deprecated dual-path scoring fields from API consumers."""
    cleaned = {
        key: value for key, value in payload.items() if key not in _LEGACY_REPORT_KEYS
    }
    layer4 = cleaned.get("layer4")
    if isinstance(layer4, dict):
        cleaned["layer4"] = {
            key: value
            for key, value in layer4.items()
            if key not in _LEGACY_LAYER4_KEYS
        }
    return cleaned


def _load_stored_report(artifacts_dir: Path, analysis_id: str) -> dict[str, Any]:
    run_dir = _analysis_dir(artifacts_dir, analysis_id)
    report_path = run_dir / "report.json"
    if not report_path.is_file():
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE)
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.exception("stored report read failed analysis_id=%s", analysis_id)
        raise HTTPException(status_code=500, detail=STORE_ERROR_MESSAGE) from None
    if not isinstance(payload, dict) or payload.get("run_id") != analysis_id:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MESSAGE)
    return payload


def _find_stored_document(
    artifacts_dir: Path, analysis_id: str
) -> tuple[Path, str] | None:
    run_dir = _analysis_dir(artifacts_dir, analysis_id)
    for filename, media_type in _DOCUMENT_FILES:
        candidate = run_dir / filename
        if candidate.is_file():
            return candidate, media_type
    return None


def create_app(
    settings: Settings | None = None,
    *,
    client: VLMClient | None = None,
    clock: Callable[[], float] | None = None,
) -> FastAPI:
    """Build the FastAPI application around the shared analysis pipeline."""
    app_settings = settings if settings is not None else Settings()
    if app_settings.internal_api_token:
        register_secret(app_settings.internal_api_token)
    review_store = ReviewStore(app_settings.reviews_path)
    limiter = SlidingWindowRateLimiter(
        app_settings.rate_limit_requests,
        app_settings.rate_limit_window_seconds,
        clock=clock,
    )
    app = FastAPI(title="FraudGuard API", version="0.1.0")

    @app.middleware("http")
    async def public_upload_guards(request: Request, call_next: Any) -> Any:
        if request.method == "POST" and request.url.path == "/v1/analyses":
            client_key = request.client.host if request.client else "unknown"
            if not limiter.allow(client_key):
                return JSONResponse(
                    status_code=429,
                    content={"detail": RATE_LIMIT_MESSAGE},
                    headers={"Retry-After": str(app_settings.rate_limit_window_seconds)},
                )
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    declared_length = int(content_length)
                except ValueError:
                    declared_length = 0
                if declared_length > app_settings.max_upload_bytes + _MULTIPART_OVERHEAD_BYTES:
                    return JSONResponse(
                        status_code=413, content={"detail": UPLOAD_TOO_LARGE_MESSAGE}
                    )
        return await call_next(request)

    if app_settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(app_settings.cors_allowed_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )

    def require_internal(request: Request) -> None:
        configured = (app_settings.internal_api_token or "").strip()
        if not configured:
            raise HTTPException(status_code=503, detail=INTERNAL_DISABLED_MESSAGE)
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
                detail=UNAUTHORIZED_MESSAGE,
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.post("/v1/analyses", response_model=PublicResult)
    async def create_analysis(
        file: Annotated[UploadFile, File()],
        declared_total: Annotated[str | None, Form()] = None,
        declared_date: Annotated[str | None, Form()] = None,
        claim_id: Annotated[str | None, Form()] = None,
    ) -> JSONResponse:
        raw_bytes = await file.read(app_settings.max_upload_bytes + 1)
        if not raw_bytes:
            raise HTTPException(status_code=400, detail=UPLOAD_REQUIRED_MESSAGE)
        if len(raw_bytes) > app_settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail=UPLOAD_TOO_LARGE_MESSAGE)
        if detect_image_format(raw_bytes) is None:
            raise HTTPException(status_code=415, detail=UPLOAD_FORMAT_MESSAGE)
        try:
            parsed_total = parse_declared_total(declared_total)
        except ValueError:
            raise HTTPException(status_code=400, detail=DECLARED_TOTAL_MESSAGE) from None
        normalized_date = (
            declared_date.strip() if declared_date and declared_date.strip() else None
        )
        normalized_claim_id = claim_id.strip() if claim_id and claim_id.strip() else None
        request = AnalysisRequest(
            file_bytes=raw_bytes,
            declared_total=parsed_total,
            declared_date=normalized_date,
            claim_id=normalized_claim_id,
        )
        analysis_id = uuid.uuid4().hex
        try:
            report = await run_in_threadpool(
                partial(
                    run_analysis,
                    request,
                    settings=app_settings,
                    client=client,
                    run_id=analysis_id,
                )
            )
        except UnreadableImageError:
            raise HTTPException(status_code=400, detail=UPLOAD_INVALID_MESSAGE) from None
        except Exception:
            logger.exception("public analysis failed analysis_id=%s", analysis_id)
            return _public_unavailable(analysis_id)
        public = report.public_result
        if public is None:
            return _public_unavailable(analysis_id)
        return JSONResponse(status_code=200, content=public.model_dump(mode="json"))

    @app.get("/v1/analyses/{analysis_id}/public", response_model=PublicResult)
    def get_public_result(analysis_id: str) -> JSONResponse:
        stored = _load_stored_report(app_settings.artifacts_dir, analysis_id)
        public_data = stored.get("public_result")
        if not isinstance(public_data, dict):
            return _public_unavailable(analysis_id)
        try:
            public = PublicResult.model_validate(public_data)
        except ValidationError:
            logger.warning("stored public_result invalid analysis_id=%s", analysis_id)
            return _public_unavailable(analysis_id)
        if public.analysis_id != analysis_id:
            return _public_unavailable(analysis_id)
        return JSONResponse(status_code=200, content=public.model_dump(mode="json"))

    @app.get(
        "/internal/v1/analyses/{analysis_id}",
        dependencies=[Depends(require_internal)],
    )
    def get_internal_result(analysis_id: str) -> dict[str, Any]:
        stored = _load_stored_report(app_settings.artifacts_dir, analysis_id)
        try:
            reviews = review_store.for_analysis(analysis_id)
        except ReviewStoreError:
            logger.exception("review store read failed analysis_id=%s", analysis_id)
            raise HTTPException(status_code=500, detail=STORE_ERROR_MESSAGE) from None
        reviews_json = [record.model_dump(mode="json") for record in reviews]
        durations = stored.get("durations_ms")
        total_duration_ms = 0
        if isinstance(durations, dict):
            for value in durations.values():
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    total_duration_ms += value
        document = _find_stored_document(app_settings.artifacts_dir, analysis_id)
        return {
            "analysis_id": analysis_id,
            "report": _without_legacy_decision_fields(stored),
            "reviews": reviews_json,
            "latest_review": reviews_json[-1] if reviews_json else None,
            "reviewed": bool(reviews_json),
            "total_duration_ms": total_duration_ms,
            "document_url": (
                f"/internal/v1/analyses/{analysis_id}/document" if document else None
            ),
        }

    @app.get(
        "/internal/v1/analyses/{analysis_id}/document",
        dependencies=[Depends(require_internal)],
    )
    def get_stored_document(analysis_id: str) -> Response:
        document = _find_stored_document(app_settings.artifacts_dir, analysis_id)
        if document is None:
            raise HTTPException(status_code=404, detail=DOCUMENT_NOT_FOUND_MESSAGE)
        path, media_type = document
        try:
            content = path.read_bytes()
        except OSError:
            logger.exception("stored document read failed analysis_id=%s", analysis_id)
            raise HTTPException(status_code=500, detail=STORE_ERROR_MESSAGE) from None
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": f'inline; filename="{path.name}"',
            },
        )

    @app.post(
        "/internal/v1/analyses/{analysis_id}/reviews",
        status_code=201,
        dependencies=[Depends(require_internal)],
    )
    def create_review(analysis_id: str, payload: ReviewInput) -> dict[str, Any]:
        stored = _load_stored_report(app_settings.artifacts_dir, analysis_id)
        try:
            report = AnalysisReport.model_validate(
                _without_legacy_decision_fields(stored)
            )
        except ValidationError:
            logger.exception("stored report invalid for review analysis_id=%s", analysis_id)
            raise HTTPException(status_code=500, detail=STORE_ERROR_MESSAGE) from None
        try:
            record = build_review_record(payload, report=report)
        except ReviewValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        try:
            review_store.append(record)
        except ReviewStoreError:
            logger.exception("review store write failed analysis_id=%s", analysis_id)
            raise HTTPException(status_code=500, detail=STORE_ERROR_MESSAGE) from None
        return record.model_dump(mode="json")

    return app
