"""Layer 2 auxiliary resampling detection with alternating neighbors and EM (ADR-075).

The detector estimates, for several neighbor directions and scales, how likely
each pixel's value is linearly predicted by its two opposite neighbors (an EM
two-component Gaussian mixture on residual magnitude), builds a probability
map, and searches 32x32 blocks for a dominant periodic spectral peak. Blocks
with high probability and clear periodicity are grouped into 8-connected
regions with a quality label. It is an auxiliary diagnostic for VLM-B, not a
tampering threshold: ``score=0.0`` and a zero heatmap keep fusion/scoring
unchanged.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from fraudguard.pixel.base import BasePixelForensicsDetector, validate_rgb
from fraudguard.schemas import PixelForensicsResult

DEFAULT_BLOCK_SIZE = 32
DEFAULT_SCALES = (1, 2)
_MIN_IMAGE_SIDE = 64
_MIN_GRAY_STD = 2.0
_MIN_BLOCK_STD = 4.0
_MIN_MEDIAN_BLOCK_STD = 1.5
_MIN_BLOCK_PROB = 0.6
_MIN_PEAK_RATIO = 11.0
_MIN_PEAK_ENERGY = 0.042
_MIN_PERIODIC_FREQUENCY = 1.0 / 4.5
_MAX_EM_SAMPLES = 60_000
_MAX_PERIODIC_BLOCKS_RECORDED = 24
_MAX_REGIONS_RECORDED = 8
_EM_EPS = 1e-12
_VARIANCE_FLOOR = 0.01
_DIRECTIONS: tuple[tuple[str, int, int], ...] = (
    ("horizontal", 0, 1),
    ("vertical", 1, 0),
    ("diagonal", 1, 1),
    ("anti_diagonal", 1, -1),
)
LIMITATIONS_FA = (
    "تشخیص Resampling با همسایه‌های متناوب و EM یک ویژگی کمکی است، نه آستانهٔ قطعی جعل؛ "
    "برای اسناد کاملاً دیجیتال، چاپ و اسکن مجدد، فشرده‌سازی شدید و نواحی بسیار کوچک ضعیف "
    "است و الگوهای تناوبی طبیعی (مثل بافت‌های تکرارشونده) می‌توانند مثبت کاذب بسازند."
)
NOT_APPLICABLE_SMALL_REASON_FA = (
    "ابعاد تصویر برای تحلیل Resampling محلی کافی نیست (حداقل بعد ۶۴ پیکسل لازم است)."
)
NOT_APPLICABLE_FLAT_REASON_FA = (
    "تصویر تخت/کم‌جزئیات است و اطلاعات بافتی کافی برای تحلیل Resampling ندارد."
)
DIGITAL_FLAT_REASON_FA = (
    "تصویر عمدتاً تخت/دیجیتال است (میانهٔ انحراف معیار بلوک‌ها کمتر از حد لازم)؛ "
    "تحلیل Resampling روی اسناد کاملاً دیجیتال یا چاپی ضعیف است و برای این تصویر "
    "قابل اجرا در نظر گرفته نشد."
)


def _gaussian_pdf(values: np.ndarray, mean: float, sigma: float) -> np.ndarray:
    sigma = max(float(sigma), np.sqrt(_VARIANCE_FLOOR))
    z = (values - mean) / sigma
    return np.exp(-0.5 * z * z) / sigma


def _fit_em(values: np.ndarray, *, iterations: int) -> dict[str, Any]:
    """Fit a two-component Gaussian mixture on residual magnitudes via EM.

    Component 0 is constrained (after fitting) to be the lower-mean component,
    representing pixels linearly correlated with their neighbors.
    """
    flat = values.astype(np.float64).ravel()
    if flat.size == 0:
        return {
            "pi": 0.5,
            "mu": [0.0, 1.0],
            "sigma": [1.0, 1.0],
            "iterations": 0,
            "converged": True,
        }
    q25, q50, q75 = np.percentile(flat, [25.0, 50.0, 75.0])
    mu = [float(min(q25, q50)), float(max(q75, q50 + 1.0))]
    sigma = [max(float(flat.std()) * 0.5, 1.0), max(float(flat.std()), 1.0)]
    pi = 0.5
    converged = False
    used_iterations = 0
    for iteration in range(iterations):
        used_iterations = iteration + 1
        p0 = pi * _gaussian_pdf(flat, mu[0], sigma[0])
        p1 = (1.0 - pi) * _gaussian_pdf(flat, mu[1], sigma[1])
        total = p0 + p1 + _EM_EPS
        resp0 = p0 / total
        n0 = float(resp0.sum())
        n1 = float(len(flat) - n0)
        if n0 <= _EM_EPS or n1 <= _EM_EPS:
            pi = 0.5
            break
        new_pi = float(np.clip(n0 / len(flat), 0.02, 0.98))
        new_mu0 = float((resp0 * flat).sum() / n0)
        new_mu1 = float(((1.0 - resp0) * flat).sum() / n1)
        new_var0 = float((resp0 * (flat - new_mu0) ** 2).sum() / n0)
        new_var1 = float(((1.0 - resp0) * (flat - new_mu1) ** 2).sum() / n1)
        new_sigma0 = float(np.sqrt(max(new_var0, _VARIANCE_FLOOR)))
        new_sigma1 = float(np.sqrt(max(new_var1, _VARIANCE_FLOOR)))
        change = (
            abs(new_pi - pi)
            + abs(new_mu0 - mu[0])
            + abs(new_mu1 - mu[1])
            + abs(new_sigma0 - sigma[0])
            + abs(new_sigma1 - sigma[1])
        )
        mu = [new_mu0, new_mu1]
        sigma = [new_sigma0, new_sigma1]
        pi = new_pi
        if change < 1e-4:
            converged = True
            break
    if mu[0] > mu[1]:
        mu = [mu[1], mu[0]]
        sigma = [sigma[1], sigma[0]]
        pi = 1.0 - pi
    return {
        "pi": round(float(pi), 6),
        "mu": [round(float(mu[0]), 4), round(float(mu[1]), 4)],
        "sigma": [round(float(sigma[0]), 4), round(float(sigma[1]), 4)],
        "iterations": used_iterations,
        "converged": bool(converged),
    }


def _residual_map(
    gray: np.ndarray, *, dy: int, dx: int, scale: int
) -> tuple[np.ndarray, tuple[slice, slice]] | None:
    height, width = gray.shape
    step = scale
    if dy == 0:
        if width <= 2 * step:
            return None
        center = gray[:, step : width - step]
        minus = gray[:, : width - 2 * step]
        plus = gray[:, 2 * step :]
        region = (slice(None), slice(step, width - step))
    elif dx == 0:
        if height <= 2 * step:
            return None
        center = gray[step : height - step, :]
        minus = gray[: height - 2 * step, :]
        plus = gray[2 * step :, :]
        region = (slice(step, height - step), slice(None))
    elif dx == 1:
        if height <= 2 * step or width <= 2 * step:
            return None
        center = gray[step : height - step, step : width - step]
        minus = gray[: height - 2 * step, : width - 2 * step]
        plus = gray[2 * step :, 2 * step :]
        region = (
            slice(step, height - step),
            slice(step, width - step),
        )
    else:
        if height <= 2 * step or width <= 2 * step:
            return None
        center = gray[step : height - step, step : width - step]
        minus = gray[: height - 2 * step, 2 * step :]
        plus = gray[2 * step :, : width - 2 * step]
        region = (
            slice(step, height - step),
            slice(step, width - step),
        )
    residual = np.abs(center - 0.5 * (minus + plus)).astype(np.float32)
    return residual, region


def _probability_field(
    residual: np.ndarray, parameters: dict[str, Any]
) -> np.ndarray:
    mu0, mu1 = parameters["mu"]
    sigma0, sigma1 = parameters["sigma"]
    pi = parameters["pi"]
    p0 = pi * _gaussian_pdf(residual, mu0, sigma0)
    p1 = (1.0 - pi) * _gaussian_pdf(residual, mu1, sigma1)
    return (p0 / (p0 + p1 + _EM_EPS)).astype(np.float32)


def _block_periodicity(p_block: np.ndarray) -> dict[str, float]:
    values = p_block.astype(np.float64)
    centered = values - float(values.mean())
    if float(centered.std()) <= 1e-6:
        return {
            "peak_ratio": 0.0,
            "peak_energy_ratio": 0.0,
            "dominant_period_px": 0.0,
        }
    height, width = centered.shape
    window = np.outer(np.hanning(height), np.hanning(width))
    spectrum = np.abs(np.fft.fft2(centered * window))
    freq_y = np.fft.fftfreq(height)[:, None]
    freq_x = np.fft.fftfreq(width)[None, :]
    radial = np.maximum(np.abs(freq_x), np.abs(freq_y))
    high_pass_mask = radial >= _MIN_PERIODIC_FREQUENCY
    spectral_values = spectrum[high_pass_mask]
    if spectral_values.size == 0:
        return {
            "peak_ratio": 0.0,
            "peak_energy_ratio": 0.0,
            "dominant_period_px": 0.0,
        }
    total_energy = float((spectral_values * spectral_values).sum())
    peak_offset = int(np.argmax(spectral_values))
    peak_magnitude = float(spectral_values[peak_offset])
    mean_magnitude = float(spectral_values.mean()) if spectral_values.size else 0.0
    peak_ratio = peak_magnitude / mean_magnitude if mean_magnitude > 0 else 0.0
    peak_energy_ratio = (
        peak_magnitude * peak_magnitude / total_energy if total_energy > 0 else 0.0
    )
    masked_indices = np.flatnonzero(high_pass_mask.ravel())
    peak_index = int(masked_indices[peak_offset])
    peak_y, peak_x = np.unravel_index(peak_index, spectrum.shape)
    abs_freq_x = abs(float(np.fft.fftfreq(width)[peak_x]))
    abs_freq_y = abs(float(np.fft.fftfreq(height)[peak_y]))
    dominant_frequency = max(abs_freq_x, abs_freq_y)
    dominant_period = 1.0 / dominant_frequency if dominant_frequency > 0 else 0.0
    return {
        "peak_ratio": round(peak_ratio, 4),
        "peak_energy_ratio": round(peak_energy_ratio, 4),
        "dominant_period_px": round(float(dominant_period), 2),
    }


def _quality_label(score: float) -> str:
    if score >= 0.66:
        return "high"
    if score >= 0.4:
        return "medium"
    return "low"


class ResamplingDetector(BasePixelForensicsDetector):
    """Auxiliary resampling-likelihood detector using alternating neighbors + EM."""

    name = "resampling"
    auxiliary = True

    def __init__(
        self,
        *,
        block_size: int = DEFAULT_BLOCK_SIZE,
        scales: tuple[int, ...] | list[int] = DEFAULT_SCALES,
        em_iterations: int = 12,
    ) -> None:
        if (
            isinstance(block_size, bool)
            or not isinstance(block_size, int)
            or block_size < 16
        ):
            raise ValueError("block_size must be an integer >= 16")
        if (
            isinstance(em_iterations, bool)
            or not isinstance(em_iterations, int)
            or em_iterations < 1
        ):
            raise ValueError("em_iterations must be an integer >= 1")
        if not isinstance(scales, (tuple, list)) or not scales:
            raise ValueError("scales must be a non-empty sequence of integers in 1..4")
        normalized_scales: list[int] = []
        for scale in scales:
            if isinstance(scale, bool) or not isinstance(scale, int) or not 1 <= scale <= 4:
                raise ValueError("scales must be a non-empty sequence of integers in 1..4")
            if scale not in normalized_scales:
                normalized_scales.append(scale)
        self.block_size = block_size
        self.scales = tuple(normalized_scales)
        self.em_iterations = em_iterations

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        height, width = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        zero_heatmap = np.zeros((height, width), dtype=np.float32)
        base_metrics: dict[str, Any] = {
            "method": "alternating_neighbors_em",
            "block_size": self.block_size,
            "scales": list(self.scales),
            "em_iterations": self.em_iterations,
            "directions": [name for name, _, _ in _DIRECTIONS],
        }
        if min(height, width) < _MIN_IMAGE_SIDE or float(gray.std()) < _MIN_GRAY_STD:
            reason = (
                NOT_APPLICABLE_SMALL_REASON_FA
                if min(height, width) < _MIN_IMAGE_SIDE
                else NOT_APPLICABLE_FLAT_REASON_FA
            )
            base_metrics.update(
                {
                    "applicable": False,
                    "applicability_reason_fa": reason,
                    "median_block_std": 0.0,
                    "probability_map_summary": {
                        "mean": 0.0,
                        "p50": 0.0,
                        "p95": 0.0,
                        "p99": 0.0,
                        "max": 0.0,
                    },
                    "configs": [],
                    "blocks_total": 0,
                    "blocks_analyzed": 0,
                    "blocks_low_detail": 0,
                    "periodic_blocks": [],
                    "regions": [],
                }
            )
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=zero_heatmap,
                applicable=False,
                applicability_reason_fa=reason,
                limitations_fa=LIMITATIONS_FA,
                raw_metrics=base_metrics,
            )

        block = self.block_size
        full_block_stds = [
            float(gray[top : top + block, left : left + block].std())
            for top in range(0, height - block + 1, block)
            for left in range(0, width - block + 1, block)
        ]
        median_block_std = (
            float(np.median(full_block_stds)) if full_block_stds else 0.0
        )
        base_metrics["median_block_std"] = round(median_block_std, 4)
        if median_block_std < _MIN_MEDIAN_BLOCK_STD:
            base_metrics.update(
                {
                    "applicable": False,
                    "applicability_reason_fa": DIGITAL_FLAT_REASON_FA,
                    "probability_map_summary": {
                        "mean": 0.0,
                        "p50": 0.0,
                        "p95": 0.0,
                        "p99": 0.0,
                        "max": 0.0,
                    },
                    "configs": [],
                    "blocks_total": 0,
                    "blocks_analyzed": 0,
                    "blocks_low_detail": 0,
                    "periodic_blocks": [],
                    "regions": [],
                }
            )
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=zero_heatmap,
                applicable=False,
                applicability_reason_fa=DIGITAL_FLAT_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
                raw_metrics=base_metrics,
            )

        prob_fields: dict[tuple[str, int], np.ndarray] = {}
        config_metrics: list[dict[str, Any]] = []
        for direction_name, dy, dx in _DIRECTIONS:
            for scale in self.scales:
                residual_info = _residual_map(gray, dy=dy, dx=dx, scale=scale)
                if residual_info is None:
                    continue
                residual, region = residual_info
                flat = residual.ravel()
                if flat.size > _MAX_EM_SAMPLES:
                    stride = max(1, int(np.ceil(flat.size / _MAX_EM_SAMPLES)))
                    sample = flat[::stride]
                else:
                    sample = flat
                parameters = _fit_em(sample, iterations=self.em_iterations)
                probabilities = _probability_field(residual, parameters)
                field = np.zeros((height, width), dtype=np.float32)
                field[region] = probabilities
                prob_fields[(direction_name, scale)] = field
                valid_prob = probabilities.ravel()
                config_metrics.append(
                    {
                        "direction": direction_name,
                        "scale": scale,
                        "em": parameters,
                        "probability_stats": {
                            "mean": round(float(valid_prob.mean()), 4),
                            "p50": round(float(np.percentile(valid_prob, 50.0)), 4),
                            "p95": round(float(np.percentile(valid_prob, 95.0)), 4),
                            "p99": round(float(np.percentile(valid_prob, 99.0)), 4),
                        },
                    }
                )

        if not prob_fields:
            base_metrics.update(
                {
                    "applicable": False,
                    "applicability_reason_fa": NOT_APPLICABLE_SMALL_REASON_FA,
                    "probability_map_summary": {
                        "mean": 0.0,
                        "p50": 0.0,
                        "p95": 0.0,
                        "p99": 0.0,
                        "max": 0.0,
                    },
                    "configs": config_metrics,
                    "blocks_total": 0,
                    "blocks_analyzed": 0,
                    "blocks_low_detail": 0,
                    "periodic_blocks": [],
                    "regions": [],
                }
            )
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=zero_heatmap,
                applicable=False,
                applicability_reason_fa=NOT_APPLICABLE_SMALL_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
                raw_metrics=base_metrics,
            )

        combined_probability = np.mean(list(prob_fields.values()), axis=0).astype(
            np.float32
        )
        block_counts: dict[str, Any] = {
            "blocks_total": 0,
            "blocks_analyzed": 0,
            "blocks_low_detail": 0,
        }
        periodic_blocks: list[dict[str, Any]] = []
        for top in range(0, height, block):
            for left in range(0, width, block):
                block_counts["blocks_total"] += 1
                gray_block = gray[top : top + block, left : left + block]
                if (
                    gray_block.shape != (block, block)
                    or float(gray_block.std()) < _MIN_BLOCK_STD
                ):
                    block_counts["blocks_low_detail"] += 1
                    continue
                block_counts["blocks_analyzed"] += 1
                best_key: tuple[str, int] | None = None
                best_mean = -1.0
                for key, field in prob_fields.items():
                    mean_probability = float(
                        field[top : top + block, left : left + block].mean()
                    )
                    if mean_probability > best_mean:
                        best_mean = mean_probability
                        best_key = key
                if best_key is None:
                    continue
                best_field = prob_fields[best_key]
                p_block = best_field[top : top + block, left : left + block]
                periodicity = _block_periodicity(p_block)
                if (
                    best_mean >= _MIN_BLOCK_PROB
                    and periodicity["peak_ratio"] >= _MIN_PEAK_RATIO
                    and periodicity["peak_energy_ratio"] >= _MIN_PEAK_ENERGY
                ):
                    quality = min(
                        1.0,
                        0.5 * best_mean
                        + 0.25 * min(1.0, periodicity["peak_ratio"] / 12.0)
                        + 0.25 * min(1.0, periodicity["peak_energy_ratio"] / 0.5),
                    )
                    region_quality = _quality_label(quality)
                    periodic_blocks.append(
                        {
                            "bbox": [
                                left,
                                top,
                                min(block, width - left),
                                min(block, height - top),
                            ],
                            "direction": best_key[0],
                            "scale": best_key[1],
                            "mean_probability": round(best_mean, 4),
                            "peak_ratio": periodicity["peak_ratio"],
                            "peak_energy_ratio": periodicity["peak_energy_ratio"],
                            "dominant_period_px": periodicity["dominant_period_px"],
                            "quality": round(quality, 4),
                            "quality_label": region_quality,
                        }
                    )

        regions = self._connected_regions(periodic_blocks, width=width, height=height)
        periodic_blocks.sort(
            key=lambda item: (-item["quality"], item["bbox"][1], item["bbox"][0])
        )
        regions.sort(key=lambda item: (-item["quality"], item["bbox"][1], item["bbox"][0]))
        flat_combined = combined_probability.ravel()
        base_metrics.update(
            {
                "applicable": True,
                "applicability_reason_fa": None,
                "probability_map_summary": {
                    "mean": round(float(flat_combined.mean()), 4),
                    "p50": round(float(np.percentile(flat_combined, 50.0)), 4),
                    "p95": round(float(np.percentile(flat_combined, 95.0)), 4),
                    "p99": round(float(np.percentile(flat_combined, 99.0)), 4),
                    "max": round(float(flat_combined.max()), 4),
                },
                "configs": config_metrics,
                **block_counts,
                "periodic_blocks": periodic_blocks[:_MAX_PERIODIC_BLOCKS_RECORDED],
                "regions": regions[:_MAX_REGIONS_RECORDED],
                "thresholds": {
                    "min_block_std": _MIN_BLOCK_STD,
                    "min_block_probability": _MIN_BLOCK_PROB,
                    "min_peak_ratio": _MIN_PEAK_RATIO,
                    "min_peak_energy_ratio": _MIN_PEAK_ENERGY,
                },
            }
        )
        return PixelForensicsResult(
            method=self.name,
            score=0.0,
            heatmap=zero_heatmap,
            limitations_fa=LIMITATIONS_FA,
            raw_metrics=base_metrics,
        )

    def _connected_regions(
        self,
        periodic_blocks: list[dict[str, Any]],
        *,
        width: int,
        height: int,
    ) -> list[dict[str, Any]]:
        if not periodic_blocks:
            return []
        block = self.block_size
        cells: dict[tuple[int, int], dict[str, Any]] = {}
        for item in periodic_blocks:
            x, y, _, _ = item["bbox"]
            cells[(x // block, y // block)] = item
        visited: set[tuple[int, int]] = set()
        regions: list[dict[str, Any]] = []
        for start in sorted(cells):
            if start in visited:
                continue
            stack = [start]
            visited.add(start)
            component: list[dict[str, Any]] = []
            while stack:
                current = stack.pop()
                component.append(cells[current])
                cx, cy = current
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        neighbor = (cx + dx, cy + dy)
                        if neighbor in cells and neighbor not in visited:
                            visited.add(neighbor)
                            stack.append(neighbor)
            x0 = min(item["bbox"][0] for item in component)
            y0 = min(item["bbox"][1] for item in component)
            x1 = min(width, max(item["bbox"][0] + item["bbox"][2] for item in component))
            y1 = min(height, max(item["bbox"][1] + item["bbox"][3] for item in component))
            mean_probability = float(
                np.mean([item["mean_probability"] for item in component])
            )
            peak_ratio = max(item["peak_ratio"] for item in component)
            peak_energy = max(item["peak_energy_ratio"] for item in component)
            quality = float(np.mean([item["quality"] for item in component]))
            best = max(component, key=lambda item: item["quality"])
            regions.append(
                {
                    "bbox": [x0, y0, max(1, x1 - x0), max(1, y1 - y0)],
                    "block_count": len(component),
                    "direction": best["direction"],
                    "scale": best["scale"],
                    "mean_probability": round(mean_probability, 4),
                    "max_peak_ratio": round(peak_ratio, 4),
                    "max_peak_energy_ratio": round(peak_energy, 4),
                    "dominant_period_px": best["dominant_period_px"],
                    "quality": round(quality, 4),
                    "quality_label": _quality_label(quality),
                }
            )
        return regions
