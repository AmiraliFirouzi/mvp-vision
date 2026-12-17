"""Layer 2 pixel forensics: document erasure/patch detector (no training, ADR-032).

On a real camera photo of paper, the sheet shows smooth illumination gradients
plus natural sensor noise. Painting over a digit with a flat white/gray brush
leaves a small patch with almost zero local variance that differs in colour
from the paper estimated around it. Purely digital documents (flat background
everywhere) are ignored so clean PDF/print invoices never trigger this signal.
"""

from __future__ import annotations

import cv2
import numpy as np

from fraudguard.pixel.base import (
    BLOCK_SIZE,
    BasePixelForensicsDetector,
    block_mean,
    tail_score,
    validate_rgb,
)
from fraudguard.schemas import PixelForensicsResult

_VARIANCE_WINDOW = 7
_BACKGROUND_KERNEL = 51
_FLAT_VARIANCE_EPS = 0.05
_MIN_BACKGROUND_MEDIAN_VARIANCE = 0.15
_COLOR_DIFF_SCALE = 24.0
LIMITATIONS_FA = (
    "این روش فقط وصله‌های تخت دیجیتال روی کاغذ نویزدار (مثل Paint یا لاک‌غلط‌گیر) را "
    "می‌بیند؛ روی اسناد تمام‌دیجیتال، اسکن تخت یا دست‌کاری‌های غیرتخت کاربردی ندارد."
)
DIGITAL_FLAT_REASON_FA = (
    "پس‌زمینه تصویر تخت و دیجیتال است (واریانس محلی نزدیک صفر)؛ آشکارساز وصله/پاک‌کن "
    "روی کاغذ عکس‌دار کاربرد دارد و برای این تصویر قابل اجرا نیست."
)
TOO_SMALL_REASON_FA = "ابعاد تصویر برای برآورد پس‌زمینه محلی کافی نیست."


class DocumentErasureDetector(BasePixelForensicsDetector):
    """Find small, noise-free (digitally flat) patches inside noisy paper photos.

    Steps:
    1. Local variance in 7x7 windows; if the whole image's median variance is
       near zero (a pure digital document), return a zero map.
    2. ``flat_mask = variance < eps`` selects overly smooth/digital pixels.
    3. Estimate local paper colour with a large median blur (51x51, capped to
       the image size) and combine the flat pixels' colour difference from that
       background into a [0, 1] map. ``score`` comes from ``tail_score`` on the
       16x16 block mean.
    """

    name = "erasure"

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        height, width = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float64)
        window = _VARIANCE_WINDOW
        local_mean = cv2.boxFilter(
            gray, -1, (window, window), borderType=cv2.BORDER_REFLECT
        )
        local_mean_sq = cv2.boxFilter(
            gray * gray, -1, (window, window), borderType=cv2.BORDER_REFLECT
        )
        variance = np.maximum(local_mean_sq - local_mean * local_mean, 0.0)
        if float(np.median(variance)) < _MIN_BACKGROUND_MEDIAN_VARIANCE:
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=np.zeros((height, width), dtype=np.float32),
                applicable=False,
                applicability_reason_fa=DIGITAL_FLAT_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
            )

        ksize = min(_BACKGROUND_KERNEL, min(height, width))
        if ksize % 2 == 0:
            ksize -= 1
        if ksize < 3:
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=np.zeros((height, width), dtype=np.float32),
                applicable=False,
                applicability_reason_fa=TOO_SMALL_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
            )

        flat_mask = variance < _FLAT_VARIANCE_EPS
        rgb_float = rgb.astype(np.float32)
        background = np.empty_like(rgb_float)
        for channel in range(3):
            background[:, :, channel] = cv2.medianBlur(
                rgb[:, :, channel], ksize
            ).astype(np.float32)
        diff = np.linalg.norm(rgb_float - background, axis=2)
        normalized = np.clip(diff / _COLOR_DIFF_SCALE, 0.0, 1.0).astype(np.float32)
        heatmap = np.where(flat_mask, normalized, 0.0).astype(np.float32)
        coarse = block_mean(heatmap, BLOCK_SIZE)
        return PixelForensicsResult(
            method=self.name,
            score=tail_score(coarse),
            heatmap=heatmap,
            limitations_fa=LIMITATIONS_FA,
        )
