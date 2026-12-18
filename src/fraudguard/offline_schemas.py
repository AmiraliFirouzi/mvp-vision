"""Data contracts for the standalone classical (VLM-free) edition.

All models forbid unknown fields. Public/internal/verdict/status enums are
distinct from the VLM edition so callers can never confuse a classical
screening result with a content-checked VLM result.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fraudguard.schemas import (
    CheckStatus,
    EvidenceItem,
    Finding,
    Hotspot,
    ImageInfo,
    Layer0Report,
    Layer1Report,
    Layer2Report,
    MetadataState,
)

CONTENT_NOT_CHECKED_FA = (
    "محتوا و فیلدهای سند در این نسخه بررسی نشده‌اند؛ خروجی صرفاً غربالگری "
    "شواهد فایل/تصویر است و به‌تنهایی سند را سالم اعلام نمی‌کند."
)
OFFLINE_LIMITATIONS_FA: tuple[str, ...] = (
    CONTENT_NOT_CHECKED_FA,
    "این نسخه بدون خواندن محتوا (بدون OCR/استخراج) است؛ جمع‌ها، تاریخ‌ها، اعتبار کد "
    "ملی، جابه‌جایی نقش‌ها و تغییر متن به‌صورت محتوایی تأیید نمی‌شوند.",
    "کاندیدهای با شدت متوسط/پایین (از جمله L2_LINE_CONSISTENCY و "
    "L1_EDIT_HISTORY) کالیبره‌نشده و کمکی‌اند و به‌تنهایی شاهد قوی نیستند.",
    "آستانه‌ها بدون دادهٔ برچسب‌دار/Ground Truth انتخاب شده‌اند؛ هیچ ادعای دقت "
    "واقعی مجاز نیست.",
    "شواهد کلاسیک HIGH/CRITICAL معتبر فقط نشانهٔ نیازمند بررسی انسانی‌اند و حکم "
    "قطعی یا اعلام سلامت سند نیستند.",
)


class OfflinePublicStatus(StrEnum):
    """Public status values exclusive to the classical offline edition."""

    CLASSICAL_REVIEW_SUGGESTED = "CLASSICAL_REVIEW_SUGGESTED"
    CONTENT_REVIEW_REQUIRED = "CONTENT_REVIEW_REQUIRED"
    RESUBMIT_REQUIRED = "RESUBMIT_REQUIRED"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"


class OfflineVerdict(StrEnum):
    """Internal verdict values exclusive to the classical offline edition.

    There is intentionally no "NO_SIGNIFICANT_SIGNAL"/healthy value: content is
    never read in this edition, so absence of classical findings only means a
    content/human review is still required.
    """

    CLASSICAL_SUSPICION = "CLASSICAL_SUSPICION"
    CLASSICAL_HIGH_SUSPICION = "CLASSICAL_HIGH_SUSPICION"
    CONTENT_REVIEW_REQUIRED = "CONTENT_REVIEW_REQUIRED"
    IMAGE_QUALITY_INSUFFICIENT = "IMAGE_QUALITY_INSUFFICIENT"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"


class OfflinePriority(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class OfflineAnalysisStatus(StrEnum):
    """Completeness of classical checks only (content is never checked)."""

    CLASSICAL_COMPLETE = "CLASSICAL_COMPLETE"
    CLASSICAL_PARTIAL = "CLASSICAL_PARTIAL"
    CLASSICAL_INSUFFICIENT = "CLASSICAL_INSUFFICIENT"
    FAILED = "FAILED"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OfflineAnalysisRequest(StrictModel):
    """Input for the offline analyzer; no claim amount/date content fields."""

    file_path: Path | None = None
    file_bytes: bytes | None = None
    claim_id: str | None = None

    @model_validator(mode="after")
    def _exactly_one_source(self) -> OfflineAnalysisRequest:
        if (self.file_path is None) == (self.file_bytes is None):
            raise ValueError("provide exactly one of file_path or file_bytes")
        return self


class OfflinePublicResult(StrictModel):
    """Conservative user-facing result; fixed safe messages only."""

    status: OfflinePublicStatus
    message_fa: str = Field(min_length=1)
    analysis_id: str = Field(min_length=1)

    @field_validator("message_fa", "analysis_id")
    @classmethod
    def _non_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class OfflineInternalResult(StrictModel):
    """Internal screening result for human/classical review."""

    verdict: OfflineVerdict
    priority: OfflinePriority
    review_required: bool = True
    analysis_status: OfflineAnalysisStatus
    classical_coverage: float = Field(ge=0.0, le=1.0)
    content_checked: Literal[False] = False
    strong_evidence_groups: list[list[str]] = Field(default_factory=list)
    weak_evidence_ids: list[str] = Field(default_factory=list)
    auxiliary_evidence_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    suggested_action_fa: str = Field(min_length=1)


class OfflineEvidencePackage(StrictModel):
    """Classical evidence package; content fields of the VLM package are absent."""

    analysis_id: str = Field(min_length=1)
    image_quality: dict[str, Any] = Field(default_factory=dict)
    classical_evidence: list[EvidenceItem] = Field(default_factory=list)
    check_statuses: dict[str, CheckStatus] = Field(default_factory=dict)
    missing_checks: list[str] = Field(default_factory=list)
    classical_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    archive_matches: list[dict[str, Any]] = Field(default_factory=list)
    content_checked: Literal[False] = False

    @field_validator("analysis_id")
    @classmethod
    def _non_blank_analysis_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("analysis_id must not be blank")
        return value


class OfflineMetadataSummary(StrictModel):
    """Compact metadata summary derived from layer 1 (no PII values)."""

    metadata_state: MetadataState
    exif_fields_count: int = Field(ge=0)
    xmp_fields_count: int = Field(ge=0)
    xmp_history_events: int = Field(ge=0)
    editor_markers: list[str] = Field(default_factory=list)
    messenger_markers: list[str] = Field(default_factory=list)
    timestamp_anomalies_count: int = Field(ge=0)
    dimension_mismatch_detected: bool = False
    metadata_conflicts_count: int = Field(default=0, ge=0)
    file_structure: dict[str, Any] = Field(default_factory=dict)


class OfflineAnalysisReport(StrictModel):
    """Complete offline analysis result (no layer3/layer4/VLM fields)."""

    schema_version: int = 1
    analysis_id: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    claim_id: str | None = None
    image: ImageInfo
    layer0: Layer0Report
    layer1: Layer1Report
    layer2: Layer2Report
    hotspots: list[Hotspot] = Field(default_factory=list)
    metadata_summary: OfflineMetadataSummary
    line_consistency_candidates: list[EvidenceItem] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    evidence_package: OfflineEvidencePackage
    public_result: OfflinePublicResult
    internal_result: OfflineInternalResult
    content_checked: Literal[False] = False
    limitations_fa: list[str] = Field(default_factory=lambda: list(OFFLINE_LIMITATIONS_FA))
    errors: list[str] = Field(default_factory=list)
    durations_ms: dict[str, int] = Field(default_factory=dict)
    plain_report_fa: str = ""
    policy_version: str = Field(min_length=1)

    @field_validator("analysis_id")
    @classmethod
    def _non_blank_analysis_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("analysis_id must not be blank")
        return value

    @field_validator("durations_ms")
    @classmethod
    def _non_negative_durations(cls, value: dict[str, int]) -> dict[str, int]:
        if any(duration < 0 for duration in value.values()):
            raise ValueError("durations_ms values must be non-negative")
        return value

    @model_validator(mode="after")
    def _identifiers_match(self) -> OfflineAnalysisReport:
        if self.public_result.analysis_id != self.analysis_id:
            raise ValueError("public_result.analysis_id must match analysis_id")
        if self.evidence_package.analysis_id != self.analysis_id:
            raise ValueError("evidence_package.analysis_id must match analysis_id")
        return self
