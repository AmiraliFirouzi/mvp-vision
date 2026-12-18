"""Pydantic v2 data contracts exchanged between fraudguard layers.

All models reject unknown fields (``extra="forbid"``) so contract drift fails fast.
Layer 0 to 4 models plus the final ``AnalysisReport``.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Self

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class LayerStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    SKIPPED = "skipped"


class CheckStatus(StrEnum):
    """Outcome of an individual sub-check/evidence source (zero-training plan §5.1).

    ``ERROR`` must never be collapsed with ``PASSED``/``NOT_APPLICABLE`` so a
    failed check is not mistaken for "no finding".
    """

    PASSED = "passed"
    FOUND = "found"
    ERROR = "error"
    SKIPPED = "skipped"
    NOT_APPLICABLE = "not_applicable"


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


class EvidenceKind(StrEnum):
    """Origin class of one evidence item (updated zero-training plan §5.3)."""

    CLASSICAL_IMAGE = "CLASSICAL_IMAGE"
    FILE_METADATA = "FILE_METADATA"
    VLM_EXTRACTION = "VLM_EXTRACTION"
    VLM_VISUAL = "VLM_VISUAL"
    DETERMINISTIC_AUDIT = "DETERMINISTIC_AUDIT"
    ARCHIVE_MATCH = "ARCHIVE_MATCH"
    VLM_REVIEW = "VLM_REVIEW"


class VerificationStatus(StrEnum):
    """Verification state of one evidence item (updated plan §5.3)."""

    UNVERIFIED = "UNVERIFIED"
    CONFIRMED = "CONFIRMED"
    CONTRADICTED = "CONTRADICTED"
    NOT_REQUIRED = "NOT_REQUIRED"


# All layer-3 VLM-A findings and the layer-4 checks derived from its extraction
# share this lineage so they can never become independent policy groups.
VLM_A_LINEAGE_ID = "vlm-a-extraction"


class ReadStatus(StrEnum):
    """How reliably VLM-A read an important extracted field (plan §6.3)."""

    READABLE = "READABLE"
    UNREADABLE = "UNREADABLE"
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"


class DocumentType(StrEnum):
    MEDICAL_PRESCRIPTION = "medical_prescription"
    HOSPITAL_BILL = "hospital_bill"
    MEDICAL_CERTIFICATE = "medical_certificate"
    AUTO_REPAIR = "auto_repair"
    POLICE_REPORT = "police_report"
    GENERAL_INVOICE = "general_invoice"
    UNKNOWN = "unknown"


class PublicStatus(StrEnum):
    """User-facing status values (zero-training plan §4.1)."""

    RESUBMIT_REQUIRED = "RESUBMIT_REQUIRED"
    UNDER_REVIEW = "UNDER_REVIEW"
    NO_SIGNIFICANT_SIGNAL = "NO_SIGNIFICANT_SIGNAL"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"


class InternalVerdict(StrEnum):
    """Internal team verdict values (zero-training plan §4.2)."""

    NO_SIGNIFICANT_SIGNAL = "NO_SIGNIFICANT_SIGNAL"
    SUSPICIOUS = "SUSPICIOUS"
    HIGH_SUSPICION = "HIGH_SUSPICION"
    INCONCLUSIVE = "INCONCLUSIVE"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"


class InternalPriority(StrEnum):
    """Internal review queue priority (zero-training plan §4.3)."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class AnalysisStatus(StrEnum):
    """Completeness of the analysis pipeline (zero-training plan §5.7)."""

    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    INSUFFICIENT = "INSUFFICIENT"
    FAILED = "FAILED"


class ReviewAssessment(StrEnum):
    """VLM-B assessment values allowed in ``VLMReviewResult`` (plan §5.6)."""

    NO_SIGNIFICANT_SIGNAL = "NO_SIGNIFICANT_SIGNAL"
    SUSPICIOUS = "SUSPICIOUS"
    HIGH_SUSPICION = "HIGH_SUSPICION"
    INCONCLUSIVE = "INCONCLUSIVE"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(StrictModel):
    code: str
    severity: Severity
    title_fa: str
    detail_fa: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    layer: int = Field(ge=0, le=4)


class EvidenceItem(StrictModel):
    """Standard evidence item produced by a classical detector or VLM sub-check.

    ``status`` uses :class:`CheckStatus`; ``raw_metrics`` keeps method-specific
    numbers for internal review/VLM-B; ``applicable``/``applicability_reason_fa``
    and ``limitations_fa`` record whether and how far the method applied
    (zero-training plan §5.2).
    """

    evidence_id: str = Field(min_length=1)
    source: str = Field(min_length=1)
    code: str = Field(min_length=1)
    status: CheckStatus
    severity: Severity
    summary_fa: str
    raw_metrics: dict[str, Any] = Field(default_factory=dict)
    bbox: tuple[int, int, int, int] | None = None
    image_artifact_path: str | None = None
    applicable: bool = True
    applicability_reason_fa: str | None = None
    limitations_fa: str | None = None
    evidence_kind: EvidenceKind
    lineage_id: str = Field(min_length=1)
    independence_group: str = Field(min_length=1)
    derived_from: list[str] = Field(default_factory=list)
    verification_status: VerificationStatus

    @field_validator(
        "evidence_id", "source", "code", "lineage_id", "independence_group"
    )
    @classmethod
    def _non_blank_identifier(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("identifier fields must not be blank")
        return value

    @field_validator("derived_from")
    @classmethod
    def _non_blank_derived_from(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("derived_from entries must not be blank")
        return value

    @field_validator("bbox")
    @classmethod
    def _valid_bbox(
        cls, value: tuple[int, int, int, int] | None
    ) -> tuple[int, int, int, int] | None:
        if value is None:
            return None
        x, y, w, h = value
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            raise ValueError("bbox must be (x, y, w, h) with x,y >= 0 and w,h > 0")
        return value

    @model_validator(mode="after")
    def _applicability_consistent(self) -> Self:
        if not self.applicable and not (self.applicability_reason_fa or "").strip():
            raise ValueError(
                "applicability_reason_fa is required when applicable is False"
            )
        if self.status is CheckStatus.NOT_APPLICABLE:
            if self.applicable:
                raise ValueError("NOT_APPLICABLE evidence must set applicable=False")
            if not (self.applicability_reason_fa or "").strip():
                raise ValueError(
                    "NOT_APPLICABLE evidence requires applicability_reason_fa"
                )
        return self


class AuditCheck(StrictModel):
    """One deterministic layer-4 audit check (zero-training plan §5.4).

    ``actual_value`` is the value being audited, ``expected_value`` the
    reference/formula value, ``difference = actual_value - expected_value`` and
    ``tolerance`` the allowed absolute deviation. ``status`` is ``passed`` when
    within tolerance and ``found`` on a mismatch; ``formula`` optionally records
    the rule that was checked.
    """

    check_name: str = Field(min_length=1)
    actual_value: Decimal | None = None
    expected_value: Decimal | None = None
    difference: Decimal | None = None
    tolerance: Decimal | None = Field(default=None, ge=0)
    source_fields: list[str] = Field(default_factory=list)
    status: CheckStatus
    formula: str | None = None

    @field_validator("check_name")
    @classmethod
    def _non_blank_check_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("check_name must not be blank")
        return value

    @model_validator(mode="after")
    def _difference_matches_values(self) -> Self:
        if (
            self.actual_value is not None
            and self.expected_value is not None
            and self.difference is not None
            and self.difference != self.actual_value - self.expected_value
        ):
            raise ValueError("difference must equal actual_value - expected_value")
        return self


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
    claim_id: str | None = None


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
    xmp_history: list[dict[str, str]] = Field(default_factory=list)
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
    applicable: bool = True
    applicability_reason_fa: str | None = None
    limitations_fa: str | None = None
    raw_metrics: dict[str, Any] = Field(default_factory=dict)

    @field_validator("raw_metrics")
    @classmethod
    def _valid_raw_metrics(cls, value: dict[str, Any]) -> dict[str, Any]:
        for key in value:
            if not isinstance(key, str) or not key.strip():
                raise ValueError("raw_metrics keys must be non-empty strings")
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("raw_metrics must contain finite JSON-serializable values") from exc
        return value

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

    @model_validator(mode="after")
    def _applicability_reason_required(self) -> Self:
        if not self.applicable and not (self.applicability_reason_fa or "").strip():
            raise ValueError(
                "applicability_reason_fa is required when applicable is False"
            )
        return self


class Layer2Report(StrictModel):
    """Layer-2 pixel result including each detector's raw score and evidence."""

    status: LayerStatus = LayerStatus.OK
    image_format: str | None = None
    heatmap_path: str | None = None
    overlay_path: str | None = None
    hotspots: list[Hotspot] = Field(default_factory=list)
    pixel_risk: float = Field(default=0.0, ge=0, le=100)
    detector_scores: dict[str, float] = Field(default_factory=dict)
    detector_evidence: list[EvidenceItem] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)

    @field_validator("image_format")
    @classmethod
    def _normalize_image_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("image_format must not be blank")
        return normalized

    @field_validator("detector_scores")
    @classmethod
    def _valid_detector_scores(cls, value: dict[str, float]) -> dict[str, float]:
        for name, score in value.items():
            if not name.strip():
                raise ValueError("detector score names must not be blank")
            if not np.isfinite(score) or score < 0 or score > 100:
                raise ValueError("detector scores must be finite within [0, 100]")
        return value


class InvoiceItem(StrictModel):
    """One line item as claimed by the VLM; zero/negative values are audited in layer 4."""

    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None
    insurance_share: Decimal | None = None
    patient_share: Decimal | None = None


class ExtractedField(StrictModel):
    """Location/read metadata for one important field read by VLM-A (plan §6.3)."""

    value_raw: str | None = None
    value_normalized: str | None = None
    bbox_normalized: tuple[float, float, float, float] | None = None
    read_status: ReadStatus
    lineage_id: str = Field(min_length=1)

    @field_validator("lineage_id")
    @classmethod
    def _non_blank_lineage(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("lineage_id must not be blank")
        return value

    @field_validator("bbox_normalized")
    @classmethod
    def _valid_bbox_normalized(
        cls, value: tuple[float, float, float, float] | None
    ) -> tuple[float, float, float, float] | None:
        if value is None:
            return None
        x, y, w, h = value
        if not all(math.isfinite(number) for number in value):
            raise ValueError("bbox_normalized must contain finite numbers")
        if x < 0 or y < 0 or w <= 0 or h <= 0:
            raise ValueError(
                "bbox_normalized must be (x, y, w, h) with x,y >= 0 and w,h > 0"
            )
        if x + w > 1.0 or y + h > 1.0:
            raise ValueError("bbox_normalized must stay within [0, 1]")
        return value

    def clamp_bbox_pixels(
        self, width: int, height: int
    ) -> tuple[int, int, int, int] | None:
        """Convert the normalized field box to a clamped pixel crop box."""
        if width <= 0 or height <= 0:
            raise ValueError("width and height must be positive")
        if self.bbox_normalized is None:
            return None
        x, y, w, h = self.bbox_normalized
        left = max(0, min(width, math.floor(round(x * width, 9))))
        top = max(0, min(height, math.floor(round(y * height, 9))))
        right = max(0, min(width, math.ceil(round((x + w) * width, 9))))
        bottom = max(0, min(height, math.ceil(round((y + h) * height, 9))))
        if right <= left or bottom <= top:
            return None
        return (left, top, right - left, bottom - top)

    def padded_bbox_pixels(
        self,
        width: int,
        height: int,
        *,
        padding_ratio: float = 0.3,
        min_padding: int = 16,
    ) -> tuple[int, int, int, int] | None:
        """Convert the normalized field box to a padded, clamped pixel crop."""
        if width <= 0 or height <= 0:
            raise ValueError("width and height must be positive")
        if not math.isfinite(padding_ratio) or padding_ratio < 0:
            raise ValueError("padding_ratio must be finite and >= 0")
        if min_padding < 0:
            raise ValueError("min_padding must be >= 0")
        bbox = self.clamp_bbox_pixels(width, height)
        if bbox is None:
            return None
        x, y, w, h = bbox
        pad_x = max(int(min_padding), int(round(w * padding_ratio)))
        pad_y = max(int(min_padding), int(round(h * padding_ratio)))
        left = max(0, x - pad_x)
        top = max(0, y - pad_y)
        right = min(width, x + w + pad_x)
        bottom = min(height, y + h + pad_y)
        if right <= left or bottom <= top:
            return None
        return (left, top, right - left, bottom - top)


class InvoiceExtraction(StrictModel):
    """Structured claim extracted by the VLM, not ground truth; layer 4 audits it.

    ``holder_name`` and ``national_id_raw`` preserve identity text as printed on
    the document (including the original Persian/Arabic/Latin digit script) for
    deterministic layer-4 consistency and checksum audits (ADR-035).

    Payment components are generic roles for any document type (ADR-039/040):
    ``subtotal`` (items total before adjustments), ``discount``,
    ``tax_and_fees`` (tax/service fee/tariff), ``insurance_share`` (insurer
    share), ``patient_copay`` (insured/patient copay), ``non_covered_total``
    (uninsured/out-of-pocket total), ``payable_total`` (final payable) and
    ``declared_total`` (fallback printed total).
    """

    document_type: DocumentType = DocumentType.GENERAL_INVOICE
    vendor_name: str | None = None
    holder_name: str | None = None
    national_id_raw: str | None = None
    invoice_number: str | None = None
    issue_date_raw: str | None = None
    items: list[InvoiceItem] = Field(default_factory=list)
    subtotal: Decimal | None = None
    discount: Decimal | None = None
    tax_and_fees: Decimal | None = None
    insurance_share: Decimal | None = None
    patient_copay: Decimal | None = None
    non_covered_total: Decimal | None = None
    payable_total: Decimal | None = None
    declared_total: Decimal | None = None
    stamps: list[str] = Field(default_factory=list)
    handwritten: bool = False
    field_metadata: dict[str, ExtractedField] = Field(default_factory=dict)

    @field_validator("field_metadata")
    @classmethod
    def _valid_field_metadata_keys(
        cls, value: dict[str, ExtractedField]
    ) -> dict[str, ExtractedField]:
        if any(not key.strip() for key in value):
            raise ValueError("field_metadata keys must not be blank")
        return value


class VisualAnomaly(StrictModel):
    """One structured visual-forensics observation claimed by the VLM (layer 3)."""

    code: Literal[
        "DIGIT_TAMPERING",
        "WHITE_OUT_ERASE",
        "FONT_MISMATCH",
        "NAME_FONT_MISMATCH",
        "NUMERAL_SCRIPT_INCONSISTENCY",
        "ALIGNMENT_ANOMALY",
        "HANDWRITTEN_ALTERATION",
        "STAMP_SIGNATURE_SUSPICIOUS",
        "PRICE_UNREALISTIC",
    ]
    severity: Literal["low", "medium", "high"]
    title_fa: str
    detail_fa: str
    location_hint: str | None = None


class Layer3Report(StrictModel):
    """Layer-3 VLM-A extraction-only result (updated plan §6.2/§6.4).

    VLM-A no longer returns visual anomalies or analytical narrative; visual
    assessment belongs to VLM-B. ``findings`` may still carry deterministic
    extraction-quality warnings produced in Python (not visual forgery claims).
    ``subcheck_status`` is kept for schema compatibility with older reports and
    future extraction checks; it is empty for the extraction-only flow.
    ``field_rereads`` holds conditional crop re-reads with an explicit server-
    assigned lineage; they never replace the original extraction and never
    count as independent evidence.
    """

    status: LayerStatus = LayerStatus.OK
    extraction: InvoiceExtraction | None = None
    model: str
    mock: bool
    latency_ms: int = Field(default=0, ge=0)
    findings: list[Finding] = Field(default_factory=list)
    subcheck_status: dict[str, CheckStatus] = Field(default_factory=dict)
    field_rereads: dict[str, ExtractedField] = Field(default_factory=dict)

    @field_validator("field_rereads")
    @classmethod
    def _valid_field_reread_keys(
        cls, value: dict[str, ExtractedField]
    ) -> dict[str, ExtractedField]:
        if any(not key.strip() for key in value):
            raise ValueError("field_rereads keys must not be blank")
        return value


class Layer4Report(StrictModel):
    """Layer-4 audit/scoring result with one difference field per money check.

    Only checks that exceed tolerance populate a difference (otherwise ``None``),
    so a zero field never masks or accompanies a real mismatch:
    ``items_subtotal_diff`` = sum(items) vs subtotal/document reference total,
    ``subtotal_payable_diff`` = payable_total vs expected from subtotal/components,
    ``claim_document_diff`` = document total vs claimed total.
    """

    status: LayerStatus = LayerStatus.OK
    math_ok: bool | None = None
    items_subtotal_diff: Decimal | None = None
    subtotal_payable_diff: Decimal | None = None
    claim_document_diff: Decimal | None = None
    date_valid: bool | None = None
    findings: list[Finding] = Field(default_factory=list)
    audit_checks: list[AuditCheck] = Field(default_factory=list)


class EvidencePackage(StrictModel):
    """Standard package of classical evidence, extraction and audit results (plan §5.5).

    Consumed by VLM-B and the policy engine; ``missing_checks`` lists core or
    attempted sub-checks that failed/never completed and ``analysis_coverage``
    is the completed/attempted checks ratio in ``[0, 1]``.
    """

    analysis_id: str = Field(min_length=1)
    image_quality: dict[str, Any] = Field(default_factory=dict)
    classical_evidence: list[EvidenceItem] = Field(default_factory=list)
    extraction: InvoiceExtraction | None = None
    audit_checks: list[AuditCheck] = Field(default_factory=list)
    missing_checks: list[str] = Field(default_factory=list)
    analysis_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    archive_matches: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("analysis_id")
    @classmethod
    def _non_blank_analysis_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("analysis_id must not be blank")
        return value


class VLMReviewResult(StrictModel):
    """Structured VLM-B review output (zero-training plan §5.6)."""

    assessment: ReviewAssessment
    summary_fa: str
    key_evidence_ids: list[str] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_public_action: PublicStatus
    recommended_internal_priority: InternalPriority


class PublicResult(StrictModel):
    """User-facing result; must never expose raw internals or thresholds (plan §5.7)."""

    status: PublicStatus
    message_fa: str = Field(min_length=1)
    analysis_id: str = Field(min_length=1)

    @field_validator("message_fa", "analysis_id")
    @classmethod
    def _non_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class InternalResult(StrictModel):
    """Internal team result; verdict/priority are independent from PublicResult (§5.7)."""

    verdict: InternalVerdict
    priority: InternalPriority
    review_required: bool
    analysis_status: AnalysisStatus
    evidence_coverage: float = Field(ge=0.0, le=1.0)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    vlm_review: VLMReviewResult | None = None


class AnalysisReport(StrictModel):
    run_id: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    claim_id: str | None = None
    layer0: Layer0Report
    layer1: Layer1Report
    layer2: Layer2Report
    layer3: Layer3Report
    layer4: Layer4Report
    findings: list[Finding] = Field(default_factory=list)
    plain_report_fa: str
    durations_ms: dict[str, int] = Field(default_factory=dict)
    evidence_package: EvidencePackage | None = None
    vlm_review: VLMReviewResult | None = None
    public_result: PublicResult
    internal_result: InternalResult
    source_document_id: str | None = None
    vlm_review_model: str | None = None
    vlm_review_mock: bool | None = None
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    policy_version: str | None = None

    @field_validator("durations_ms")
    @classmethod
    def _non_negative_durations(cls, value: dict[str, int]) -> dict[str, int]:
        if any(duration < 0 for duration in value.values()):
            raise ValueError("durations_ms values must be non-negative")
        return value
