"""CLI wrapper for the offline/classical diagnostic evaluator (ADR-092/105).

Examples:
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_offline.py samples
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_offline.py samples --robustness ^
        --output offline_report.json

Runs the real offline pipeline (layers 0-2, line consistency and offline policy)
with temporary isolated artifacts/archive; no VLM/OCR/network calls and no
accuracy claims. ``--robustness`` adds jpeg_q60, downscale_half,
messenger_like, blur_gaussian, rotate_small and brightness_contrast variants.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fraudguard.offline_eval import (
    ROBUSTNESS_VARIANTS,
    collect_image_paths,
    evaluate_inputs,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline classical diagnostic evaluator (no VLM/OCR/network; "
            "no ground-truth accuracy claim)."
        )
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="Image files or directories (jpg/jpeg/png) to evaluate.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional JSON output path; prints to stdout when omitted.",
    )
    parser.add_argument(
        "--robustness",
        action="store_true",
        help=(
            "Also evaluate jpeg_q60, downscale_half, messenger_like, "
            "blur_gaussian, rotate_small and brightness_contrast variants."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = collect_image_paths(args.inputs)
    if not paths:
        print("No jpg/jpeg/png images found in inputs.", file=sys.stderr)
        return 2
    variants = ROBUSTNESS_VARIANTS if args.robustness else ("orig",)
    result = evaluate_inputs(args.inputs, variants=variants)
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
    return 0 if result["summary"]["files_with_errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
