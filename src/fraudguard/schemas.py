"""Pydantic v2 data contracts exchanged between fraudguard layers.

All models reject unknown fields (``extra="forbid"``) so contract drift fails fast.
Layer 0 and layer 1 models only; later layers extend this module in their own step.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LayerStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    SKIPPED = "skipped"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class MetadataState(StrEnum):
    INTACT = "intact"
    EDITED = "edited"
    STRIPPED_MESSENGER = "stripped_messenger"
    STRIPPED_UNKNOWN = "stripped_unknown"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(StrictModel):
    code: str
    severity: Severity
    title_fa: str
    detail_fa: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    layer: int = Field(ge=0, le=4)


class AnalysisRequest(StrictModel):
    file_path: Path | None = None
    file_bytes: bytes | None = None
    declared_total: Decimal | None = None
    declared_date: str | None = None
    claim_id: str | None = None

    @model_validator(mode="after")
    def _exactly_one_source(self) -> Self:
        if (self.file_path is None) == (self.file_bytes is None):
            raise ValueError("provide exactly one of file_path or file_bytes")
        return self


class ImageInfo(StrictModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    mode: str
    format: str
    sha256: str
    pixel_count: int = Field(gt=0)


class DuplicateCandidate(StrictModel):
    doc_id: str
    filename: str
    hamming_distance: int = Field(ge=0, le=64)
    created_at: datetime


class ArchiveEntry(StrictModel):
    doc_id: str
    phash_hex: str = Field(pattern=r"^[0-9a-f]{16}$")
    filename: str
    created_at: datetime
    source: str


class TimestampAnomaly(StrictModel):
    field: str
    value: str
    reason_fa: str


class Layer0Report(StrictModel):
    status: LayerStatus = LayerStatus.OK
    blur_score: float = Field(ge=0)
    is_blurry: bool
    phash_hex: str = Field(pattern=r"^[0-9a-f]{16}$")
    duplicate_candidates: list[DuplicateCandidate] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class Layer1Report(StrictModel):
    status: LayerStatus = LayerStatus.OK
    metadata_state: MetadataState
    exif: dict[str, str] = Field(default_factory=dict)
    xmp: dict[str, str] = Field(default_factory=dict)
    editor_markers: list[str] = Field(default_factory=list)
    messenger_markers: list[str] = Field(default_factory=list)
    timestamp_anomalies: list[TimestampAnomaly] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
