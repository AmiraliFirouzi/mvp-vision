"""VLM client contract for layer 3 semantic analysis.

Clients return the raw model text, which is expected to be JSON; parsing,
validation and the single repair attempt live in layer 3, not here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class VLMError(RuntimeError):
    """Raised when a VLM backend fails to produce a completion."""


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
