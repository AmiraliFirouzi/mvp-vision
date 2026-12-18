"""Typed runtime settings. Override any field with FRAUDGUARD_<FIELD> env vars or ``.env``."""

from pathlib import Path
from typing import NamedTuple

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class VLMConnection(NamedTuple):
    """Resolved VLM endpoint settings for one pipeline role (A=extraction, B=review)."""

    base_url: str
    api_key: str
    model: str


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
    store_source_document: bool = True
    reviews_path: Path = Path("data/reviews.json")
    database_path: Path = Path("data/fraudguard.db")
    internal_api_token: str | None = None
    api_docs_enabled: bool = False
    cors_allowed_origins: tuple[str, ...] = ()
    max_upload_bytes: int = Field(default=15_000_000, ge=1024)
    rate_limit_requests: int = Field(default=10, ge=1)
    rate_limit_window_seconds: int = Field(default=60, ge=1)
    job_timeout_seconds: float = Field(default=300.0, gt=0)
    job_max_attempts: int = Field(default=2, ge=1)
    doctamper_enabled: bool = False
    doctamper_model_dir: Path | None = None
    doctamper_worker_python: Path | None = None
    doctamper_worker_script: Path | None = None
    doctamper_timeout_seconds: float = Field(default=180.0, gt=0)
    doctamper_min_component_area: int = Field(default=16, ge=1)
    max_image_pixels: int = 50_000_000
    ela_qualities: tuple[int, ...] = (75, 85, 90, 95)
    vlm_mock_mode: bool = True
    vlm_mock_sidecar_dir: Path | None = Path("samples")
    vlm_base_url: str = ""
    vlm_api_key: str | None = None
    vlm_model: str = ""
    vlm_a_base_url: str = ""
    vlm_a_api_key: str | None = None
    vlm_a_model: str = ""
    vlm_b_base_url: str = ""
    vlm_b_api_key: str | None = None
    vlm_b_model: str = ""
    vlm_a_fallback_base_url: str = ""
    vlm_a_fallback_api_key: str | None = None
    vlm_a_fallback_model: str = ""
    vlm_b_fallback_base_url: str = ""
    vlm_b_fallback_api_key: str | None = None
    vlm_b_fallback_model: str = ""
    vlm_failover_max_attempts: int = Field(default=2, ge=1)
    vlm_failover_timeout_seconds: float = Field(default=90.0, gt=0)
    vlm_timeout_seconds: float = 60.0
    vlm_max_retries: int = 1
    vlm_max_tokens: int = 2048
    vlm_typography_check: bool = True  # VLM-B visual A/B typography pass; skipped in mock/disabled
    vlm_script_check: bool = True  # legacy/unused: digit-script mismatch is deterministic L4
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

    @field_validator("cors_allowed_origins")
    @classmethod
    def _valid_cors_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned: list[str] = []
        for origin in value:
            normalized = origin.strip().rstrip("/")
            if not normalized:
                continue
            if normalized == "*" or not normalized.startswith(("http://", "https://")):
                raise ValueError(
                    "cors_allowed_origins must contain explicit http(s) origins"
                )
            if normalized not in cleaned:
                cleaned.append(normalized)
        return tuple(cleaned)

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

    def vlm_connection(self, role: str = "a") -> VLMConnection:
        """Resolve (base_url, api_key, model) for role ``a`` or ``b``.

        Each field falls back independently to the base ``vlm_*`` setting, so a
        role only needs to override the fields it changes (e.g. only the model).
        """
        if role == "a":
            base_url, api_key, model = (
                self.vlm_a_base_url,
                self.vlm_a_api_key,
                self.vlm_a_model,
            )
        elif role == "b":
            base_url, api_key, model = (
                self.vlm_b_base_url,
                self.vlm_b_api_key,
                self.vlm_b_model,
            )
        else:
            raise ValueError("VLM role must be 'a' or 'b'")
        resolved_api_key = (api_key or "").strip() or (self.vlm_api_key or "").strip()
        return VLMConnection(
            base_url=base_url.strip() or self.vlm_base_url.strip(),
            api_key=resolved_api_key,
            model=model.strip() or self.vlm_model.strip(),
        )

    def vlm_fallback_connection(self, role: str = "a") -> VLMConnection | None:
        """Resolve the optional fallback connection for role ``a`` or ``b``.

        Fallback fields fall back field by field to the role's primary
        connection; when all fallback fields are empty, ``None`` is returned.
        """
        if role == "a":
            raw = (
                self.vlm_a_fallback_base_url,
                self.vlm_a_fallback_api_key,
                self.vlm_a_fallback_model,
            )
        elif role == "b":
            raw = (
                self.vlm_b_fallback_base_url,
                self.vlm_b_fallback_api_key,
                self.vlm_b_fallback_model,
            )
        else:
            raise ValueError("VLM role must be 'a' or 'b'")
        primary = self.vlm_connection(role)
        base_url, api_key, model = (
            raw[0].strip(),
            (raw[1] or "").strip(),
            raw[2].strip(),
        )
        if not (base_url or api_key or model):
            return None
        return VLMConnection(
            base_url=base_url or primary.base_url,
            api_key=api_key or primary.api_key,
            model=model or primary.model,
        )

    def vlm_api_keys(self) -> tuple[str, ...]:
        """Return unique non-empty VLM API keys (base, role and fallback keys)."""
        keys: list[str] = []
        for value in (
            self.vlm_api_key,
            self.vlm_a_api_key,
            self.vlm_b_api_key,
            self.vlm_a_fallback_api_key,
            self.vlm_b_fallback_api_key,
        ):
            stripped = (value or "").strip()
            if stripped and stripped not in keys:
                keys.append(stripped)
        return tuple(keys)
