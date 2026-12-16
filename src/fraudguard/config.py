"""Typed runtime settings. Override any field with FRAUDGUARD_<FIELD> env vars or ``.env``."""

from pathlib import Path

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
