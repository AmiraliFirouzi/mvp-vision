r"""Isolated worker for the optional DocTamper/DTD plugin (stage 6 / ADR-077).

Run this script with a *separate* Python environment that has the model
dependencies (torch, numpy, Pillow, opencv, timm, segmentation-models-pytorch,
efficientnet-pytorch, albumentations, lmdb and optionally jpeglib). The core
FraudGuard environment never imports torch; it only invokes this worker as a
subprocess and validates ``result.json`` + ``mask.png``.

Expected model directory layout (downloaded separately; not committed)::

    <model_dir>/models/{__init__.py,dtd.py,fph.py,swins.py,fix_imports.py,...}
    <model_dir>/checkpoints/{dtd_doctamper.pth,swin_imagenet.pt,vph_imagenet.pt,qt_table.pk}

The weights/model code come from the public DocTamper/DTD research release
(Qu et al., CVPR 2023). The DocTamper dataset is non-commercial; verify the
model/code license before any production/commercial use.

CLI::

    python doctamper_worker.py --input image.jpg --output-dir OUT --model-dir DIR

Outputs ``OUT/result.json`` and ``OUT/mask.png`` (same dimensions as input,
0=authentic, 255=candidate). All errors are reported as ``applicable=false`` in
``result.json`` so the main analysis can continue softly.
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time
import traceback
import types
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MODEL_NAME = "DTD-DocTamper"
DEFAULT_PATCH_SIZE = 512
DEFAULT_THRESHOLD = 0.5
IMAGENET_MEAN = (0.485, 0.455, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


def _write_result(output_dir: Path, payload: dict[str, object]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _dct_matrix() -> np.ndarray:
    size = 8
    matrix = np.zeros((size, size), dtype=np.float64)
    for k in range(size):
        alpha = np.sqrt(1.0 / size) if k == 0 else np.sqrt(2.0 / size)
        for n in range(size):
            matrix[k, n] = alpha * np.cos(np.pi * (2 * n + 1) * k / (2 * size))
    return matrix


def _quantized_dct_from_rgb(rgb: np.ndarray, quant_table: np.ndarray) -> np.ndarray:
    """Approximate JPEG quantized luma DCT coefficients from decoded RGB blocks."""
    import cv2

    height, width = rgb.shape[:2]
    y_channel = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)[:, :, 0].astype(np.float32) - 128.0
    blocks = (
        y_channel.reshape(height // 8, 8, width // 8, 8)
        .transpose(0, 2, 1, 3)
        .astype(np.float64)
    )
    matrix = _dct_matrix()
    coeffs = matrix @ blocks @ matrix.T
    quant = np.rint(coeffs / np.asarray(quant_table, dtype=np.float64).reshape(8, 8))
    clipped = np.clip(np.abs(quant), 0.0, 20.0)
    return clipped.transpose(0, 2, 1, 3).reshape(height, width).astype(np.int64)


def _read_jpeglib_dct(input_path: Path) -> np.ndarray:
    import jpeglib

    jpg = jpeglib.read_dct(str(input_path))
    if hasattr(jpg, "Y"):
        blocks = np.asarray(jpg.Y).astype(np.int64)
        if blocks.ndim == 4:
            block_h, block_w, _, _ = blocks.shape
            return blocks.transpose(0, 2, 1, 3).reshape(block_h * 8, block_w * 8)
        if blocks.ndim == 2:
            return blocks
    if hasattr(jpg, "coef_arrays"):
        return np.asarray(jpg.coef_arrays[0]).astype(np.int64)
    raise RuntimeError("jpeglib returned no Y DCT coefficients")


def _select_quant_tables(
    raw_img: Image.Image, standard_tables: dict[int, np.ndarray]
) -> tuple[np.ndarray, np.ndarray, int | None]:
    """Return (actual_quant_table_row_major, model_quant_table, nearest_quality)."""
    quantization = getattr(raw_img, "quantization", None) or {}
    actual: np.ndarray | None = None
    if quantization:
        table = quantization.get(0)
        if table is None:
            table = next(iter(quantization.values()))
        candidate = np.asarray(table, dtype=np.int64).flatten()
        if candidate.size >= 64:
            actual = candidate[:64]
    if actual is None:
        fallback_quality = 90 if 90 in standard_tables else max(standard_tables)
        model_table = np.asarray(standard_tables[fallback_quality], dtype=np.int64).flatten()[:64]
        return model_table.copy(), model_table, None
    best_quality: int | None = None
    best_distance: float | None = None
    best_table: np.ndarray | None = None
    for quality, standard in standard_tables.items():
        standard_vec = np.asarray(standard, dtype=np.int64).flatten()[:64]
        if standard_vec.size != 64:
            continue
        distance = float(np.abs(standard_vec - actual).sum())
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_quality = int(quality)
            best_table = standard_vec
    if best_table is None:
        raise RuntimeError("no standard JPEG quantization tables available")
    return actual.copy(), best_table.copy(), best_quality


def _patch_positions(height: int, width: int, patch_size: int) -> list[tuple[int, int]]:
    ys = list(range(0, max(1, height - patch_size + 1), patch_size))
    if ys[-1] + patch_size < height:
        ys.append(height - patch_size)
    xs = list(range(0, max(1, width - patch_size + 1), patch_size))
    if xs[-1] + patch_size < width:
        xs.append(width - patch_size)
    return [(y, x) for y in ys for x in xs]


def _install_optional_shims() -> None:
    """Provide lightweight inference-only shims when training packages are absent.

    The DTD inference graph only needs the model classes; imports such as
    torchvision/albumentations/lmdb/timm/smp are used by training/evaluation
    code in the original repository. If they are not installed in the isolated
    environment, minimal inference-compatible shims avoid pulling them in.
    """
    import torch.nn as nn

    def ensure(name: str) -> types.ModuleType:
        existing = sys.modules.get(name)
        if existing is not None:
            return existing
        module = types.ModuleType(name)
        module.__path__ = []  # type: ignore[attr-defined]
        sys.modules[name] = module
        parent, _, child = name.rpartition(".")
        if parent and parent in sys.modules:
            setattr(sys.modules[parent], child, module)
        return module

    try:
        import timm.models.layers  # noqa: F401
    except Exception:
        class _DropPath(nn.Module):
            def __init__(self, drop_prob: float = 0.0, scale_by_keep: bool = True) -> None:
                super().__init__()
                self.drop_prob = drop_prob
                self.scale_by_keep = scale_by_keep

            def forward(self, x):
                return x

        def _trunc_normal_(tensor, mean=0.0, std=1.0, a=-2.0, b=2.0):
            return tensor

        def _to_2tuple(value):
            if isinstance(value, (tuple, list)):
                return tuple(value)
            return (value, value)

        timm_mod = ensure("timm")
        timm_models = ensure("timm.models")
        timm_layers = ensure("timm.models.layers")
        timm_drop = ensure("timm.models.layers.drop")
        timm_layers.DropPath = _DropPath
        timm_layers.trunc_normal_ = _trunc_normal_
        timm_layers.to_2tuple = _to_2tuple
        timm_drop.DropPath = _DropPath
        timm_drop.trunc_normal_ = _trunc_normal_
        timm_layers.drop = timm_drop
        timm_models.layers = timm_layers
        timm_mod.models = timm_models
        # Some code paths import the newer ``timm.layers`` path.
        sys.modules.setdefault("timm.layers", timm_layers)

    try:
        import segmentation_models_pytorch.base  # noqa: F401
    except Exception:
        smp = ensure("segmentation_models_pytorch")
        base = ensure("segmentation_models_pytorch.base")
        modules = ensure("segmentation_models_pytorch.base.modules")

        class _Activation(nn.Module):
            def __init__(self, activation=None) -> None:
                super().__init__()
                if isinstance(activation, str):
                    activation = getattr(nn, activation, None)
                if isinstance(activation, type) and issubclass(activation, nn.Module):
                    activation = activation()
                if not isinstance(activation, nn.Module):
                    activation = nn.Identity()
                self.activation = activation

            def forward(self, x):
                return self.activation(x)

        class _SegmentationModel(nn.Module):
            def initialize(self) -> None:
                return None

        modules.Activation = _Activation
        base.modules = modules
        base.SegmentationModel = _SegmentationModel
        smp.base = base

    try:
        import albumentations.pytorch  # noqa: F401
    except Exception:
        alb = ensure("albumentations")
        alb_pytorch = ensure("albumentations.pytorch")
        alb_pytorch.ToTensorV2 = object
        alb.pytorch = alb_pytorch

    for optional_name in ("torchvision", "lmdb", "six"):
        try:
            __import__(optional_name)
        except Exception:
            ensure(optional_name)

    try:
        import tqdm  # noqa: F401
    except Exception:
        tqdm_mod = ensure("tqdm")
        tqdm_mod.tqdm = lambda iterable=None, *args, **kwargs: iterable


def _load_model(model_dir: Path, device: str):
    runtime_models = model_dir / "models"
    for entry in (str(model_dir), str(runtime_models)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    _install_optional_shims()
    for module_name in ("fix_imports", "patch_gelu", "patch_droppath"):
        try:
            __import__(module_name)
        except Exception:
            pass
    # Pickled vph/swin checkpoints in the public release reference classes
    # through ``__main__`` (the original Colab/HF app imported them at top
    # level), so expose the model classes in this worker's global namespace.
    import models.dtd as _dtd_module
    import models.fph as _fph_module
    import models.swins as _swins_module

    for module in (_fph_module, _swins_module, _dtd_module):
        for name in dir(module):
            if not name.startswith("__"):
                globals().setdefault(name, getattr(module, name))
    from models.dtd import seg_dtd

    model = seg_dtd("", 2, device=device)
    checkpoint = torch_load(model_dir / "checkpoints" / "dtd_doctamper.pth")
    state = checkpoint.get("state_dict", checkpoint) if isinstance(checkpoint, dict) else checkpoint
    cleaned = {
        (key[7:] if key.startswith("module.") else key): value
        for key, value in state.items()
    }
    model.load_state_dict(cleaned)
    model = model.to(device)
    model.eval()
    return model


def torch_load(path: Path):
    import torch

    try:
        return torch.load(str(path), map_location="cpu", weights_only=False)
    except TypeError:
        return torch.load(str(path), map_location="cpu")


def predict(
    input_path: Path,
    model_dir: Path,
    *,
    device_preference: str = "auto",
    patch_size: int = DEFAULT_PATCH_SIZE,
    threshold: float = DEFAULT_THRESHOLD,
) -> dict[str, object]:
    import cv2
    import torch

    if not input_path.is_file():
        raise FileNotFoundError(f"input not found: {input_path}")
    checkpoint_dir = model_dir / "checkpoints"
    required = [
        model_dir / "models" / "dtd.py",
        checkpoint_dir / "dtd_doctamper.pth",
        checkpoint_dir / "swin_imagenet.pt",
        checkpoint_dir / "vph_imagenet.pt",
        checkpoint_dir / "qt_table.pk",
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing model files: " + ", ".join(missing))

    if device_preference == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    else:
        device = device_preference
    if device == "cuda" and not torch.cuda.is_available():
        device = "cpu"
    try:
        torch.set_num_threads(max(1, min(8, os.cpu_count() or 4)))
    except Exception:
        pass

    with open(checkpoint_dir / "qt_table.pk", "rb") as handle:
        raw_tables = pickle.load(handle)
    standard_tables = {
        int(key): np.asarray(value)
        for key, value in raw_tables.items()
        if np.asarray(value).size >= 64
    }

    raw_img = Image.open(input_path)
    raw_img.load()
    orientation = raw_img.getexif().get(274, 1)
    oriented = ImageOps.exif_transpose(raw_img).convert("RGB")
    rgb = np.asarray(oriented, dtype=np.uint8)
    height_orig, width_orig = rgb.shape[:2]
    height_aligned = (height_orig // 8) * 8
    width_aligned = (width_orig // 8) * 8
    if height_aligned < 8 or width_aligned < 8:
        raise ValueError(f"image too small for 8x8 DCT grid: {width_orig}x{height_orig}")

    actual_qt, model_qt, nearest_quality = _select_quant_tables(raw_img, standard_tables)

    dct_source = "cv2_quantized_dct"
    dct: np.ndarray | None = None
    if orientation in (1, None):
        try:
            raw_dct = _read_jpeglib_dct(input_path)
            if raw_dct.ndim == 2:
                padded = np.zeros(
                    (max(raw_dct.shape[0], height_aligned), max(raw_dct.shape[1], width_aligned)),
                    dtype=np.int64,
                )
                copy_h = min(raw_dct.shape[0], padded.shape[0])
                copy_w = min(raw_dct.shape[1], padded.shape[1])
                padded[:copy_h, :copy_w] = raw_dct[:copy_h, :copy_w]
                dct = np.clip(np.abs(padded[:height_aligned, :width_aligned]), 0, 20)
                dct_source = "jpeglib"
        except Exception as exc:
            print(
                f"jpeglib unavailable/failed ({type(exc).__name__}: {exc}); "
                "using cv2 fallback",
                flush=True,
            )
            dct = None
    rgb_aligned = rgb[:height_aligned, :width_aligned]
    if dct is None:
        quant_for_division = actual_qt if actual_qt.size >= 64 else model_qt
        dct = _quantized_dct_from_rgb(rgb_aligned, quant_for_division.reshape(8, 8))

    target_height = max(height_aligned, patch_size)
    target_width = max(width_aligned, patch_size)
    target_height = ((target_height + 7) // 8) * 8
    target_width = ((target_width + 7) // 8) * 8
    if (target_height, target_width) != (height_aligned, width_aligned):
        pad_h = target_height - height_aligned
        pad_w = target_width - width_aligned
        rgb_aligned = np.pad(
            rgb_aligned,
            ((0, pad_h), (0, pad_w), (0, 0)),
            mode="constant",
            constant_values=255,
        )
        dct = np.pad(dct, ((0, pad_h), (0, pad_w)), mode="constant", constant_values=0)

    started = time.perf_counter()
    model = _load_model(model_dir, device)
    qt_tensor = (
        torch.from_numpy(np.asarray(model_qt, dtype=np.int64))
        .reshape(1, 1, 8, 8)
        .to(device)
    )
    mean = np.asarray(IMAGENET_MEAN, dtype=np.float32)[:, None, None]
    std = np.asarray(IMAGENET_STD, dtype=np.float32)[:, None, None]
    full_prob = np.zeros((target_height, target_width), dtype=np.float32)
    counts = np.zeros((target_height, target_width), dtype=np.float32)
    positions = _patch_positions(target_height, target_width, patch_size)
    with torch.no_grad():
        for index, (top, left) in enumerate(positions, 1):
            patch_rgb = rgb_aligned[top : top + patch_size, left : left + patch_size]
            patch_dct = dct[top : top + patch_size, left : left + patch_size]
            image_tensor = torch.from_numpy(patch_rgb.transpose(2, 0, 1)).float() / 255.0
            image_tensor = (image_tensor - torch.from_numpy(mean)) / torch.from_numpy(std)
            image_tensor = image_tensor.unsqueeze(0).to(device)
            dct_tensor = (
                torch.from_numpy(np.clip(np.abs(patch_dct), 0, 20).astype(np.int64))
                .unsqueeze(0)
                .to(device)
            )
            logits = model(image_tensor, dct_tensor, qt_tensor)
            if isinstance(logits, (tuple, list)):
                logits = logits[0]
            probabilities = (
                torch.softmax(logits.float(), dim=1)[0, 1].detach().cpu().numpy()
            )
            if probabilities.shape != (patch_size, patch_size):
                probabilities = cv2.resize(
                    probabilities.astype(np.float32),
                    (patch_size, patch_size),
                    interpolation=cv2.INTER_LINEAR,
                )
            full_prob[top : top + patch_size, left : left + patch_size] += probabilities
            counts[top : top + patch_size, left : left + patch_size] += 1.0
            if index == 1 or index == len(positions) or index % 10 == 0:
                print(f"patch {index}/{len(positions)} done", flush=True)

    prob_map = full_prob / np.maximum(counts, 1.0)
    valid_prob = prob_map[:height_aligned, :width_aligned]
    mask_aligned = (
        (valid_prob > threshold).astype(np.uint8) * 255
    )
    mask_full = np.zeros((height_orig, width_orig), dtype=np.uint8)
    mask_full[:height_aligned, :width_aligned] = mask_aligned
    mean_probability = float(valid_prob.mean()) if valid_prob.size else 0.0
    mask_area_ratio = float((mask_full > 0).mean()) if mask_full.size else 0.0
    duration_ms = max(0, int(round((time.perf_counter() - started) * 1000.0)))
    return {
        "mask": mask_full,
        "mean_tampered_probability": round(mean_probability, 6),
        "mask_area_ratio": round(mask_area_ratio, 6),
        "duration_ms": duration_ms,
        "device": device,
        "patch_count": len(positions),
        "patch_size": patch_size,
        "threshold": threshold,
        "dct_source": dct_source,
        "qt_quality": nearest_quality,
        "orientation": int(orientation) if isinstance(orientation, int) else 1,
        "model": MODEL_NAME,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DocTamper/DTD isolated inference worker")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument("--patch-size", default=DEFAULT_PATCH_SIZE, type=int)
    parser.add_argument("--threshold", default=DEFAULT_THRESHOLD, type=float)
    args = parser.parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = predict(
            args.input,
            args.model_dir,
            device_preference=args.device,
            patch_size=args.patch_size,
            threshold=args.threshold,
        )
        mask = result.pop("mask")
        Image.fromarray(mask, mode="L").save(args.output_dir / "mask.png", format="PNG")
        _write_result(
            args.output_dir,
            {
                "applicable": True,
                "mask_file": "mask.png",
                "width": int(mask.shape[1]),
                "height": int(mask.shape[0]),
                **result,
            },
        )
        return 0
    except Exception as exc:
        error_text = f"{type(exc).__name__}: {exc}"
        print(traceback.format_exc(), file=sys.stderr, flush=True)
        _write_result(
            args.output_dir,
            {
                "applicable": False,
                "error": error_text[:500],
                "model": MODEL_NAME,
            },
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
