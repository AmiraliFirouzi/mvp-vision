"""Tests for the VLM client contract and backends (no network)."""

import base64
import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from fraudguard.config import Settings
from fraudguard.schemas import InvoiceExtraction, InvoiceItem
from fraudguard.vlm import openai_compatible
from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.mock import MockVLMClient
from fraudguard.vlm.openai_compatible import OpenAICompatibleVLMClient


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
    assert extraction.holder_name is None
    assert extraction.national_id_raw is None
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
    assert raw["document_type"] in {
        "medical_prescription",
        "hospital_bill",
        "auto_repair",
    }
    assert Decimal(str(raw["subtotal"])) == Decimal(str(raw["declared_total"]))
    assert Decimal(str(raw["payable_total"])) == Decimal(str(raw["declared_total"]))
    assert raw["patient_copay"] is None
    assert raw["non_covered_total"] is None
    assert all(item.insurance_share is None and item.patient_share is None for item in items)
    assert payload["visual_anomalies"] == []


class _FakeCompletions:
    def __init__(self, content: str | None, error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))]
        )


def _fake_sdk(
    content: str | None = "{}", error: Exception | None = None
) -> tuple[object, _FakeCompletions]:
    completions = _FakeCompletions(content, error)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


def _complete_openai(client: OpenAICompatibleVLMClient, image_bytes: bytes = b"img") -> str:
    return client.complete(
        image_bytes=image_bytes,
        mime_type="image/png",
        system_prompt="sys",
        user_prompt="usr",
    )


def test_openai_client_passes_expected_request() -> None:
    fake, completions = _fake_sdk(content='{"ok": true}')
    client = OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1",
        api_key="test-key",
        model="test-model",
        client=fake,
    )
    image = b"\x00\x01\x02fake-image"

    text = _complete_openai(client, image)

    assert text == '{"ok": true}'
    assert client.model == "test-model"
    assert client.is_mock is False
    assert len(completions.calls) == 1
    call = completions.calls[0]
    assert call["model"] == "test-model"
    assert call["response_format"] == {"type": "json_object"}
    assert call["temperature"] == 0
    assert call["max_tokens"] == 2048
    assert client.max_tokens == 2048
    messages = call["messages"]
    assert isinstance(messages, list)
    assert messages[0] == {"role": "system", "content": "sys"}
    user_message = messages[1]
    assert user_message["role"] == "user"
    text_part, image_part = user_message["content"]
    assert text_part == {"type": "text", "text": "usr"}
    encoded = base64.b64encode(image).decode("ascii")
    assert image_part == {
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{encoded}"},
    }


def test_openai_client_passes_custom_max_tokens() -> None:
    fake, completions = _fake_sdk(content="{}")
    client = OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1",
        api_key="k",
        model="m",
        max_tokens=4096,
        client=fake,
    )
    _complete_openai(client)
    assert completions.calls[0]["max_tokens"] == 4096


def test_openai_client_none_content_raises_vlm_error() -> None:
    fake, _ = _fake_sdk(content=None)
    client = OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1", api_key="k", model="m", client=fake
    )
    with pytest.raises(VLMError):
        _complete_openai(client)


def test_openai_client_sdk_error_raises_vlm_error() -> None:
    fake, _ = _fake_sdk(error=TimeoutError("timed out"))
    client = OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1", api_key="k", model="m", client=fake
    )
    with pytest.raises(VLMError):
        _complete_openai(client)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_url": "", "api_key": "k", "model": "m"},
        {"base_url": "   ", "api_key": "k", "model": "m"},
        {"base_url": "https://example.invalid/v1", "api_key": "", "model": "m"},
        {"base_url": "https://example.invalid/v1", "api_key": "k", "model": ""},
    ],
)
def test_openai_client_rejects_empty_params(kwargs: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="FRAUDGUARD_VLM_"):
        OpenAICompatibleVLMClient(**kwargs, client=object())


def test_openai_client_error_names_only_missing_fields() -> None:
    with pytest.raises(ValueError) as excinfo:
        OpenAICompatibleVLMClient(
            base_url="", api_key="secret-value", model="gemini-test", client=object()
        )
    message = str(excinfo.value)
    assert "FRAUDGUARD_VLM_BASE_URL" in message
    assert "FRAUDGUARD_VLM_API_KEY" not in message
    assert "FRAUDGUARD_VLM_MODEL" not in message
    assert "secret-value" not in message


def test_openai_client_builds_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_openai(**kwargs: object) -> object:
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(openai_compatible, "OpenAI", fake_openai)

    client = openai_compatible.OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1",
        api_key="secret",
        model="gemini-test",
        timeout=12.5,
        max_retries=3,
    )

    assert captured == {
        "base_url": "https://example.invalid/v1",
        "api_key": "secret",
        "timeout": 12.5,
        "max_retries": 3,
    }
    assert client.model == "gemini-test"
    assert client.is_mock is False


def test_requirements_are_in_sync_with_pyproject() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8")
    requirements = [
        line.strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert "openai>=1.0" in requirements
    for requirement in requirements:
        assert f'"{requirement}"' in pyproject_text


def _tiny_jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.mark.integration
def test_live_vlm_round_trip() -> None:
    settings = Settings()
    if not (settings.vlm_api_key and settings.vlm_base_url and settings.vlm_model):
        pytest.skip("live VLM is not configured (.env or FRAUDGUARD_VLM_* env vars)")
    client = OpenAICompatibleVLMClient(
        base_url=settings.vlm_base_url,
        api_key=settings.vlm_api_key,
        model=settings.vlm_model,
        timeout=settings.vlm_timeout_seconds,
        max_retries=settings.vlm_max_retries,
    )
    text = client.complete(
        image_bytes=_tiny_jpeg(),
        mime_type="image/jpeg",
        system_prompt="You are a test assistant. Reply with JSON only.",
        user_prompt='Look at the image and reply with only this JSON: {"status": "ok"}',
    )
    payload = json.loads(text)
    assert isinstance(payload, dict)
