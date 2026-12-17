"""Typed runtime settings. Override any field with FRAUDGUARD_<FIELD> env vars or ``.env``."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FRAUDGUARD_", env_file=".env", extra="ignore")

    blur_threshold: float = 100.0
    phash_duplicate_distance: int = 8
    archive_path: Path = Path("data/archive.json")
    artifacts_dir: Path = Path("artifacts")
    max_image_pixels: int = 50_000_000
    vlm_mock_mode: bool = True
    vlm_base_url: str = ""
    vlm_api_key: str | None = None
    vlm_model: str = ""
    vlm_timeout_seconds: float = 30.0
    vlm_max_retries: int = 1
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
