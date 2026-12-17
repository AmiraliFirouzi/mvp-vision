"""Deterministic offline VLM client for tests and mock mode."""

from __future__ import annotations

import hashlib
import json
import random
from decimal import Decimal
from pathlib import Path

from fraudguard.vlm.base import VLMClient, VLMError

_VENDORS = (
    ("داروخانه نمونه", "medical_prescription"),
    ("بیمارستان مهر", "hospital_bill"),
    ("آزمایشگاه پویا", "medical_prescription"),
    ("تعمیرگاه امید", "auto_repair"),
)
_ITEMS = (
    ("قرص استامینوفن", Decimal("125000.00")),
    ("شربت سرماخوردگی", Decimal("98000.50")),
    ("آزمایش خون", Decimal("450000.00")),
    ("ویزیت پزشک", Decimal("600000.00")),
    ("تعویض روغن", Decimal("850000.00")),
)
_STAMPS = ("مهر داروخانه", "مهر پزشک", "مهر فروشنده")
_NARRATIVES = (
    "سند یک فاکتور با اقلام چاپی و مهر فروشنده است و تاریخ درج‌شده خوانا به نظر می‌رسد.",
    "مهر فروشنده در پایین سند دیده می‌شود و اقلام به‌صورت چاپی درج شده‌اند.",
    "فاکتور بدون دست‌نویس بودن و با مهر مشخص در قسمت پایانی دیده می‌شود.",
)


class MockVLMClient(VLMClient):
    """Deterministic offline client: sidecar JSON when present, otherwise seeded output."""

    is_mock = True

    def __init__(self, model: str = "mock-vlm", sidecar_dir: Path | None = None) -> None:
        self.model = model
        self.sidecar_dir = Path(sidecar_dir) if sidecar_dir is not None else None

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        digest = hashlib.sha256(image_bytes).hexdigest()
        if self.sidecar_dir is not None:
            sidecar = self.sidecar_dir / f"{digest}.mock.json"
            if sidecar.exists():
                try:
                    return sidecar.read_text(encoding="utf-8")
                except OSError as exc:
                    raise VLMError(f"cannot read mock sidecar: {sidecar}") from exc
        return json.dumps(self._build_payload(digest), ensure_ascii=False)

    def _build_payload(self, digest: str) -> dict[str, object]:
        rng = random.Random(int(digest[:16], 16))
        items: list[dict[str, str]] = []
        total = Decimal("0.00")
        for _ in range(rng.randint(1, 4)):
            description, unit_price = rng.choice(_ITEMS)
            quantity = Decimal(rng.randint(1, 5))
            line_total = quantity * unit_price
            total += line_total
            items.append(
                {
                    "description": description,
                    "quantity": str(quantity),
                    "unit_price": f"{unit_price:.2f}",
                    "line_total": f"{line_total:.2f}",
                    "insurance_share": None,
                    "patient_share": None,
                }
            )
        year = rng.randint(1403, 1405)
        month = rng.randint(1, 12)
        day = rng.randint(1, 28)
        vendor_name, document_type = rng.choice(_VENDORS)
        total_text = f"{total:.2f}"
        return {
            "extraction": {
                "document_type": document_type,
                "vendor_name": vendor_name,
                "holder_name": None,
                "national_id_raw": None,
                "invoice_number": f"INV-{rng.randint(1000, 9999)}",
                "issue_date_raw": f"{year:04d}/{month:02d}/{day:02d}",
                "items": items,
                "subtotal": total_text,
                "discount": None,
                "tax_and_fees": None,
                "insurance_share": None,
                "patient_copay": None,
                "non_covered_total": None,
                "payable_total": total_text,
                "declared_total": total_text,
                "stamps": [rng.choice(_STAMPS)] if rng.random() < 0.7 else [],
                "handwritten": rng.random() < 0.25,
            },
            "visual_anomalies": [],
            "narrative_fa": rng.choice(_NARRATIVES),
        }
