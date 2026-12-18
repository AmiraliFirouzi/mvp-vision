import re
import tomllib
from pathlib import Path

import pytest

from fraudguard.config import Settings, VLMConnection, missing_vlm_fields


def test_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.blur_threshold == 100.0
    assert s.phash_duplicate_distance == 8
    assert s.archive_path == Path("data/archive.json")
    assert s.artifacts_dir == Path("artifacts")
    assert s.log_dir == Path("logs")
    assert s.store_raw_vlm is False
    assert s.artifact_retention_days == 30
    assert s.max_image_pixels == 50_000_000
    assert s.ela_qualities == (75, 85, 90, 95)
    assert s.vlm_mock_mode is True
    assert s.vlm_mock_sidecar_dir == Path("samples")
    assert s.vlm_base_url == ""
    assert s.vlm_api_key is None
    assert s.vlm_model == ""
    assert s.vlm_a_base_url == ""
    assert s.vlm_a_api_key is None
    assert s.vlm_a_model == ""
    assert s.vlm_b_base_url == ""
    assert s.vlm_b_api_key is None
    assert s.vlm_b_model == ""
    assert s.vlm_connection("a") == VLMConnection("", "", "")
    assert s.vlm_connection("b") == VLMConnection("", "", "")
    assert s.vlm_api_keys() == ()
    assert s.vlm_timeout_seconds == 60.0
    assert s.vlm_max_retries == 1
    assert s.vlm_max_tokens == 2048
    assert s.vlm_typography_check is True
    assert s.vlm_script_check is True
    assert s.vlm_review_enabled is True


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_BLUR_THRESHOLD", "42.5")
    monkeypatch.setenv("FRAUDGUARD_ARCHIVE_PATH", "tmp/custom-archive.json")
    monkeypatch.setenv("FRAUDGUARD_ARTIFACTS_DIR", "tmp/custom-artifacts")
    monkeypatch.setenv("FRAUDGUARD_LOG_DIR", "tmp/custom-logs")
    monkeypatch.setenv("FRAUDGUARD_STORE_RAW_VLM", "true")
    monkeypatch.setenv("FRAUDGUARD_ARTIFACT_RETENTION_DAYS", "7")
    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_MODE", "false")
    monkeypatch.setenv("FRAUDGUARD_VLM_MOCK_SIDECAR_DIR", "tmp/custom-sidecars")
    monkeypatch.setenv("FRAUDGUARD_VLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("FRAUDGUARD_VLM_API_KEY", "test-key")
    monkeypatch.setenv("FRAUDGUARD_VLM_MODEL", "test-model")
    monkeypatch.setenv("FRAUDGUARD_VLM_A_BASE_URL", "https://a.invalid/v1")
    monkeypatch.setenv("FRAUDGUARD_VLM_A_API_KEY", "test-key-a")
    monkeypatch.setenv("FRAUDGUARD_VLM_A_MODEL", "test-model-a")
    monkeypatch.setenv("FRAUDGUARD_VLM_B_BASE_URL", "https://b.invalid/v1")
    monkeypatch.setenv("FRAUDGUARD_VLM_B_API_KEY", "test-key-b")
    monkeypatch.setenv("FRAUDGUARD_VLM_B_MODEL", "test-model-b")
    monkeypatch.setenv("FRAUDGUARD_VLM_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("FRAUDGUARD_VLM_MAX_RETRIES", "3")
    monkeypatch.setenv("FRAUDGUARD_VLM_MAX_TOKENS", "1024")
    monkeypatch.setenv("FRAUDGUARD_VLM_TYPOGRAPHY_CHECK", "false")
    monkeypatch.setenv("FRAUDGUARD_VLM_SCRIPT_CHECK", "false")
    monkeypatch.setenv("FRAUDGUARD_VLM_REVIEW_ENABLED", "false")

    s = Settings(_env_file=None)

    assert s.blur_threshold == 42.5
    assert s.archive_path == Path("tmp/custom-archive.json")
    assert s.artifacts_dir == Path("tmp/custom-artifacts")
    assert s.log_dir == Path("tmp/custom-logs")
    assert s.store_raw_vlm is True
    assert s.artifact_retention_days == 7
    assert s.vlm_mock_mode is False
    assert s.vlm_mock_sidecar_dir == Path("tmp/custom-sidecars")
    assert s.vlm_base_url == "https://example.invalid/v1"
    assert s.vlm_api_key == "test-key"
    assert s.vlm_model == "test-model"
    assert s.vlm_a_base_url == "https://a.invalid/v1"
    assert s.vlm_a_api_key == "test-key-a"
    assert s.vlm_a_model == "test-model-a"
    assert s.vlm_b_base_url == "https://b.invalid/v1"
    assert s.vlm_b_api_key == "test-key-b"
    assert s.vlm_b_model == "test-model-b"
    assert s.vlm_connection("a") == VLMConnection(
        "https://a.invalid/v1", "test-key-a", "test-model-a"
    )
    assert s.vlm_connection("b") == VLMConnection(
        "https://b.invalid/v1", "test-key-b", "test-model-b"
    )
    assert s.vlm_api_keys() == ("test-key", "test-key-a", "test-key-b")
    assert s.vlm_timeout_seconds == 12.5
    assert s.vlm_max_retries == 3
    assert s.vlm_max_tokens == 1024
    assert s.vlm_typography_check is False
    assert s.vlm_script_check is False
    assert s.vlm_review_enabled is False


def test_vlm_connection_role_overrides_fallback_field_by_field() -> None:
    settings = Settings(
        _env_file=None,
        vlm_base_url="https://base.invalid/v1",
        vlm_api_key="base-key",
        vlm_model="base-model",
        vlm_a_model=" strong-a ",
        vlm_b_base_url="https://b.invalid/v1",
        vlm_b_api_key="key-b",
        vlm_b_model="   ",
    )

    assert settings.vlm_connection("a") == VLMConnection(
        "https://base.invalid/v1", "base-key", "strong-a"
    )
    assert settings.vlm_connection("b") == VLMConnection(
        "https://b.invalid/v1", "key-b", "base-model"
    )
    assert settings.vlm_api_keys() == ("base-key", "key-b")
    with pytest.raises(ValueError, match="role"):
        settings.vlm_connection("c")


def test_ela_qualities_env_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_ELA_QUALITIES", "[80, 90, 80]")
    assert Settings(_env_file=None).ela_qualities == (80, 90)
    for bad in ((), (0, 90), (101,), (90, -1)):
        with pytest.raises(ValueError):
            Settings(_env_file=None, ela_qualities=bad)


def test_missing_vlm_fields_lists_empty_env_vars() -> None:
    assert missing_vlm_fields(base_url="", api_key=None, model=" ") == [
        "FRAUDGUARD_VLM_BASE_URL",
        "FRAUDGUARD_VLM_API_KEY",
        "FRAUDGUARD_VLM_MODEL",
    ]
    assert missing_vlm_fields(
        base_url="https://example.invalid/v1", api_key="", model="gemini-test"
    ) == ["FRAUDGUARD_VLM_API_KEY"]
    assert missing_vlm_fields(base_url="u", api_key="k", model="m") == []


def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_BLUR_THRESHOLD", "not-a-number")

    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_artifact_retention_days_must_be_positive() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, artifact_retention_days=0)


def test_dotenv_file_is_loaded(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "FRAUDGUARD_VLM_MODEL=from-dotenv\nFRAUDGUARD_VLM_MOCK_MODE=false\n",
        encoding="utf-8",
    )

    s = Settings(_env_file=env_file)

    assert s.vlm_model == "from-dotenv"
    assert s.vlm_mock_mode is False


def test_scoring_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.weights_base == {"l1": 0.20, "l2": 0.25, "l3": 0.20, "l4": 0.35}
    assert s.weights_edited == {"l1": 0.22, "l2": 0.22, "l3": 0.20, "l4": 0.36}
    assert s.weights_stripped == {"l1": 0.06, "l2": 0.32, "l3": 0.26, "l4": 0.36}
    for weights in (s.weights_base, s.weights_edited, s.weights_stripped):
        assert set(weights) == {"l1", "l2", "l3", "l4"}
        assert sum(weights.values()) == pytest.approx(1.0)
    assert 0 < s.risk_threshold_medium < s.risk_threshold_high < s.risk_threshold_critical <= 100
    assert s.duplicate_penalty == 12.0
    assert s.max_invoice_age_days == 730


def test_scoring_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRAUDGUARD_RISK_THRESHOLD_MEDIUM", "30")
    monkeypatch.setenv("FRAUDGUARD_RISK_THRESHOLD_HIGH", "55")
    monkeypatch.setenv("FRAUDGUARD_RISK_THRESHOLD_CRITICAL", "80")
    monkeypatch.setenv("FRAUDGUARD_DUPLICATE_PENALTY", "15.5")
    monkeypatch.setenv("FRAUDGUARD_MAX_INVOICE_AGE_DAYS", "365")
    monkeypatch.setenv(
        "FRAUDGUARD_WEIGHTS_BASE", '{"l1": 0.1, "l2": 0.2, "l3": 0.3, "l4": 0.4}'
    )

    s = Settings(_env_file=None)

    assert s.risk_threshold_medium == 30.0
    assert s.risk_threshold_high == 55.0
    assert s.risk_threshold_critical == 80.0
    assert s.duplicate_penalty == 15.5
    assert s.max_invoice_age_days == 365
    assert s.weights_base == {"l1": 0.1, "l2": 0.2, "l3": 0.3, "l4": 0.4}


def test_streamlit_theme_config() -> None:
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / ".streamlit" / "config.toml").read_text(encoding="utf-8"))

    assert config["theme"]["base"] == "light"
    assert config["theme"]["primaryColor"].lower() == "#1a4cac"
    assert config["theme"]["backgroundColor"].lower() == "#f4f1ea"
    for key in (
        "primaryColor",
        "backgroundColor",
        "secondaryBackgroundColor",
        "textColor",
        "borderColor",
    ):
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", config["theme"][key])
    assert config["browser"]["gatherUsageStats"] is False


def test_streamlit_dependency_is_declared() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8")
    requirements = [
        line.strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    assert "streamlit>=1.40" in requirements
    assert '"streamlit>=1.40"' in pyproject_text


def test_api_settings_defaults_env_overrides_and_cors_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings(_env_file=None)
    assert defaults.reviews_path == Path("data/reviews.json")
    assert defaults.store_source_document is True
    assert defaults.internal_api_token is None
    assert defaults.cors_allowed_origins == ()
    assert defaults.max_upload_bytes == 15_000_000
    assert defaults.rate_limit_requests == 10
    assert defaults.rate_limit_window_seconds == 60

    monkeypatch.setenv("FRAUDGUARD_INTERNAL_API_TOKEN", "internal-token")
    monkeypatch.setenv("FRAUDGUARD_REVIEWS_PATH", "tmp/reviews.json")
    monkeypatch.setenv("FRAUDGUARD_STORE_SOURCE_DOCUMENT", "false")
    monkeypatch.setenv("FRAUDGUARD_MAX_UPLOAD_BYTES", "2048")
    monkeypatch.setenv("FRAUDGUARD_RATE_LIMIT_REQUESTS", "3")
    monkeypatch.setenv("FRAUDGUARD_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv(
        "FRAUDGUARD_CORS_ALLOWED_ORIGINS",
        '["https://app.example/", "https://app.example", "http://localhost:3000"]',
    )

    configured = Settings(_env_file=None)
    assert configured.internal_api_token == "internal-token"
    assert configured.reviews_path == Path("tmp/reviews.json")
    assert configured.store_source_document is False
    assert configured.max_upload_bytes == 2048
    assert configured.rate_limit_requests == 3
    assert configured.rate_limit_window_seconds == 30
    assert configured.cors_allowed_origins == (
        "https://app.example",
        "http://localhost:3000",
    )

    with pytest.raises(ValueError):
        Settings(_env_file=None, cors_allowed_origins=("*",))
    with pytest.raises(ValueError):
        Settings(_env_file=None, cors_allowed_origins=("app.example",))
    with pytest.raises(ValueError):
        Settings(_env_file=None, max_upload_bytes=10)
    with pytest.raises(ValueError):
        Settings(_env_file=None, rate_limit_requests=0)


def test_doctamper_settings_defaults_env_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings(_env_file=None)
    assert defaults.doctamper_enabled is False
    assert defaults.doctamper_model_dir is None
    assert defaults.doctamper_worker_python is None
    assert defaults.doctamper_worker_script is None
    assert defaults.doctamper_timeout_seconds == 180.0
    assert defaults.doctamper_min_component_area == 16

    monkeypatch.setenv("FRAUDGUARD_DOCTAMPER_ENABLED", "true")
    monkeypatch.setenv("FRAUDGUARD_DOCTAMPER_MODEL_DIR", "tmp/dtd")
    monkeypatch.setenv("FRAUDGUARD_DOCTAMPER_WORKER_PYTHON", "tmp/env/python.exe")
    monkeypatch.setenv("FRAUDGUARD_DOCTAMPER_WORKER_SCRIPT", "tmp/worker.py")
    monkeypatch.setenv("FRAUDGUARD_DOCTAMPER_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("FRAUDGUARD_DOCTAMPER_MIN_COMPONENT_AREA", "8")

    configured = Settings(_env_file=None)
    assert configured.doctamper_enabled is True
    assert configured.doctamper_model_dir == Path("tmp/dtd")
    assert configured.doctamper_worker_python == Path("tmp/env/python.exe")
    assert configured.doctamper_worker_script == Path("tmp/worker.py")
    assert configured.doctamper_timeout_seconds == 30.0
    assert configured.doctamper_min_component_area == 8

    with pytest.raises(ValueError):
        Settings(_env_file=None, doctamper_timeout_seconds=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, doctamper_min_component_area=0)

    root = Path(__file__).resolve().parents[1]
    requirements = (root / "requirements.txt").read_text(encoding="utf-8")
    pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "torch" not in requirements
    assert "torch" not in pyproject_text


def test_phase5_job_api_failover_settings_defaults_env_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    defaults = Settings(_env_file=None)
    assert defaults.database_path == Path("data/fraudguard.db")
    assert defaults.api_docs_enabled is False
    assert defaults.job_timeout_seconds == 300.0
    assert defaults.job_max_attempts == 2
    assert defaults.vlm_failover_max_attempts == 2
    assert defaults.vlm_failover_timeout_seconds == 90.0
    assert defaults.vlm_fallback_connection("a") is None
    assert defaults.vlm_fallback_connection("b") is None

    monkeypatch.setenv("FRAUDGUARD_DATABASE_PATH", "tmp/state.db")
    monkeypatch.setenv("FRAUDGUARD_API_DOCS_ENABLED", "true")
    monkeypatch.setenv("FRAUDGUARD_JOB_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("FRAUDGUARD_JOB_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("FRAUDGUARD_VLM_BASE_URL", "https://base.invalid/v1")
    monkeypatch.setenv("FRAUDGUARD_VLM_API_KEY", "base-key")
    monkeypatch.setenv("FRAUDGUARD_VLM_MODEL", "base-model")
    monkeypatch.setenv("FRAUDGUARD_VLM_A_FALLBACK_MODEL", "fallback-a")
    monkeypatch.setenv("FRAUDGUARD_VLM_B_FALLBACK_BASE_URL", "https://b-fallback.invalid/v1")
    monkeypatch.setenv("FRAUDGUARD_VLM_B_FALLBACK_API_KEY", "fallback-b-key")
    monkeypatch.setenv("FRAUDGUARD_VLM_B_FALLBACK_MODEL", "fallback-b")
    monkeypatch.setenv("FRAUDGUARD_VLM_FAILOVER_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("FRAUDGUARD_VLM_FAILOVER_TIMEOUT_SECONDS", "45")

    configured = Settings(_env_file=None)
    assert configured.database_path == Path("tmp/state.db")
    assert configured.api_docs_enabled is True
    assert configured.job_timeout_seconds == 12.5
    assert configured.job_max_attempts == 3
    assert configured.vlm_failover_max_attempts == 3
    assert configured.vlm_failover_timeout_seconds == 45.0
    assert configured.vlm_fallback_connection("a") == VLMConnection(
        "https://base.invalid/v1", "base-key", "fallback-a"
    )
    assert configured.vlm_fallback_connection("b") == VLMConnection(
        "https://b-fallback.invalid/v1", "fallback-b-key", "fallback-b"
    )
    assert configured.vlm_api_keys() == ("base-key", "fallback-b-key")
    with pytest.raises(ValueError):
        configured.vlm_fallback_connection("c")
    with pytest.raises(ValueError):
        Settings(_env_file=None, job_timeout_seconds=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, job_max_attempts=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, vlm_failover_timeout_seconds=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, vlm_failover_max_attempts=0)


def test_api_dependencies_are_declared() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8")
    requirements = {
        line.strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for dependency in (
        "fastapi>=0.115",
        "uvicorn>=0.30",
        "python-multipart>=0.0.9",
    ):
        assert dependency in requirements
        assert f'"{dependency}"' in pyproject_text
    assert '"httpx>=0.27"' in pyproject_text
