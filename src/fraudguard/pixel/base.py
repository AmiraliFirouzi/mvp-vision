"""Detector contract for layer 2 pixel forensics.

A CNN-backed detector can replace ELA/SRM later by implementing the same
``analyze`` method and returning the same ``PixelForensicsResult`` (ADR-002).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np

from fraudguard.schemas import PixelForensicsResult


class BasePixelForensicsDetector(ABC):
    """Base class for pixel-level tampering detectors."""

    name: str

    @abstractmethod
    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        """Return a normalized heatmap (float32, HxW, values in [0, 1]) and a score."""
