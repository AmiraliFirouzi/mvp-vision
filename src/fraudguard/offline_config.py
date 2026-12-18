"""Standalone settings for the classical/VLM-free edition.

This is a plain pydantic model, not a ``BaseSettings``: it never reads ``.env``
or process environment variables and contains no VLM fields, keys or models.
Default paths follow the existing project layout so the SQLite pHash archive
and its legacy JSON migration keep working unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OfflineSettings(BaseModel):
    """Settings for layers 0-2, line consistency and offline API/dashboard."""

    model_config = ConfigDict(extra="forbid")

    blur_threshold: float = 100.0
    phash_duplicate_distance: int = Field(default=8, ge=0, le=64)
    archive_path: Path = Path("data/archive.json")
    artifacts_dir: Path = Path("artifacts")
    log_dir: Path = Path("logs")
    store_source_document: bool = True
    artifact_retention_days: int = Field(default=30, ge=1)
    max_image_pixels: int = Field(default=50_000_000, gt=0)
    ela_qualities: tuple[int, ...] = (75, 85, 90, 95)
    doctamper_enabled: Literal[False] = False  # DocTamper stays disabled in this edition
    max_upload_bytes: int = Field(default=15_000_000, ge=1024)
    api_docs_enabled: bool = False
    internal_api_token: str | None = None

    @field_validator("ela_qualities")
    @classmethod
    def _valid_ela_qualities(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if not value:
            raise ValueError("ela_qualities must contain at least one JPEG quality")
        unique: list[int] = []
        for quality in value:
            if isinstance(quality, bool) or not 1 <= int(quality) <= 100:
                raise ValueError("ela_qualities values must be integers between 1 and 100")
            if int(quality) not in unique:
                unique.append(int(quality))
        return tuple(unique)
