"""Deterministic offline VLM client for tests and mock mode.

Replay is role-specific and never fabricates extraction or review data:

* VLM-A replays ``{sha256(image_bytes)}.vlm-a.mock.json`` from ``sidecar_dir``.
* VLM-B replays ``{analysis_id}.vlm-b.mock.json`` (when present) or
  ``{stable_review_key}.vlm-b.mock.json`` derived from the meaningful package
  JSON in the review prompt, independent of ``analysis_id`` and PNG bytes.

A missing/unreadable sidecar raises ``VLMError`` so the pipeline degrades softly
(``ERROR`` / ``review=None``) instead of inventing data.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.review_input import (
    extract_review_payload,
    review_key_from_payload,
)


class MockVLMClient(VLMClient):
    """Offline client replaying role-specific sidecar JSON files."""

    is_mock = True

    def __init__(
        self,
        model: str = "mock-vlm",
        sidecar_dir: Path | None = None,
        *,
        role: str = "a",
    ) -> None:
        if role not in {"a", "b"}:
            raise ValueError("VLM role must be 'a' or 'b'")
        self.model = model
        self.sidecar_dir = Path(sidecar_dir) if sidecar_dir is not None else None
        self.role = role

    def _read_sidecar(self, path: Path) -> str:
        if not path.exists():
            raise VLMError(
                f"mock vlm-{self.role} sidecar not found: {path.name}"
            )
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            raise VLMError(
                f"cannot read mock vlm-{self.role} sidecar: {path.name}"
            ) from exc

    def _candidates_a(self, image_bytes: bytes) -> list[Path]:
        assert self.sidecar_dir is not None
        digest = hashlib.sha256(image_bytes).hexdigest()
        return [self.sidecar_dir / f"{digest}.vlm-a.mock.json"]

    def _candidates_b(self, user_prompt: str) -> list[Path]:
        assert self.sidecar_dir is not None
        payload = extract_review_payload(user_prompt)
        if payload is None:
            raise VLMError(
                "mock vlm-b sidecar lookup failed: review package JSON not found"
            )
        candidates: list[Path] = []
        analysis_id = payload.get("analysis_id")
        if isinstance(analysis_id, str) and analysis_id.strip():
            candidates.append(
                self.sidecar_dir / f"{analysis_id.strip()}.vlm-b.mock.json"
            )
        key = review_key_from_payload(payload)
        candidates.append(self.sidecar_dir / f"{key}.vlm-b.mock.json")
        return candidates

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        if self.sidecar_dir is None:
            raise VLMError(
                "mock VLM sidecar directory is not configured "
                "(set FRAUDGUARD_VLM_MOCK_SIDECAR_DIR)"
            )
        if self.role == "a":
            candidates = self._candidates_a(image_bytes)
        else:
            candidates = self._candidates_b(user_prompt)
        last_error: VLMError | None = None
        for candidate in candidates:
            if not candidate.exists():
                continue
            try:
                return self._read_sidecar(candidate)
            except VLMError as exc:
                last_error = exc
                break
        if last_error is not None:
            raise last_error
        tried = ", ".join(path.name for path in candidates)
        raise VLMError(
            f"mock vlm-{self.role} sidecar not found (tried: {tried})"
        )
