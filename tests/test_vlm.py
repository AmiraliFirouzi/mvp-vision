"""Tests for the VLM client contract and backends (no network)."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from fraudguard.schemas import InvoiceExtraction, InvoiceItem
from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.mock import MockVLMClient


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


def _complete_mock(client: MockVLMClient, image_bytes: bytes = b"invoice-bytes") -> str:
    return client.complete(
        image_bytes=image_bytes,
        mime_type="image/jpeg",
        system_prompt="sys",
        user_prompt="usr",
    )


def test_mock_client_returns_valid_extraction_json() -> None:
    text = _complete_mock(MockVLMClient())
    payload = json.loads(text)
    extraction = InvoiceExtraction.model_validate(payload["extraction"])

    assert extraction.vendor_name
    assert extraction.items
    assert extraction.declared_total is not None
    narrative = payload["narrative_fa"]
    assert isinstance(narrative, str) and narrative
    assert not any(ch.isdigit() for ch in narrative)


def test_mock_client_is_deterministic() -> None:
    client = MockVLMClient()
    assert _complete_mock(client, b"same-bytes") == _complete_mock(client, b"same-bytes")


def test_mock_client_varies_with_bytes() -> None:
    client = MockVLMClient()
    assert _complete_mock(client, b"bytes-a") != _complete_mock(client, b"bytes-b")


def test_mock_client_metadata() -> None:
    default = MockVLMClient()
    custom = MockVLMClient(model="custom-mock")
    assert isinstance(default, VLMClient)
    assert default.model == "mock-vlm"
    assert default.is_mock is True
    assert custom.model == "custom-mock"
    assert custom.is_mock is True


def test_mock_client_sidecar_is_returned_verbatim(tmp_path: Path) -> None:
    image_bytes = b"sidecar-image"
    digest = hashlib.sha256(image_bytes).hexdigest()
    sidecar_text = '{"extraction": "from-sidecar", "narrative_fa": "متن کنار"}'
    (tmp_path / f"{digest}.mock.json").write_text(sidecar_text, encoding="utf-8")

    client = MockVLMClient(sidecar_dir=tmp_path)
    assert _complete_mock(client, image_bytes) == sidecar_text


def test_mock_client_sidecar_read_error_raises_vlm_error(tmp_path: Path) -> None:
    image_bytes = b"broken-sidecar"
    digest = hashlib.sha256(image_bytes).hexdigest()
    (tmp_path / f"{digest}.mock.json").mkdir()

    client = MockVLMClient(sidecar_dir=tmp_path)
    with pytest.raises(VLMError):
        _complete_mock(client, image_bytes)


def test_mock_client_totals_are_consistent() -> None:
    payload = json.loads(_complete_mock(MockVLMClient(), b"totals"))
    raw = payload["extraction"]
    items = [InvoiceItem.model_validate(item) for item in raw["items"]]
    line_totals = []
    for item in items:
        assert item.quantity is not None
        assert item.unit_price is not None
        assert item.line_total is not None
        assert item.line_total == item.quantity * item.unit_price
        line_totals.append(item.line_total)
    assert Decimal(str(raw["declared_total"])) == sum(line_totals, Decimal("0"))
