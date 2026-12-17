"""Typed runtime settings. Override any field with FRAUDGUARD_<FIELD> env vars or ``.env``."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def missing_vlm_fields(*, base_url: str, api_key: str | None, model: str) -> list[str]:
    """Return the env-var names of required real-VLM settings that are empty."""
    fields = (
        ("FRAUDGUARD_VLM_BASE_URL", base_url),
        ("FRAUDGUARD_VLM_API_KEY", api_key or ""),
        ("FRAUDGUARD_VLM_MODEL", model),
    )
    return [name for name, value in fields if not value.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FRAUDGUARD_", env_file=".env", extra="ignore")

    blur_threshold: float = 100.0
    phash_duplicate_distance: int = 8
    archive_path: Path = Path("data/archive.json")
    artifacts_dir: Path = Path("artifacts")
    log_dir: Path = Path("logs")
    store_raw_vlm: bool = False
    artifact_retention_days: int = Field(default=30, ge=1)
    max_image_pixels: int = 50_000_000
    vlm_mock_mode: bool = True
    vlm_mock_sidecar_dir: Path | None = Path("samples")
    vlm_base_url: str = ""
    vlm_api_key: str | None = None
    vlm_model: str = ""
    vlm_timeout_seconds: float = 60.0
    vlm_max_retries: int = 1
    vlm_max_tokens: int = 2048
    vlm_typography_check: bool = True
    vlm_script_check: bool = True
    vlm_review_enabled: bool = True
    weights_base: dict[str, float] = Field(
        default_factory=lambda: {"l1": 0.20, "l2": 0.25, "l3": 0.20, "l4": 0.35}
    )
    weights_edited: dict[str, float] = Field(
        default_factory=lambda: {"l1": 0.22, "l2": 0.22, "l3": 0.20, "l4": 0.36}
    )
    weights_stripped: dict[str, float] = Field(
        default_factory=lambda: {"l1": 0.06, "l2": 0.32, "l3": 0.26, "l4": 0.36}
    )
    risk_threshold_medium: float = 25.0
    risk_threshold_high: float = 50.0
    risk_threshold_critical: float = 75.0
    duplicate_penalty: float = 12.0
    max_invoice_age_days: int = 730
