"""Tests for the VLM client contract and backends (no network)."""

import base64
import hashlib
import io
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from fraudguard.config import Settings
from fraudguard.vlm import factory, openai_compatible
from fraudguard.vlm.base import VLMClient, VLMError
from fraudguard.vlm.factory import build_vlm_client, build_vlm_clients
from fraudguard.vlm.failover import FailoverVLMClient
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


def test_mock_client_without_sidecar_dir_raises_vlm_error() -> None:
    with pytest.raises(VLMError, match="sidecar directory"):
        _complete_mock(MockVLMClient())


def test_mock_client_missing_sidecar_raises_vlm_error(tmp_path: Path) -> None:
    client = MockVLMClient(sidecar_dir=tmp_path)

    with pytest.raises(VLMError, match="vlm-a.*not found"):
        _complete_mock(client, b"no-sidecar-for-this-image")


def test_mock_client_metadata() -> None:
    default = MockVLMClient()
    custom = MockVLMClient(model="custom-mock")
    assert isinstance(default, VLMClient)
    assert default.model == "mock-vlm"
    assert default.role == "a"
    assert default.is_mock is True
    assert custom.model == "custom-mock"
    assert custom.is_mock is True
    with pytest.raises(ValueError, match="role"):
        MockVLMClient(role="c")


def test_mock_client_sidecar_is_returned_verbatim(tmp_path: Path) -> None:
    image_bytes = b"sidecar-image"
    digest = hashlib.sha256(image_bytes).hexdigest()
    sidecar_text = '{"extraction": "from-sidecar", "field_metadata": {}}'
    (tmp_path / f"{digest}.vlm-a.mock.json").write_text(
        sidecar_text, encoding="utf-8"
    )

    client = MockVLMClient(sidecar_dir=tmp_path)
    assert _complete_mock(client, image_bytes) == sidecar_text


def test_mock_client_does_not_fall_back_to_legacy_sidecar(tmp_path: Path) -> None:
    image_bytes = b"legacy-image"
    digest = hashlib.sha256(image_bytes).hexdigest()
    (tmp_path / f"{digest}.mock.json").write_text("{}", encoding="utf-8")

    with pytest.raises(VLMError, match="not found"):
        _complete_mock(MockVLMClient(sidecar_dir=tmp_path), image_bytes)


def test_mock_client_role_b_uses_analysis_id_or_stable_review_key(
    tmp_path: Path,
) -> None:
    payload = {
        "analysis_id": "run-b-1",
        "image_quality": {"is_blurry": False},
        "classical_evidence": [],
        "audit_checks": [],
        "missing_checks": [],
        "analysis_coverage": 1.0,
        "archive_matches": [],
    }
    prompt = (
        "بستهٔ شواهد:\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\nپنل‌ها: original"
    )
    client = MockVLMClient(sidecar_dir=tmp_path, role="b")
    a_digest = hashlib.sha256(b"anything").hexdigest()
    (tmp_path / f"{a_digest}.vlm-a.mock.json").write_text("A", encoding="utf-8")
    with pytest.raises(VLMError, match="vlm-b sidecar not found"):
        client.complete(
            image_bytes=b"anything",
            mime_type="image/png",
            system_prompt="sys",
            user_prompt=prompt,
        )

    (tmp_path / "run-b-1.vlm-b.mock.json").write_text("B-by-id", encoding="utf-8")
    assert (
        client.complete(
            image_bytes=b"different-png-bytes",
            mime_type="image/png",
            system_prompt="sys",
            user_prompt=prompt,
        )
        == "B-by-id"
    )

    (tmp_path / "run-b-1.vlm-b.mock.json").unlink()
    from fraudguard.vlm.review_input import review_key_from_payload

    stable_key = review_key_from_payload(payload)
    (tmp_path / f"{stable_key}.vlm-b.mock.json").write_text(
        "B-by-content", encoding="utf-8"
    )
    assert (
        client.complete(
            image_bytes=b"other-png-bytes",
            mime_type="image/png",
            system_prompt="sys",
            user_prompt=prompt,
        )
        == "B-by-content"
    )


def test_mock_client_role_b_requires_review_package_in_prompt(tmp_path: Path) -> None:
    client = MockVLMClient(sidecar_dir=tmp_path, role="b")
    with pytest.raises(VLMError, match="review package JSON"):
        client.complete(
            image_bytes=b"png",
            mime_type="image/png",
            system_prompt="sys",
            user_prompt="no json here",
        )


def test_mock_client_sidecar_read_error_raises_vlm_error(tmp_path: Path) -> None:
    image_bytes = b"broken-sidecar"
    digest = hashlib.sha256(image_bytes).hexdigest()
    (tmp_path / f"{digest}.vlm-a.mock.json").mkdir()

    client = MockVLMClient(sidecar_dir=tmp_path)
    with pytest.raises(VLMError, match="cannot read"):
        _complete_mock(client, image_bytes)


def test_factory_mock_uses_configured_sidecar_dir(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, vlm_mock_mode=True, vlm_mock_sidecar_dir=tmp_path
    )

    client = build_vlm_client(settings)

    assert isinstance(client, MockVLMClient)
    assert client.sidecar_dir == tmp_path
    assert client.model == "mock-vlm"
    assert client.is_mock is True


def test_factory_mock_explicit_sidecar_dir_override(tmp_path: Path) -> None:
    configured = tmp_path / "configured"
    override = tmp_path / "override"
    settings = Settings(
        _env_file=None, vlm_mock_mode=True, vlm_mock_sidecar_dir=configured
    )

    client = build_vlm_client(settings, sidecar_dir=override)

    assert isinstance(client, MockVLMClient)
    assert client.sidecar_dir == override


def test_factory_real_builds_openai_client_from_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    sentinel = object()

    def fake_client(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(factory, "OpenAICompatibleVLMClient", fake_client)
    settings = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://example.invalid/v1",
        vlm_api_key="test-key",
        vlm_model="test-model",
        vlm_timeout_seconds=12.5,
        vlm_max_retries=2,
        vlm_max_tokens=3072,
    )

    client = build_vlm_client(settings)

    assert client is sentinel
    assert captured == {
        "base_url": "https://example.invalid/v1",
        "api_key": "test-key",
        "model": "test-model",
        "timeout": 12.5,
        "max_retries": 2,
        "max_tokens": 3072,
    }


def test_factory_role_clients_use_role_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict[str, object]] = []

    def fake_client(**kwargs: object) -> object:
        captured.append(kwargs)
        return kwargs["model"]

    monkeypatch.setattr(factory, "OpenAICompatibleVLMClient", fake_client)
    settings = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://base.invalid/v1",
        vlm_api_key="base-key",
        vlm_model="base-model",
        vlm_a_model="strong-a",
        vlm_b_base_url="https://b.invalid/v1",
        vlm_b_api_key="key-b",
        vlm_b_model="cheap-b",
        vlm_timeout_seconds=9.5,
        vlm_max_retries=2,
        vlm_max_tokens=1500,
    )

    client_a, client_b = build_vlm_clients(settings)

    assert (client_a, client_b) == ("strong-a", "cheap-b")
    assert captured == [
        {
            "base_url": "https://base.invalid/v1",
            "api_key": "base-key",
            "model": "strong-a",
            "timeout": 9.5,
            "max_retries": 2,
            "max_tokens": 1500,
        },
        {
            "base_url": "https://b.invalid/v1",
            "api_key": "key-b",
            "model": "cheap-b",
            "timeout": 9.5,
            "max_retries": 2,
            "max_tokens": 1500,
        },
    ]


def test_factory_mock_role_clients_share_sidecar(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        vlm_mock_mode=True,
        vlm_mock_sidecar_dir=tmp_path,
        vlm_a_model="strong-a",
        vlm_b_model="cheap-b",
    )

    client_a, client_b = build_vlm_clients(settings)

    assert isinstance(client_a, MockVLMClient)
    assert isinstance(client_b, MockVLMClient)
    assert client_a is not client_b
    assert client_a.model == client_b.model == "mock-vlm"
    assert client_a.role == "a"
    assert client_b.role == "b"
    assert client_a.sidecar_dir == client_b.sidecar_dir == tmp_path


def test_factory_mock_roles_can_return_different_responses(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        vlm_mock_mode=True,
        vlm_mock_sidecar_dir=tmp_path,
    )
    client_a, client_b = build_vlm_clients(settings)
    image_bytes = b"source-sha-image"
    digest = hashlib.sha256(image_bytes).hexdigest()
    (tmp_path / f"{digest}.vlm-a.mock.json").write_text("A-response", encoding="utf-8")
    review_payload = {
        "analysis_id": "run-role-test",
        "image_quality": {},
        "classical_evidence": [],
        "audit_checks": [],
        "missing_checks": [],
        "analysis_coverage": 1.0,
        "archive_matches": [],
    }
    (tmp_path / "run-role-test.vlm-b.mock.json").write_text(
        "B-response", encoding="utf-8"
    )
    prompt = json.dumps(review_payload, ensure_ascii=False)

    assert (
        client_a.complete(
            image_bytes=image_bytes,
            mime_type="image/jpeg",
            system_prompt="sys-a",
            user_prompt="usr-a",
        )
        == "A-response"
    )
    assert (
        client_b.complete(
            image_bytes=b"sheet-png",
            mime_type="image/png",
            system_prompt="sys-b",
            user_prompt=prompt,
        )
        == "B-response"
    )


def test_factory_real_rejects_incomplete_settings() -> None:
    settings = Settings(_env_file=None, vlm_mock_mode=False)

    with pytest.raises(ValueError, match="FRAUDGUARD_VLM_"):
        build_vlm_client(settings)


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
    with pytest.raises(VLMError) as excinfo:
        _complete_openai(client)
    assert excinfo.value.transient is True


def test_openai_client_classifies_transient_and_permanent_errors() -> None:
    class _RateLimitError(Exception):
        status_code = 429

    rate_fake, _ = _fake_sdk(error=_RateLimitError("rate limited"))
    rate_client = OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1",
        api_key="k",
        model="m",
        client=rate_fake,
    )
    with pytest.raises(VLMError) as rate_exc:
        _complete_openai(rate_client)
    assert rate_exc.value.transient is True
    assert rate_exc.value.status_code == 429

    bad_fake, _ = _fake_sdk(error=ValueError("bad request"))
    bad_client = OpenAICompatibleVLMClient(
        base_url="https://example.invalid/v1",
        api_key="k",
        model="m",
        client=bad_fake,
    )
    with pytest.raises(VLMError) as bad_exc:
        _complete_openai(bad_client)
    assert bad_exc.value.transient is False
    assert bad_exc.value.status_code is None


class _StubVLM(VLMClient):
    is_mock = False

    def __init__(self, model: str, outcomes: list[object], *, delay: float = 0.0) -> None:
        self.model = model
        self._outcomes = list(outcomes)
        self._delay = delay
        self.calls = 0

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.calls += 1
        if self._delay:
            time.sleep(self._delay)
        outcome = self._outcomes[min(self.calls - 1, len(self._outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return str(outcome)


def test_failover_client_switches_only_on_transient_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transient = VLMError("temporary rate limit", transient=True, status_code=429)
    primary = _StubVLM("primary-model", [transient])
    fallback = _StubVLM("fallback-model", ["fallback-ok"])
    client = FailoverVLMClient(
        primary, fallback, role="a", max_attempts=2, overall_timeout_seconds=5.0
    )

    with caplog.at_level("INFO", logger="fraudguard.vlm.failover"):
        text = _complete_openai(client)  # type: ignore[arg-type]

    assert text == "fallback-ok"
    assert primary.calls == 1
    assert fallback.calls == 1
    assert client.model == "fallback-model"
    assert client.provider == "fallback"
    joined = " ".join(record.getMessage() for record in caplog.records)
    assert "role=a" in joined
    assert "provider=fallback" in joined
    assert "fallback-model" in joined
    assert "secret" not in joined.lower()

    permanent_primary = _StubVLM(
        "primary-model", [VLMError("schema error", transient=False)]
    )
    permanent_fallback = _StubVLM("fallback-model", ["must-not-run"])
    permanent = FailoverVLMClient(
        permanent_primary,
        permanent_fallback,
        role="b",
        max_attempts=2,
        overall_timeout_seconds=5.0,
    )
    with pytest.raises(VLMError, match="schema error") as excinfo:
        _complete_openai(permanent)  # type: ignore[arg-type]
    assert excinfo.value.transient is False
    assert permanent_primary.calls == 1
    assert permanent_fallback.calls == 0
    assert permanent.provider == "primary"
    assert permanent.model == "primary-model"


def test_failover_client_bounds_attempts_and_overall_timeout() -> None:
    both_fail_primary = _StubVLM("primary-model", [VLMError("429", transient=True)])
    both_fail_fallback = _StubVLM("fallback-model", [VLMError("503", transient=True)])
    both = FailoverVLMClient(
        both_fail_primary,
        both_fail_fallback,
        role="a",
        max_attempts=2,
        overall_timeout_seconds=5.0,
    )
    with pytest.raises(VLMError) as excinfo:
        _complete_openai(both)  # type: ignore[arg-type]
    assert excinfo.value.transient is True
    assert both_fail_primary.calls == 1
    assert both_fail_fallback.calls == 1
    assert both.provider == "fallback"

    bounded_primary = _StubVLM("primary-model", [VLMError("429", transient=True)])
    bounded_fallback = _StubVLM("fallback-model", ["must-not-run"])
    bounded = FailoverVLMClient(
        bounded_primary,
        bounded_fallback,
        role="a",
        max_attempts=1,
        overall_timeout_seconds=5.0,
    )
    with pytest.raises(VLMError):
        _complete_openai(bounded)  # type: ignore[arg-type]
    assert bounded_primary.calls == 1
    assert bounded_fallback.calls == 0
    assert bounded.provider == "primary"

    slow_primary = _StubVLM("slow-model", ["late"], delay=0.25)
    slow_fallback = _StubVLM("fallback-model", ["must-not-run"])
    timed = FailoverVLMClient(
        slow_primary,
        slow_fallback,
        role="a",
        max_attempts=2,
        overall_timeout_seconds=0.05,
    )
    started = time.monotonic()
    with pytest.raises(VLMError) as timeout_exc:
        _complete_openai(timed)  # type: ignore[arg-type]
    elapsed = time.monotonic() - started
    assert timeout_exc.value.transient is True
    assert elapsed < 0.2
    assert slow_fallback.calls == 0
    assert timed.provider == "primary"
    assert timed.model == "slow-model"


def test_factory_wraps_real_client_with_role_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, object]] = []

    def fake_client(**kwargs: object) -> object:
        captured.append(kwargs)
        return SimpleNamespace(model=kwargs["model"], is_mock=False)

    monkeypatch.setattr(factory, "OpenAICompatibleVLMClient", fake_client)
    settings = Settings(
        _env_file=None,
        vlm_mock_mode=False,
        vlm_base_url="https://base.invalid/v1",
        vlm_api_key="base-key",
        vlm_model="base-model",
        vlm_a_fallback_model="fallback-a",
        vlm_b_fallback_base_url="https://b-fallback.invalid/v1",
        vlm_b_fallback_api_key="fallback-key",
        vlm_b_fallback_model="fallback-b",
        vlm_failover_max_attempts=1,
        vlm_failover_timeout_seconds=15.0,
    )

    client_a = build_vlm_client(settings, role="a")
    client_b = build_vlm_client(settings, role="b")

    assert isinstance(client_a, FailoverVLMClient)
    assert isinstance(client_b, FailoverVLMClient)
    assert client_a.model == "base-model"
    assert client_a.max_attempts == 1
    assert client_a.overall_timeout_seconds == 15.0
    assert client_b.model == "base-model"
    assert captured[0]["base_url"] == "https://base.invalid/v1"
    assert captured[0]["model"] == "base-model"
    assert captured[1]["model"] == "fallback-a"
    assert captured[2]["base_url"] == "https://base.invalid/v1"
    assert captured[2]["model"] == "base-model"
    assert captured[3]["base_url"] == "https://b-fallback.invalid/v1"
    assert captured[3]["model"] == "fallback-b"
    assert "fallback-key" not in repr(client_b)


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
