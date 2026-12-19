"""Run offline ROI forensic probes on a local image (no VLM/OCR/network).

The output contains only numeric metrics and bounding boxes (no image content,
no OCR text and no file names). Example:
    .\\.venv\\Scripts\\python.exe scripts\\roi_forensics_probe.py image.jpg ^
        --bbox 641,578,277,38
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from fraudguard.pixel.roi_forensics import probe_image_roi


def _parse_bbox(value: str) -> tuple[int, int, int, int]:
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be x,y,w,h")
    try:
        x, y, w, h = (int(part) for part in parts)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("bbox values must be integers") from exc
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("bbox width and height must be positive")
    return x, y, w, h


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline ROI forensic probe (JPEG ghost, 8x8 grid blockiness, "
            "local periodicity, glyph patch similarity). Numeric output only; "
            "no VLM/OCR/network and no accuracy claim."
        )
    )
    parser.add_argument("image", type=Path, help="Local image path (jpg/jpeg/png).")
    parser.add_argument(
        "--bbox",
        type=_parse_bbox,
        required=True,
        help="Target ROI as x,y,w,h in image pixels.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional JSON output path; prints to stdout when omitted.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with Image.open(args.image) as image:
            rgb = image.convert("RGB")
            import numpy as np

            array = np.asarray(rgb, dtype=np.uint8)
        result = probe_image_roi(array, args.bbox)
    except Exception as exc:  # noqa: BLE001 - CLI should report safely
        print(f"Cannot analyze image: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"Cannot write output: {exc}", file=sys.stderr)
            return 2
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
