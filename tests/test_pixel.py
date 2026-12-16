"""Tests for the pixel forensics detector contract and (later) ELA/SRM/fusion."""

import numpy as np
import pytest

from fraudguard.pixel.base import BasePixelForensicsDetector
from fraudguard.schemas import PixelForensicsResult


def test_base_detector_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        BasePixelForensicsDetector()


def test_subclass_without_analyze_stays_abstract() -> None:
    class IncompleteDetector(BasePixelForensicsDetector):
        name = "incomplete"

    with pytest.raises(TypeError):
        IncompleteDetector()


def test_concrete_detector_returns_pixel_result() -> None:
    class DummyDetector(BasePixelForensicsDetector):
        name = "dummy"

        def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
            height, width = rgb.shape[:2]
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=np.zeros((height, width), dtype=np.float32),
            )

    rgb = np.zeros((24, 32, 3), dtype=np.uint8)
    detector = DummyDetector()

    result = detector.analyze(rgb)

    assert isinstance(detector, BasePixelForensicsDetector)
    assert isinstance(result, PixelForensicsResult)
    assert result.method == "dummy"
    assert result.score == 0.0
    assert result.heatmap.shape == (24, 32)
    assert result.heatmap.dtype == np.float32
