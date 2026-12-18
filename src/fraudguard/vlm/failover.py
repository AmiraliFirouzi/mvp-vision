"""Role-aware primary → fallback VLM client with bounded attempts (ADR-086).

Fallback happens only for transient provider errors (timeout, 429, 5xx and
connection failures); schema/data errors are handled outside the client and
never trigger fallback. The final provider/model is recorded without logging
API keys or base URLs.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

from fraudguard.vlm.base import (
    VLMClient,
    VLMError,
    is_transient_provider_error,
)

logger = logging.getLogger(__name__)


class FailoverVLMClient(VLMClient):
    """Wrap one primary and one fallback client for a single pipeline role."""

    is_mock = False

    def __init__(
        self,
        primary: VLMClient,
        fallback: VLMClient,
        *,
        role: str = "a",
        max_attempts: int = 2,
        overall_timeout_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if role not in {"a", "b"}:
            raise ValueError("VLM role must be 'a' or 'b'")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if overall_timeout_seconds is not None and overall_timeout_seconds <= 0:
            raise ValueError("overall_timeout_seconds must be > 0")
        self.role = role
        self.max_attempts = int(max_attempts)
        self.overall_timeout_seconds = overall_timeout_seconds
        self._clock = clock
        self._clients: tuple[tuple[str, VLMClient], ...] = (
            ("primary", primary),
            ("fallback", fallback),
        )
        self._effective_max_attempts = min(self.max_attempts, len(self._clients))
        self.model = primary.model
        self.provider = "primary"

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        kwargs: dict[str, Any] = {
            "image_bytes": image_bytes,
            "mime_type": mime_type,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
        }
        deadline = (
            self._clock() + self.overall_timeout_seconds
            if self.overall_timeout_seconds is not None
            else None
        )
        attempted = 0
        last_error: VLMError | None = None
        for label, client in self._clients:
            if attempted >= self._effective_max_attempts:
                break
            remaining: float | None = None
            if deadline is not None:
                remaining = deadline - self._clock()
                if remaining <= 0:
                    last_error = VLMError(
                        "VLM overall timeout exceeded", transient=True
                    )
                    break
            attempted += 1
            self.provider = label
            self.model = client.model
            try:
                text = self._call_client(client, kwargs, remaining)
            except Exception as exc:  # noqa: BLE001 - classify provider failures
                transient = is_transient_provider_error(exc)
                if isinstance(exc, VLMError):
                    wrapped = exc
                    cause: BaseException | None = exc.__cause__
                else:
                    wrapped = VLMError(
                        f"VLM request failed: {type(exc).__name__}",
                        transient=transient,
                    )
                    cause = exc
                last_error = wrapped
                if not transient:
                    logger.warning(
                        "VLM call failed role=%s provider=%s model=%s transient=false",
                        self.role,
                        label,
                        client.model,
                    )
                    raise wrapped from cause
                logger.warning(
                    "VLM provider failed role=%s provider=%s model=%s transient=true",
                    self.role,
                    label,
                    client.model,
                )
                continue
            logger.info(
                "VLM call succeeded role=%s provider=%s model=%s",
                self.role,
                label,
                client.model,
            )
            return text
        if last_error is None:
            last_error = VLMError(
                "VLM request failed after configured attempts",
                transient=True,
            )
        logger.warning(
            "VLM call failed role=%s provider=%s model=%s attempts=%d",
            self.role,
            self.provider,
            self.model,
            attempted,
        )
        raise last_error

    def _call_client(
        self,
        client: VLMClient,
        kwargs: dict[str, Any],
        remaining: float | None,
    ) -> str:
        if remaining is None:
            return client.complete(**kwargs)
        outcome: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

        def invoke() -> None:
            try:
                text = client.complete(**kwargs)
            except Exception as exc:  # noqa: BLE001 - propagated to caller
                outcome.put(("error", exc))
            else:
                outcome.put(("ok", text))

        worker = threading.Thread(
            target=invoke,
            name=f"fg-vlm-{self.role}",
            daemon=True,
        )
        worker.start()
        try:
            kind, payload = outcome.get(timeout=max(0.001, remaining))
        except queue.Empty:
            raise VLMError("VLM request timed out", transient=True) from None
        if kind == "ok":
            return str(payload)
        if isinstance(payload, Exception):
            raise payload
        raise VLMError("VLM request failed", transient=True)
