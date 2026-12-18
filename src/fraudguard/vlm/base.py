"""VLM client contract for layer 3 semantic analysis.

Clients return the raw model text, which is expected to be JSON; parsing,
validation and the single repair attempt live in layer 3, not here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class VLMError(RuntimeError):
    """Raised when a VLM backend fails to produce a completion.

    ``transient`` marks timeout/rate-limit/temporary provider failures that are
    eligible for role-based failover; schema/data errors are not transient.
    """

    def __init__(
        self,
        message: str,
        *,
        transient: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.transient = bool(transient)
        self.status_code = status_code


def provider_status_code(exc: Exception) -> int | None:
    """Extract an HTTP-like status code from an SDK or test exception."""
    for attribute in ("status_code", "status"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    code = getattr(exc, "code", None)
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    return None


def is_transient_provider_error(exc: Exception) -> bool:
    """Return True only for timeout, rate-limit and temporary provider errors."""
    if isinstance(exc, VLMError):
        return exc.transient
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    name = type(exc).__name__
    if name in {
        "APITimeoutError",
        "APIConnectionError",
        "RateLimitError",
        "InternalServerError",
        "ServiceUnavailableError",
    }:
        return True
    status = provider_status_code(exc)
    if status is None:
        return False
    return status in {408, 425, 429} or 500 <= status <= 599


class VLMClient(ABC):
    """Base class for VLM backends (mock or OpenAI-compatible)."""

    model: str
    is_mock: bool = False

    @abstractmethod
    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        """Return raw model text (expected to be JSON) for the image and prompts."""
