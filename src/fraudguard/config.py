"""Typed runtime settings. Override any field with FRAUDGUARD_<FIELD> env vars."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FRAUDGUARD_", extra="ignore")

    blur_threshold: float = 100.0
    phash_duplicate_distance: int = 8
    archive_path: Path = Path("data/archive.json")
    artifacts_dir: Path = Path("artifacts")
    max_image_pixels: int = 50_000_000
