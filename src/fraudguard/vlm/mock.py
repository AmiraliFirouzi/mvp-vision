"""Deterministic offline VLM client for tests and mock mode.

The mock never fabricates extraction data: it only replays the sidecar JSON
``{sha256(image_bytes)}.mock.json`` from ``sidecar_dir``. A missing sidecar
raises ``VLMError`` so layer 3 degrades softly to ``ERROR`` instead of producing
fake financial values that could approve or flag a document (zero-training plan
§12.1).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fraudguard.vlm.base import VLMClient, VLMError


class MockVLMClient(VLMClient):
    """Offline client that replays sidecar JSON keyed by the image SHA-256."""

    is_mock = True

    def __init__(self, model: str = "mock-vlm", sidecar_dir: Path | None = None) -> None:
        self.model = model
        self.sidecar_dir = Path(sidecar_dir) if sidecar_dir is not None else None

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        digest = hashlib.sha256(image_bytes).hexdigest()
        if self.sidecar_dir is None:
            raise VLMError(
                "mock VLM sidecar directory is not configured "
                "(set FRAUDGUARD_VLM_MOCK_SIDECAR_DIR)"
            )
        sidecar = self.sidecar_dir / f"{digest}.mock.json"
        if not sidecar.exists():
            raise VLMError(f"mock sidecar not found for image sha256={digest}")
        try:
            return sidecar.read_text(encoding="utf-8")
        except OSError as exc:
            raise VLMError(f"cannot read mock sidecar: {sidecar}") from exc
