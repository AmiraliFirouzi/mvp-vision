"""Tests for the VLM client contract and backends (no network)."""

import pytest

from fraudguard.vlm.base import VLMClient, VLMError


class _EchoClient(VLMClient):
    model = "echo-vlm"

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        return f"{self.model}|{mime_type}|{len(image_bytes)}|{system_prompt}|{user_prompt}"


def test_vlm_client_is_abstract() -> None:
    with pytest.raises(TypeError):
        VLMClient()  # type: ignore[abstract]


def test_incomplete_subclass_stays_abstract() -> None:
    class Incomplete(VLMClient):
        model = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


def test_complete_subclass_returns_text() -> None:
    client = _EchoClient()
    text = client.complete(
        image_bytes=b"abc",
        mime_type="image/jpeg",
        system_prompt="sys",
        user_prompt="usr",
    )
    assert text == "echo-vlm|image/jpeg|3|sys|usr"
    assert client.is_mock is False


def test_vlm_error_is_runtime_error() -> None:
    assert issubclass(VLMError, RuntimeError)
    assert str(VLMError("boom")) == "boom"
