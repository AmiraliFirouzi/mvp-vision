"""Single VLM client factory shared by pipeline, evaluator and dashboard.

Mock and real clients are always selected here so UI, evaluator and pipeline
agree on behavior (zero-training plan §12.1). In mock mode the client only reads
``{sha256}.mock.json`` sidecars; a missing sidecar raises ``VLMError`` instead
of fabricating financial data.
"""

from __future__ import annotations

from pathlib import Path

from fraudguard.config import Settings, VLMConnection
from fraudguard.vlm.base import VLMClient
from fraudguard.vlm.failover import FailoverVLMClient
from fraudguard.vlm.mock import MockVLMClient
from fraudguard.vlm.openai_compatible import OpenAICompatibleVLMClient


def build_vlm_client(
    settings: Settings,
    *,
    sidecar_dir: Path | str | None = None,
    role: str = "a",
) -> VLMClient:
    """Create the configured VLM client for role ``a`` (extraction) or ``b`` (review).

    Role-specific ``vlm_a_*``/``vlm_b_*`` fields override the base ``vlm_*``
    settings field by field. ``sidecar_dir`` overrides the mock sidecar folder.
    In mock mode, role A/B decode their own sidecar contracts (extraction vs
    review), so two roles can return different recorded responses.
    """
    if role not in {"a", "b"}:
        raise ValueError("VLM role must be 'a' or 'b'")
    if settings.vlm_mock_mode:
        configured = (
            Path(sidecar_dir) if sidecar_dir is not None else settings.vlm_mock_sidecar_dir
        )
        return MockVLMClient(sidecar_dir=configured, role=role)
    connection = settings.vlm_connection(role)
    primary = _build_openai_client(settings, connection)
    fallback_connection = settings.vlm_fallback_connection(role)
    if fallback_connection is None:
        return primary
    fallback = _build_openai_client(settings, fallback_connection)
    return FailoverVLMClient(
        primary,
        fallback,
        role=role,
        max_attempts=settings.vlm_failover_max_attempts,
        overall_timeout_seconds=settings.vlm_failover_timeout_seconds,
    )


def _build_openai_client(
    settings: Settings, connection: VLMConnection
) -> OpenAICompatibleVLMClient:
    return OpenAICompatibleVLMClient(
        base_url=connection.base_url,
        api_key=connection.api_key,
        model=connection.model,
        timeout=settings.vlm_timeout_seconds,
        max_retries=settings.vlm_max_retries,
        max_tokens=settings.vlm_max_tokens,
    )


def build_vlm_clients(
    settings: Settings, *, sidecar_dir: Path | str | None = None
) -> tuple[VLMClient, VLMClient]:
    """Return ``(vlm_a_client, vlm_b_client)`` for extraction/review roles."""
    return (
        build_vlm_client(settings, sidecar_dir=sidecar_dir, role="a"),
        build_vlm_client(settings, sidecar_dir=sidecar_dir, role="b"),
    )
