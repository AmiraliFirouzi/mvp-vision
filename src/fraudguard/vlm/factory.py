"""Single VLM client factory shared by pipeline, evaluator and dashboard.

Mock and real clients are always selected here so UI, evaluator and pipeline
agree on behavior (zero-training plan §12.1). In mock mode the client only reads
``{sha256}.mock.json`` sidecars; a missing sidecar raises ``VLMError`` instead
of fabricating financial data.
"""

from __future__ import annotations

from pathlib import Path

from fraudguard.config import Settings
from fraudguard.vlm.base import VLMClient
from fraudguard.vlm.mock import MockVLMClient
from fraudguard.vlm.openai_compatible import OpenAICompatibleVLMClient


def build_vlm_client(
    settings: Settings, *, sidecar_dir: Path | str | None = None
) -> VLMClient:
    """Create the configured VLM client.

    ``sidecar_dir`` overrides ``settings.vlm_mock_sidecar_dir`` in mock mode.
    """
    if settings.vlm_mock_mode:
        configured = (
            Path(sidecar_dir) if sidecar_dir is not None else settings.vlm_mock_sidecar_dir
        )
        return MockVLMClient(sidecar_dir=configured)
    return OpenAICompatibleVLMClient(
        base_url=settings.vlm_base_url,
        api_key=settings.vlm_api_key or "",
        model=settings.vlm_model,
        timeout=settings.vlm_timeout_seconds,
        max_retries=settings.vlm_max_retries,
        max_tokens=settings.vlm_max_tokens,
    )
