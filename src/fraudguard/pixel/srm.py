"""Layer 2 pixel forensics: high-pass residual (SRM-style) detector."""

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

_KERNELS: tuple[np.ndarray, ...] = (
    np.array([[0, 1, 0], [1, -4, 1], [0, 1, 0]], dtype=np.float32),
    np.array([[-1, 2, -1], [-2, 4, -2], [-1, 2, -1]], dtype=np.float32),
    np.array([[1, 0, -1], [2, 0, -2], [1, 0, -1]], dtype=np.float32),
    np.array([[1, 2, 1], [0, 0, 0], [-1, -2, -1]], dtype=np.float32),
    np.array(
        [
            [-1, 2, -2, 2, -1],
            [2, -6, 8, -6, 2],
            [-2, 8, -12, 8, -2],
            [2, -6, 8, -6, 2],
            [-1, 2, -2, 2, -1],
        ],
        dtype=np.float32,
    ),
)
_NORM_PERCENTILE = 99.0
LIMITATIONS_FA = (
    "SRM پاسخ فرکانس‌بالای نویز و لبه‌ها را می‌سنجد و به لبه‌های متن و جدول‌های چاپی "
    "حساس است؛ ناهنجاری آن به‌تنهایی نشانه دست‌کاری نیست."
)
FLAT_IMAGE_REASON_FA = (
    "پاسخ فیلترهای SRM روی تصویر تخت/بدون بافت صفر شد؛ تصویر برای تحلیل نویز SRM "
    "اطلاعات کافی ندارد."
)


class SRMDetector(BasePixelForensicsDetector):
    """Residual-map detector using 3x3 and 5x5 first-order high-pass kernels.

    Grayscale -> mean absolute response over the kernels is normalized by its
    p99 into [0, 1] (a p99 of zero yields a zero map). ``score`` comes from
    ``tail_score`` on the 16x16 block mean of the heatmap.
    """

    name = "srm"

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        responses = [np.abs(cv2.filter2D(gray, cv2.CV_32F, kernel)) for kernel in _KERNELS]
        residual = np.mean(responses, axis=0).astype(np.float32)
        p99 = float(np.percentile(residual, _NORM_PERCENTILE))
        if p99 <= 1e-6:
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=np.zeros(gray.shape, dtype=np.float32),
                applicable=False,
                applicability_reason_fa=FLAT_IMAGE_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
            )
        heatmap = np.clip(residual / p99, 0.0, 1.0).astype(np.float32)
        coarse = block_mean(heatmap, BLOCK_SIZE)
        return PixelForensicsResult(
            method=self.name,
            score=tail_score(coarse),
            heatmap=heatmap,
            limitations_fa=LIMITATIONS_FA,
        )
