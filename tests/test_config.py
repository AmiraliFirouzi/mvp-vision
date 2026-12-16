from pathlib import Path

import pytest

from fraudguard.config import Settings


def test_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.blur_threshold == 100.0
    assert s.phash_duplicate_distance == 8
    assert s.archive_path == Path("data/archive.json")
    assert s.artifacts_dir == Path("artifacts")
    assert s.max_image_pixels == 50_000_000
    assert s.vlm_mock_mode is True
    assert s.vlm_base_url == ""
    assert s.vlm_api_key is None
    assert s.vlm_model == ""
    assert s.vlm_timeout_seconds == 30.0
    assert s.vlm_max_retries == 1


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_BLUR_THRESHOLD", "42.5")
    monkeypatch.setenv("FRAUDGUARD_ARCHIVE_PATH", "tmp/custom-archive.json")
    monkeypatch.setenv("FRAUDGUARD_ARTIFACTS_DIR", "tmp/custom-artifacts")
    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_MODE", "false")
    monkeypatch.setenv("FRAUDGUARD_VLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("FRAUDGUARD_VLM_API_KEY", "test-key")
    monkeypatch.setenv("FRAUDGUARD_VLM_MODEL", "test-model")
    monkeypatch.setenv("FRAUDGUARD_VLM_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("FRAUDGUARD_VLM_MAX_RETRIES", "3")

    s = Settings(_env_file=None)

    assert s.blur_threshold == 42.5
    assert s.archive_path == Path("tmp/custom-archive.json")
    assert s.artifacts_dir == Path("tmp/custom-artifacts")
    assert s.vlm_mock_mode is False
    assert s.vlm_base_url == "https://example.invalid/v1"
    assert s.vlm_api_key == "test-key"
    assert s.vlm_model == "test-model"
    assert s.vlm_timeout_seconds == 12.5
    assert s.vlm_max_retries == 3


def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_BLUR_THRESHOLD", "not-a-number")

    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_dotenv_file_is_loaded(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "FRAUDGUARD_VLM_MODEL=from-dotenv\nFRAUDGUARD_VLM_MOCK_MODE=false\n",
        encoding="utf-8",
    )

    s = Settings(_env_file=env_file)

    assert s.vlm_model == "from-dotenv"
    assert s.vlm_mock_mode is False
