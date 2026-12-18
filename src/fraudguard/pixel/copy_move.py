"""Layer 2 auxiliary Copy-Move analysis (SIFT/FLANN/RANSAC, ADR-074).

This detector is a complementary diagnostic for VLM-B: it searches for
internally duplicated image regions with SIFT (or ORB fallback), FLANN matching,
Lowe ratio test, removal of self/near matches, RANSAC geometric validation and
translation-vector clustering. Obvious natural repetitions (near-collinear
matches, table/grid-line regions and flat/low-detail regions) are rejected and
counted; remaining clusters carry source/target bboxes, translation, inlier
count and region-type labels so VLM-B can separate template repetition from
suspicious copy-move. ``score=0.0`` and a zero heatmap keep fusion/scoring
unchanged.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from fraudguard.pixel.base import BasePixelForensicsDetector, validate_rgb
from fraudguard.schemas import PixelForensicsResult

DEFAULT_MAX_FEATURES = 3000
_MIN_KEYPOINTS = 20
_RATIO_TEST = 0.75
_FLANN_INDEX = {"algorithm": 1, "trees": 5}
_FLANN_SEARCH = {"checks": 50}
_MIN_SPATIAL_DISTANCE = 20.0
_VECTOR_TOLERANCE = 8.0
_MIN_DISPLACEMENT = 24.0
_MIN_CLUSTER_MATCHES = 8
_MIN_INLIERS = 8
_RANSAC_REPROJ_THRESHOLD = 4.0
_MAX_SUSPICIOUS_CLUSTERS = 5
_MAX_REJECTED_RECORDED = 10
_MIN_BBOX_SIDE = 8
_MIN_BBOX_AREA = 1500.0
_MAX_BBOX_ASPECT = 10.0
_MIN_MINOR_STD = 4.0
_MIN_AXIS_RATIO = 0.08
_MIN_PATCH_EDGE_F1 = 0.85
_MIN_PATCH_NCC = 0.85
_MAX_PATCH_MAE = 18.0
_RANSAC_SEED = 12345
_NATURAL_REPETITION_TYPES = frozenset({"table_line_or_grid", "flat_or_low_detail"})
_REGION_TYPE_LABELS_FA = {
    "colored_stamp_or_logo": "ناحیهٔ رنگی (مهر/لوگو/علامت رنگی)",
    "table_line_or_grid": "خطوط جدول/شبکه یا نوار خطی",
    "flat_or_low_detail": "ناحیهٔ تخت یا کم‌جزئیات",
    "text_like_ink": "ناحیهٔ متنی/جوهری",
    "textured_background": "پس‌زمینهٔ بافت‌دار",
}
LIMITATIONS_FA = (
    "Copy-Move یک ویژگی کمکی برای بازبینی VLM-B است، نه آستانهٔ قطعی جعل؛ الگوهای تکراری "
    "طبیعی قالب (خطوط جدول، سربرگ/متن ثابت، لوگو) ممکن است خوشهٔ مشابه بسازند و باید نوع "
    "ناحیهٔ مبدأ/مقصد و تصویر سند با هم تفسیر شوند. نواحی بدون بافت/تکرار ملایم و "
    "تبدیل‌های بزرگ ممکن است شناسایی نشوند."
)
INSUFFICIENT_FEATURES_REASON_FA = (
    "تعداد ویژگی‌های بینایی قابل استخراج برای تحلیل Copy-Move کافی نیست (تصویر تخت/کم‌جزئیات)."
)


def _classify_region(rgb: np.ndarray, bbox: list[int]) -> str:
    x, y, w, h = bbox
    crop = rgb[y : y + h, x : x + w]
    if crop.size == 0:
        return "flat_or_low_detail"
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    ycrcb = cv2.cvtColor(crop, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    cb = ycrcb[..., 2]
    cr = ycrcb[..., 1]
    chroma = np.hypot(cb - 128.0, cr - 128.0)
    if float((chroma > 25.0).mean()) > 0.15 or float(chroma.mean()) > 18.0:
        return "colored_stamp_or_logo"
    aspect = max(w, h) / max(1, min(w, h))
    edges = cv2.Canny(gray, 50, 150)
    max_dimension = max(w, h)
    lines = cv2.HoughLinesP(
        edges,
        1,
        np.pi / 180.0,
        threshold=15,
        minLineLength=max(8, int(0.5 * max_dimension)),
        maxLineGap=2,
    )
    if aspect >= 5.0 or (lines is not None and len(lines) >= 1 and float(edges.mean()) < 60.0):
        return "table_line_or_grid"
    if float(gray.std()) < 6.0:
        return "flat_or_low_detail"
    dark_fraction = float(
        (gray < max(80.0, float(gray.mean()) - 40.0)).mean()
    )
    edge_density = float((edges > 0).mean())
    if 0.01 <= dark_fraction <= 0.5 and edge_density > 0.02:
        return "text_like_ink"
    return "textured_background"


def _bbox_from_points(
    points: np.ndarray, *, width: int, height: int, margin: int = 4
) -> list[int]:
    xs = points[:, 0]
    ys = points[:, 1]
    x0 = max(0, int(np.floor(float(xs.min()))) - margin)
    y0 = max(0, int(np.floor(float(ys.min()))) - margin)
    x1 = min(width, int(np.ceil(float(xs.max()))) + margin + 1)
    y1 = min(height, int(np.ceil(float(ys.max()))) + margin + 1)
    return [x0, y0, max(1, x1 - x0), max(1, y1 - y0)]


def _bbox_iou(first: list[int], second: list[int]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    inter_w = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    inter_h = max(0, min(ay + ah, by + bh) - max(ay, by))
    intersection = inter_w * inter_h
    if intersection == 0:
        return 0.0
    union = aw * ah + bw * bh - intersection
    return intersection / union if union > 0 else 0.0


def _extract_features(
    gray: np.ndarray, max_features: int
) -> tuple[str, list[cv2.KeyPoint], np.ndarray | None]:
    if hasattr(cv2, "SIFT_create"):
        detector = cv2.SIFT_create(nfeatures=max_features)
        keypoints, descriptors = detector.detectAndCompute(gray, None)
        return "sift", keypoints, descriptors
    detector = cv2.ORB_create(nfeatures=max_features)
    keypoints, descriptors = detector.detectAndCompute(gray, None)
    return "orb", keypoints, descriptors


def _knn_match(
    detector_name: str, descriptors: np.ndarray
) -> list[list[cv2.DMatch]]:
    if detector_name == "orb":
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
        return matcher.knnMatch(descriptors, descriptors, k=3)
    matcher = cv2.FlannBasedMatcher(_FLANN_INDEX, _FLANN_SEARCH)
    return matcher.knnMatch(descriptors, descriptors, k=3)


def _patch_similarity(
    gray: np.ndarray,
    source_bbox: list[int],
    matrix: np.ndarray,
) -> dict[str, float]:
    """Edge-overlap F1 plus pixel MAE/NCC for target warped back into source bbox."""
    x, y, w, h = source_bbox
    height, width = gray.shape
    warped = cv2.warpAffine(
        gray,
        matrix,
        (width, height),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
    )
    source_crop = gray[y : y + h, x : x + w]
    warped_crop = warped[y : y + h, x : x + w]
    if source_crop.size == 0 or warped_crop.size == 0:
        return {"edge_f1": 0.0, "mae": 255.0, "ncc": 0.0}
    source_edges = cv2.Canny(source_crop, 50, 150) > 0
    warped_edges = cv2.Canny(warped_crop, 50, 150) > 0
    if not source_edges.any() or not warped_edges.any():
        edge_f1 = 0.0
    else:
        kernel = np.ones((3, 3), np.uint8)
        source_dilated = cv2.dilate(source_edges.astype(np.uint8), kernel) > 0
        warped_dilated = cv2.dilate(warped_edges.astype(np.uint8), kernel) > 0
        precision = float((source_edges & warped_dilated).sum()) / float(
            source_edges.sum()
        )
        recall = float((warped_edges & source_dilated).sum()) / float(
            warped_edges.sum()
        )
        edge_f1 = (
            2.0 * precision * recall / (precision + recall)
            if precision + recall > 0.0
            else 0.0
        )
    source_float = source_crop.astype(np.float32)
    warped_float = warped_crop.astype(np.float32)
    mae = float(np.mean(np.abs(source_float - warped_float)))
    source_centered = source_float - float(source_float.mean())
    warped_centered = warped_float - float(warped_float.mean())
    denominator = float(
        np.sqrt((source_centered**2).sum() * (warped_centered**2).sum())
    )
    ncc = (
        float((source_centered * warped_centered).sum() / denominator)
        if denominator > 1e-6
        else 0.0
    )
    return {"edge_f1": edge_f1, "mae": mae, "ncc": ncc}


def _is_collinear(points: np.ndarray) -> bool:
    if len(points) < 3:
        return True
    centered = points.astype(np.float64) - points.astype(np.float64).mean(axis=0)
    singular = np.linalg.svd(centered, compute_uv=False)
    if len(singular) < 2 or singular[0] <= 1e-9:
        return True
    minor_std = float(singular[1]) / float(np.sqrt(len(points)))
    return minor_std < _MIN_MINOR_STD or float(singular[1] / singular[0]) < _MIN_AXIS_RATIO


def _cluster_by_vector(matches: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    clusters: list[dict[str, Any]] = []
    for match in sorted(
        matches, key=lambda item: (round(item["vector"][0], 2), round(item["vector"][1], 2))
    ):
        vector = match["vector"]
        best_cluster: dict[str, Any] | None = None
        best_distance = float("inf")
        for cluster in clusters:
            distance = float(np.linalg.norm(vector - cluster["center"]))
            if distance <= _VECTOR_TOLERANCE and distance < best_distance:
                best_cluster = cluster
                best_distance = distance
        if best_cluster is None:
            clusters.append({"center": vector.copy(), "vectors": [vector], "matches": [match]})
        else:
            best_cluster["matches"].append(match)
            best_cluster["vectors"].append(vector)
            best_cluster["center"] = np.mean(best_cluster["vectors"], axis=0)
    return [cluster["matches"] for cluster in clusters]


class CopyMoveDetector(BasePixelForensicsDetector):
    """Auxiliary internal copy-move search via SIFT/FLANN/RANSAC."""

    name = "copy_move"
    auxiliary = True

    def __init__(self, max_features: int = DEFAULT_MAX_FEATURES) -> None:
        if isinstance(max_features, bool) or not isinstance(max_features, int):
            raise ValueError("max_features must be an integer >= 20")
        if max_features < _MIN_KEYPOINTS:
            raise ValueError("max_features must be an integer >= 20")
        self.max_features = max_features

    def analyze(self, rgb: np.ndarray) -> PixelForensicsResult:
        validate_rgb(rgb)
        height, width = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        cv2.setRNGSeed(_RANSAC_SEED)
        detector_name, keypoints, descriptors = _extract_features(gray, self.max_features)
        rejected_counts: dict[str, int] = {
            "too_few_matches": 0,
            "too_few_inliers": 0,
            "implausible_transform": 0,
            "small_or_collinear": 0,
            "natural_repetition": 0,
            "weak_patch_similarity": 0,
            "near_or_self": 0,
        }
        rejected_records: list[dict[str, Any]] = []
        zero_heatmap = np.zeros((height, width), dtype=np.float32)
        if descriptors is None or len(keypoints) < _MIN_KEYPOINTS:
            raw_metrics: dict[str, Any] = {
                "method": "sift_flann_ransac" if detector_name == "sift" else "orb_bf_ransac",
                "feature_detector": detector_name,
                "keypoints": 0 if keypoints is None else int(len(keypoints)),
                "ratio_matches": 0,
                "matches_after_near_filter": 0,
                "suspicious_clusters": [],
                "rejected_clusters": [],
                "rejected_counts": rejected_counts,
                "ratio_test": _RATIO_TEST,
                "vector_tolerance": _VECTOR_TOLERANCE,
                "ransac_reproj_threshold": _RANSAC_REPROJ_THRESHOLD,
            }
            return PixelForensicsResult(
                method=self.name,
                score=0.0,
                heatmap=zero_heatmap,
                applicable=False,
                applicability_reason_fa=INSUFFICIENT_FEATURES_REASON_FA,
                limitations_fa=LIMITATIONS_FA,
                raw_metrics=raw_metrics,
            )

        cv2.setRNGSeed(_RANSAC_SEED)
        knn = _knn_match(detector_name, descriptors)
        ratio_pairs: list[tuple[int, int, float]] = []
        for query_index, candidates in enumerate(knn):
            others = [
                candidate
                for candidate in candidates
                if candidate.trainIdx != query_index
            ]
            if len(others) < 2:
                continue
            if others[0].distance < _RATIO_TEST * others[1].distance:
                ratio_pairs.append(
                    (query_index, int(others[0].trainIdx), float(others[0].distance))
                )
        seen_pairs: set[tuple[int, int]] = set()
        near_matches: list[dict[str, Any]] = []
        near_removed = 0
        for query_index, train_index, distance in ratio_pairs:
            pair = (
                (query_index, train_index)
                if query_index < train_index
                else (train_index, query_index)
            )
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            first_point = np.asarray(keypoints[query_index].pt, dtype=np.float32)
            second_point = np.asarray(keypoints[train_index].pt, dtype=np.float32)
            if float(np.linalg.norm(second_point - first_point)) < _MIN_SPATIAL_DISTANCE:
                near_removed += 1
                continue
            vector = second_point - first_point
            if vector[0] < 0 or (vector[0] == 0 and vector[1] < 0):
                source_index, target_index = train_index, query_index
                vector = -vector
                source_point, target_point = second_point, first_point
            else:
                source_index, target_index = query_index, train_index
                source_point, target_point = first_point, second_point
            near_matches.append(
                {
                    "source_index": source_index,
                    "target_index": target_index,
                    "source_point": source_point,
                    "target_point": target_point,
                    "vector": vector,
                    "distance": distance,
                }
            )
        rejected_counts["near_or_self"] = near_removed
        raw_metrics = {
            "method": "sift_flann_ransac" if detector_name == "sift" else "orb_bf_ransac",
            "feature_detector": detector_name,
            "keypoints": int(len(keypoints)),
            "ratio_matches": int(len(ratio_pairs)),
            "matches_after_near_filter": int(len(near_matches)),
            "suspicious_clusters": [],
            "rejected_clusters": rejected_records,
            "rejected_counts": rejected_counts,
            "ratio_test": _RATIO_TEST,
            "vector_tolerance": _VECTOR_TOLERANCE,
            "ransac_reproj_threshold": _RANSAC_REPROJ_THRESHOLD,
        }

        clusters = _cluster_by_vector(near_matches)
        candidates: list[dict[str, Any]] = []
        for cluster_matches in clusters:
            match_count = len(cluster_matches)
            if match_count < _MIN_CLUSTER_MATCHES:
                rejected_counts["too_few_matches"] += 1
                continue
            source_points = np.asarray(
                [match["source_point"] for match in cluster_matches], dtype=np.float32
            )
            target_points = np.asarray(
                [match["target_point"] for match in cluster_matches], dtype=np.float32
            )
            if len(source_points) < 3:
                rejected_counts["too_few_inliers"] += 1
                continue
            cv2.setRNGSeed(_RANSAC_SEED)
            matrix, inlier_mask = cv2.estimateAffinePartial2D(
                source_points,
                target_points,
                method=cv2.RANSAC,
                ransacReprojThreshold=_RANSAC_REPROJ_THRESHOLD,
                maxIters=2000,
                confidence=0.99,
            )
            if matrix is None or inlier_mask is None:
                rejected_counts["too_few_inliers"] += 1
                continue
            inlier_indices = np.where(inlier_mask.ravel() > 0)[0]
            inlier_count = int(len(inlier_indices))
            if inlier_count < _MIN_INLIERS:
                rejected_counts["too_few_inliers"] += 1
                record = {
                    "reason": "too_few_inliers",
                    "match_count": match_count,
                    "inlier_count": inlier_count,
                }
                if len(rejected_records) < _MAX_REJECTED_RECORDED:
                    rejected_records.append(record)
                continue
            scale = float(np.hypot(matrix[0, 0], matrix[1, 0]))
            rotation_deg = float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0])))
            if not (0.5 <= scale <= 2.0) or abs(rotation_deg) > 45.0:
                rejected_counts["implausible_transform"] += 1
                if len(rejected_records) < _MAX_REJECTED_RECORDED:
                    rejected_records.append(
                        {
                            "reason": "implausible_transform",
                            "match_count": match_count,
                            "inlier_count": inlier_count,
                            "scale": round(scale, 3),
                            "rotation_deg": round(rotation_deg, 2),
                        }
                    )
                continue
            source_inliers = source_points[inlier_indices]
            target_inliers = target_points[inlier_indices]
            translation = np.median(target_inliers - source_inliers, axis=0)
            if float(np.linalg.norm(translation)) < _MIN_DISPLACEMENT:
                rejected_counts["near_or_self"] += 1
                continue
            source_bbox = _bbox_from_points(source_inliers, width=width, height=height)
            target_bbox = _bbox_from_points(target_inliers, width=width, height=height)
            source_aspect = max(source_bbox[2], source_bbox[3]) / max(
                1, min(source_bbox[2], source_bbox[3])
            )
            target_aspect = max(target_bbox[2], target_bbox[3]) / max(
                1, min(target_bbox[2], target_bbox[3])
            )
            source_area = float(source_bbox[2] * source_bbox[3])
            target_area = float(target_bbox[2] * target_bbox[3])
            if (
                min(source_bbox[2], source_bbox[3]) < _MIN_BBOX_SIDE
                or min(target_bbox[2], target_bbox[3]) < _MIN_BBOX_SIDE
                or source_area < _MIN_BBOX_AREA
                or target_area < _MIN_BBOX_AREA
                or source_aspect > _MAX_BBOX_ASPECT
                or target_aspect > _MAX_BBOX_ASPECT
                or _is_collinear(source_inliers)
                or _is_collinear(target_inliers)
            ):
                rejected_counts["small_or_collinear"] += 1
                continue
            source_type = _classify_region(rgb, source_bbox)
            target_type = _classify_region(rgb, target_bbox)
            if (
                source_type in _NATURAL_REPETITION_TYPES
                or target_type in _NATURAL_REPETITION_TYPES
            ):
                rejected_counts["natural_repetition"] += 1
                if len(rejected_records) < _MAX_REJECTED_RECORDED:
                    rejected_records.append(
                        {
                            "reason": "natural_repetition",
                            "inlier_count": inlier_count,
                            "source_bbox": source_bbox,
                            "target_bbox": target_bbox,
                            "source_region_type": source_type,
                            "target_region_type": target_type,
                        }
                    )
                continue
            patch_similarity = _patch_similarity(gray, source_bbox, matrix)
            if (
                patch_similarity["edge_f1"] < _MIN_PATCH_EDGE_F1
                or patch_similarity["ncc"] < _MIN_PATCH_NCC
                or patch_similarity["mae"] > _MAX_PATCH_MAE
            ):
                rejected_counts["weak_patch_similarity"] += 1
                if len(rejected_records) < _MAX_REJECTED_RECORDED:
                    rejected_records.append(
                        {
                            "reason": "weak_patch_similarity",
                            "inlier_count": inlier_count,
                            "source_bbox": source_bbox,
                            "target_bbox": target_bbox,
                            "patch_similarity": {
                                key: round(value, 4)
                                for key, value in patch_similarity.items()
                            },
                            "source_region_type": source_type,
                            "target_region_type": target_type,
                        }
                    )
                continue
            candidates.append(
                {
                    "source_bbox": source_bbox,
                    "target_bbox": target_bbox,
                    "translation": [
                        round(float(translation[0]), 2),
                        round(float(translation[1]), 2),
                    ],
                    "inlier_count": inlier_count,
                    "match_count": match_count,
                    "scale": round(scale, 3),
                    "rotation_deg": round(rotation_deg, 2),
                    "patch_similarity": {
                        key: round(value, 4)
                        for key, value in patch_similarity.items()
                    },
                    "source_region_type": source_type,
                    "source_region_type_fa": _REGION_TYPE_LABELS_FA[source_type],
                    "target_region_type": target_type,
                    "target_region_type_fa": _REGION_TYPE_LABELS_FA[target_type],
                    "natural_repetition": False,
                }
            )

        candidates.sort(key=lambda item: (-item["inlier_count"], item["translation"]))
        kept: list[dict[str, Any]] = []
        for candidate in candidates:
            duplicate = any(
                _bbox_iou(candidate["source_bbox"], existing["source_bbox"]) > 0.3
                and _bbox_iou(candidate["target_bbox"], existing["target_bbox"]) > 0.3
                for existing in kept
            )
            if duplicate:
                continue
            kept.append(candidate)
            if len(kept) >= _MAX_SUSPICIOUS_CLUSTERS:
                break
        raw_metrics["suspicious_clusters"] = kept
        return PixelForensicsResult(
            method=self.name,
            score=0.0,
            heatmap=zero_heatmap,
            limitations_fa=LIMITATIONS_FA,
            raw_metrics=raw_metrics,
        )
