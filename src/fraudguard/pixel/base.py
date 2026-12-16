"""Detector contract for layer 2 pixel forensics.

A CNN-backed detector can replace ELA/SRM later by implementing the same
``analyze`` method and returning the same ``PixelForensicsResult`` (ADR-002).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np

from fraudguard.schemas import PixelForensicsResult

BLOCK_SIZE = 16
TAIL_SATURATION = 0.5


class BasePixelForensicsDetector(ABC):
    """Base class for pixel-level tampering detectors."""

    name: str

    @abstractmethod
    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        """Return a normalized heatmap (float32, HxW, values in [0, 1]) and a score."""


def validate_rgb(rgb: np.ndarray) -> None:
    """Reject anything other than a non-empty uint8 RGB array of shape (H, W, 3)."""
    if (
        not isinstance(rgb, np.ndarray)
        or rgb.ndim != 3
        or rgb.shape[2] != 3
        or rgb.dtype != np.uint8
    ):
        raise ValueError("expected uint8 RGB array with shape (H, W, 3)")
    if rgb.shape[0] == 0 or rgb.shape[1] == 0:
        raise ValueError("rgb array must not be empty")


def block_mean(values: np.ndarray, block: int = BLOCK_SIZE) -> np.ndarray:
    """Average a 2D map over block x block cells, edge-padding to a multiple of block."""
    height, width = values.shape
    pad_h = (-height) % block
    pad_w = (-width) % block
    if pad_h or pad_w:
        values = np.pad(values, ((0, pad_h), (0, pad_w)), mode="edge")
    padded_h, padded_w = values.shape
    blocks = values.reshape(padded_h // block, block, padded_w // block, block)
    return blocks.mean(axis=(1, 3)).astype(np.float32)


def tail_score(coarse: np.ndarray) -> float:
    """Score a coarse block map by how far its p99.5 tail exceeds its median.

    ``100 * clip((p99.5 - p50) / TAIL_SATURATION, 0, 1)``: a uniform residual
    (even strong noise) keeps p99.5 close to p50 and scores low, while a
    localized region far above the median saturates the score.
    """
    p50 = float(np.percentile(coarse, 50))
    p995 = float(np.percentile(coarse, 99.5))
    return 100.0 * float(np.clip((p995 - p50) / TAIL_SATURATION, 0.0, 1.0))
