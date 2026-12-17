"""Layer 0: image quality (Laplacian blur) and duplicate detection via pHash.

Blur and duplicates are soft signals, never a hard stop (ADR-005).
"""

from __future__ import annotations

from datetime import UTC, datetime

import cv2
import numpy as np

from fraudguard.archive import PhashArchive
from fraudguard.config import Settings
from fraudguard.imaging import compute_phash
from fraudguard.schemas import ArchiveEntry, Finding, Layer0Report, LayerStatus, Severity


def analyze(
    rgb: np.ndarray,
    archive: PhashArchive,
    settings: Settings,
    *,
    doc_id: str,
    filename: str,
    source: str = "ui",
    claim_id: str | None = None,
    record: bool = True,
) -> Layer0Report:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    is_blurry = blur_score < settings.blur_threshold

    phash_hex = compute_phash(rgb)
    # Search before recording so the document never matches itself. Entries from
    # the same claim are treated as retries/re-analysis, not duplicate claims
    # (ADR-041). ``record=False`` lets the pipeline archive only after a
    # successful analysis.
    candidates = archive.find_similar(
        phash_hex,
        settings.phash_duplicate_distance,
        exclude_claim_id=claim_id,
    )

    findings: list[Finding] = []
    if is_blurry:
        findings.append(
            Finding(
                code="L0_BLURRY",
                severity=Severity.MEDIUM,
                title_fa="کیفیت تصویر پایین است",
                detail_fa=(
                    f"وضوح تصویر ({blur_score:.1f}) کمتر از آستانه "
                    f"({settings.blur_threshold:.1f}) است؛ نتیجه لایه‌های بعدی ممکن است "
                    "قابل اتکا نباشد."
                ),
                evidence={"blur_score": blur_score, "threshold": settings.blur_threshold},
                layer=0,
            )
        )
    for candidate in candidates:
        findings.append(
            Finding(
                code="L0_DUPLICATE_CANDIDATE",
                severity=Severity.HIGH,
                title_fa="فاکتور مشابه در آرشیو پیدا شد",
                detail_fa=(
                    f"این تصویر با سند «{candidate.filename}» (شناسه {candidate.doc_id}) "
                    f"فاصله همینگ {candidate.hamming_distance} دارد."
                ),
                evidence={
                    "doc_id": candidate.doc_id,
                    "filename": candidate.filename,
                    "hamming_distance": candidate.hamming_distance,
                },
                layer=0,
            )
        )

    if record:
        archive.append(
            ArchiveEntry(
                doc_id=doc_id,
                phash_hex=phash_hex,
                filename=filename,
                created_at=datetime.now(UTC),
                source=source,
                claim_id=claim_id,
            )
        )

    return Layer0Report(
        status=LayerStatus.WARNING if findings else LayerStatus.OK,
        blur_score=blur_score,
        is_blurry=is_blurry,
        phash_hex=phash_hex,
        duplicate_candidates=candidates,
        findings=findings,
    )
