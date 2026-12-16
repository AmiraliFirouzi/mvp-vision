"""Pydantic v2 data contracts exchanged between fraudguard layers.

All models reject unknown fields (``extra="forbid"``) so contract drift fails fast.
Layer 0, 1 and 2 models; later layers extend this module in their own step.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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


class Hotspot(StrictModel):
    bbox: tuple[int, int, int, int]
    score: float = Field(ge=0, le=100)
    method: str

    @field_validator("bbox")
    @classmethod
    def _valid_bbox(cls, value: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        x, y, w, h = value
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            raise ValueError("bbox must be (x, y, w, h) with x,y >= 0 and w,h > 0")
        return value


class PixelForensicsResult(StrictModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    method: str
    score: float = Field(ge=0, le=100)
    heatmap: np.ndarray = Field(exclude=True, repr=False)

    @field_validator("heatmap")
    @classmethod
    def _valid_heatmap(cls, value: np.ndarray) -> np.ndarray:
        if value.ndim != 2 or value.size == 0:
            raise ValueError("heatmap must be a non-empty 2D array")
        if value.dtype != np.float32:
            raise ValueError("heatmap must have dtype float32")
        if not np.isfinite(value).all() or value.min() < -1e-6 or value.max() > 1 + 1e-6:
            raise ValueError("heatmap values must be within [0, 1]")
        return value


class Layer2Report(StrictModel):
    status: LayerStatus = LayerStatus.OK
    heatmap_path: str | None = None
    overlay_path: str | None = None
    hotspots: list[Hotspot] = Field(default_factory=list)
    pixel_risk: float = Field(default=0.0, ge=0, le=100)
    findings: list[Finding] = Field(default_factory=list)
