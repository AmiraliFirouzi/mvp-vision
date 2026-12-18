"""Generate deterministic synthetic document scenarios for offline/manual tests.

All images are fictional and contain no real personal data. They exercise the
standalone classical/VLM-free edition only (metadata, JPEG profile, EXIF/XMP
conflict, line-consistency overlay, erasure hotspot). No VLM/OCR or provider is
used; generation is pure Pillow/numpy and deterministic on this machine.

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\make_offline_scenarios.py
    .\\.venv\\Scripts\\python.exe scripts\\make_offline_scenarios.py scenario_samples
"""

from __future__ import annotations

import io
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEFAULT_OUTPUT_DIR = Path("scenario_samples")

SCENARIO_BUILDERS: tuple[tuple[str, Callable[[], bytes]], ...] = ()


def _font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    windows = Path(r"C:\Windows\Fonts")
    candidates = ["arialbd.ttf", "arial.ttf"] if bold else ["arial.ttf", "arialbd.ttf"]
    candidates += ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
    for name in candidates:
        path = windows / name
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _camera_exif(*, software: str | None = None) -> Image.Exif:
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "EOS R6"
    if software is not None:
        exif[305] = software
    return exif


def _clean_invoice_image(width: int = 900, height: int = 1200) -> Image.Image:
    image = Image.new("RGB", (width, height), (252, 252, 250))
    draw = ImageDraw.Draw(image)
    title = _font(32, bold=True)
    subtitle = _font(19, bold=True)
    body = _font(21)
    bold = _font(21, bold=True)
    small = _font(18)

    draw.rectangle([20, 20, width - 21, height - 21], outline=(50, 65, 80), width=3)
    draw.rectangle([20, 20, width - 21, 110], fill=(228, 236, 244))
    draw.text((45, 36), "DEMO CLINIC INVOICE", font=title, fill=(25, 45, 65))
    draw.text((width - 260, 55), "DEMO HEALTH CENTER", font=subtitle, fill=(45, 70, 95))

    draw.text((45, 140), "Invoice No: DEMO-1405-001", font=body, fill=(25, 25, 25))
    draw.text((width - 270, 140), "Date: 2025-12-18", font=body, fill=(25, 25, 25))
    draw.text((45, 178), "Patient: Demo Person", font=body, fill=(25, 25, 25))
    draw.text((width - 300, 178), "National ID: 0000000000", font=body, fill=(25, 25, 25))
    draw.line([(40, 222), (width - 40, 222)], fill=(70, 70, 70), width=2)

    headers = ["Description", "Qty", "Unit Price", "Line Total"]
    xs = [45, 500, 570, 710]
    for header, x in zip(headers, xs, strict=True):
        draw.text((x, 242), header, font=bold, fill=(30, 30, 30))
    draw.line([(40, 276), (width - 40, 276)], fill=(125, 125, 125), width=1)

    rows = [
        ("Demo Consultation", "1", "150,000", "150,000"),
        ("Demo Lab Test", "2", "75,000", "150,000"),
    ]
    y = 302
    for row in rows:
        for cell, x in zip(row, xs, strict=True):
            draw.text((x, y), cell, font=body, fill=(25, 25, 25))
        y += 55
        draw.line([(40, y - 14), (width - 40, y - 14)], fill=(195, 195, 195), width=1)

    totals = [
        ("Items Subtotal", "300,000"),
        ("Service Tax", "15,000"),
        ("Insurer Share", "200,000"),
        ("Amount Payable", "115,000"),
    ]
    y = 840
    for label, value in totals:
        draw.text((60, y), label, font=bold if "Payable" in label else body, fill=(25, 25, 25))
        draw.text((360, y), value, font=body, fill=(25, 25, 25))
        y += 48
    draw.rectangle([40, 815, width - 40, 1045], outline=(70, 70, 70), width=2)
    draw.rectangle([width - 300, 1080, width - 60, 1150], outline=(160, 45, 45), width=3)
    draw.text((width - 275, 1098), "DEMO STAMP", font=small, fill=(150, 40, 40))
    return image


def _jpeg_bytes(
    image: Image.Image,
    *,
    quality: int,
    exif: Image.Exif | None = None,
    xmp: bytes | None = None,
    progressive: bool = False,
    subsampling: int | None = None,
) -> bytes:
    buffer = io.BytesIO()
    kwargs: dict[str, object] = {
        "format": "JPEG",
        "quality": quality,
        "progressive": progressive,
    }
    if exif is not None:
        kwargs["exif"] = exif
    if xmp is not None:
        kwargs["xmp"] = xmp
    if subsampling is not None:
        kwargs["subsampling"] = subsampling
    image.save(buffer, **kwargs)
    return buffer.getvalue()


def build_clean_camera_baseline() -> bytes:
    return _jpeg_bytes(_clean_invoice_image(), quality=92, exif=_camera_exif())


def build_progressive_camera_444() -> bytes:
    image = _clean_invoice_image(720, 960)
    return _jpeg_bytes(
        image,
        quality=88,
        exif=_camera_exif(),
        progressive=True,
        subsampling=0,
    )


def build_exif_xmp_conflict() -> bytes:
    xmp = (
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description rdf:about="" '
        b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        b'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" '
        b'xmp:CreatorTool="Retouch Studio 2.5" '
        b'photoshop:DateCreated="2025-01-05T10:00:00Z"/>'
        b"</rdf:RDF></x:xmpmeta>"
    )
    exif = _camera_exif(software="Camera Firmware 1.0")
    exif[306] = "2025:01:02 10:00:00"
    exif[36867] = "2025:01:02 10:00:00"
    return _jpeg_bytes(
        _clean_invoice_image(),
        quality=90,
        exif=exif,
        xmp=xmp,
    )


def build_metadata_stripped_messenger() -> bytes:
    raw = _jpeg_bytes(_clean_invoice_image(), quality=70)
    return raw + b"WhatsApp"


def build_font_mismatch_name_line() -> bytes:
    texts = [
        "Demo Clinic Invoice",
        "Patient Name: Demo Person",
        "National ID: 0000000000",
        "Doctor: Demo Doctor",
        "Service: Consultation",
        "Date: 2025-12-18",
        "Total: 300000",
        "Insurance: 200000",
    ]
    image = Image.new("RGB", (900, 620), "white")
    draw = ImageDraw.Draw(image)
    y = 35
    body_font = _font(28)
    tamper_font = _font(42)
    for index, text in enumerate(texts):
        if index == 1:
            rng = np.random.default_rng(1)
            patch = np.full((56, 700, 3), 255, dtype=np.float64)
            patch = np.clip(patch + rng.normal(0, 9, size=patch.shape), 0, 255)
            image.paste(Image.fromarray(patch.astype(np.uint8)), (35, y - 8))
            draw = ImageDraw.Draw(image)
            draw.text((45, y), text, font=tamper_font, fill=(10, 40, 150))
        else:
            draw.text((45, y), text, font=body_font, fill=(20, 20, 20))
        y += 68
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _scanned_paper_bytes(*, extra_noise_patch: bool) -> bytes:
    width, height = 600, 800
    yy, xx = np.mgrid[0:height, 0:width]
    paper = 232 + 7 * np.sin(xx / 95.0) + 4 * np.cos(yy / 80.0)
    base = np.stack([paper, paper * 0.985, paper * 0.95], axis=2)
    image = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    title = _font(26, bold=True)
    body = _font(19)
    number = _font(17)
    draw.rectangle([24, 24, 575, 775], outline=(45, 45, 45), width=2)
    draw.text((40, 38), "DEMO CLINIC BILL", font=title, fill=(25, 25, 25))
    draw.text((40, 86), "Invoice: DEMO-1405-001", font=number, fill=(25, 25, 25))
    draw.text((400, 86), "Date: 2025-12-18", font=number, fill=(25, 25, 25))
    draw.line([(36, 120), (564, 120)], fill=(50, 50, 50), width=2)
    rows = [
        ("Consultation", "1", "150,000"),
        ("Lab Test", "2", "150,000"),
        ("Service Tax", "", "15,000"),
    ]
    y = 145
    for label, qty, amount in rows:
        draw.text((40, y), label, font=body, fill=(25, 25, 25))
        draw.text((300, y), qty, font=number, fill=(25, 25, 25))
        draw.text((430, y), amount, font=number, fill=(25, 25, 25))
        y += 42
    draw.line([(36, 290), (564, 290)], fill=(120, 120, 120), width=1)
    draw.text((40, 310), "Amount Payable", font=body, fill=(25, 25, 25))
    draw.text((400, 310), "315,000", font=number, fill=(25, 25, 25))
    draw.rectangle([380, 690, 555, 755], outline=(160, 45, 45), width=3)
    draw.text((400, 712), "DEMO STAMP", font=_font(16), fill=(145, 40, 40))

    rng = np.random.default_rng(19)
    noisy = np.asarray(image, dtype=np.float32) + rng.normal(
        0.0, 2.4, size=(height, width, 1)
    )
    if extra_noise_patch:
        extra = rng.normal(0.0, 4.0, size=(180, 320, 3))
        noisy[420:600, 140:460] = noisy[420:600, 140:460] + extra
    photo = Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8))
    return _jpeg_bytes(photo, quality=92, exif=_camera_exif())


def _national_id_edit_bytes(*, different_style: bool) -> bytes:
    image = _clean_invoice_image()
    draw = ImageDraw.Draw(image)
    body = _font(21)
    label = "National ID: "
    old = "0000000000"
    new = "0013370000"
    x0, y0 = 900 - 300, 178
    label_width = draw.textlength(label, font=body)
    old_width = int(draw.textlength(old, font=body)) + 4
    x = x0 + label_width
    if not different_style:
        draw.rectangle([x - 1, y0 - 2, x + old_width, y0 + 28], fill=(252, 252, 250))
        draw.text((x, y0), new, font=body, fill=(25, 25, 25))
    else:
        draw.rectangle([x - 3, y0 - 8, x + old_width + 45, y0 + 32], fill=(252, 252, 250))
        draw.text((x - 2, y0 - 6), new, font=_font(28), fill=(15, 30, 80))
    return _jpeg_bytes(image, quality=92, exif=_camera_exif())


def build_national_id_same_style_edit() -> bytes:
    return _national_id_edit_bytes(different_style=False)


def build_national_id_different_style_edit() -> bytes:
    return _national_id_edit_bytes(different_style=True)


def build_scanned_clean_paper() -> bytes:
    return _scanned_paper_bytes(extra_noise_patch=False)


def build_scanned_noisy_patch() -> bytes:
    return _scanned_paper_bytes(extra_noise_patch=True)


def build_paint_erased_patch() -> bytes:
    width, height = 600, 800
    yy, xx = np.mgrid[0:height, 0:width]
    paper = 226 + 10 * np.sin(xx / 85.0) + 7 * np.cos(yy / 70.0)
    base = np.stack([paper, paper * 0.985, paper * 0.95], axis=2)
    image = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    title = _font(28, bold=True)
    body = _font(19)
    number = _font(17)

    draw.rectangle([24, 24, 575, 775], outline=(45, 45, 45), width=2)
    draw.text((40, 38), "HOSPITAL BILL", font=title, fill=(25, 25, 25))
    draw.text((40, 86), "Bill: HB-1405-314", font=number, fill=(25, 25, 25))
    draw.text((440, 104), "Date: 2025-12-18", font=number, fill=(25, 25, 25))
    draw.line([(36, 160), (564, 160)], fill=(50, 50, 50), width=2)
    draw.text((40, 185), " SERVICES", font=body, fill=(25, 25, 25))
    draw.text((300, 185), "QTY", font=body, fill=(25, 25, 25))
    draw.text((430, 185), "AMOUNT", font=body, fill=(25, 25, 25))
    draw.line([(36, 220), (564, 220)], fill=(100, 100, 100), width=1)
    draw.text((40, 235), "Room Charge", font=body, fill=(25, 25, 25))
    draw.text((300, 235), "1", font=number, fill=(25, 25, 25))
    draw.text((400, 235), "1,800,000", font=number, fill=(25, 25, 25))
    draw.text((40, 280), "Nursing Service", font=body, fill=(25, 25, 25))
    draw.text((300, 280), "1", font=number, fill=(25, 25, 25))
    draw.text((400, 280), "50,000", font=number, fill=(25, 25, 25))
    draw.line([(36, 325), (564, 325)], fill=(120, 120, 120), width=1)
    draw.text((40, 400), "Items Subtotal", font=body, fill=(25, 25, 25))
    draw.text((300, 400), "1,850,000", font=number, fill=(25, 25, 25))
    draw.text((40, 445), "Insurance Share", font=body, fill=(25, 25, 25))
    draw.text((300, 445), "1,000,000", font=number, fill=(25, 25, 25))
    draw.text((40, 530), "Amount Payable", font=body, fill=(25, 25, 25))
    draw.text((150, 530), "850,000", font=number, fill=(25, 25, 25))
    draw.rectangle([380, 690, 555, 755], outline=(160, 45, 45), width=3)
    draw.text((400, 712), "HOSPITAL STAMP", font=_font(16), fill=(145, 40, 40))

    rng = np.random.default_rng(42)
    noisy = np.asarray(image, dtype=np.float32)
    noise = rng.normal(0.0, 2.4, size=noisy.shape[:2] + (1,))
    noisy = np.clip(noisy + noise, 0, 255).astype(np.uint8)
    photo = Image.fromarray(noisy)
    ImageDraw.Draw(photo).rectangle((136, 522, 166, 556), fill=(252, 252, 250))
    return _jpeg_bytes(photo, quality=92, exif=_camera_exif())


SCENARIO_BUILDERS = (
    ("clean_camera_baseline.jpg", build_clean_camera_baseline),
    ("progressive_camera_444.jpg", build_progressive_camera_444),
    ("exif_xmp_conflict.jpg", build_exif_xmp_conflict),
    ("metadata_stripped_messenger.jpg", build_metadata_stripped_messenger),
    ("font_mismatch_name_line.png", build_font_mismatch_name_line),
    ("paint_erased_patch.jpg", build_paint_erased_patch),
    ("scanned_clean_paper.jpg", build_scanned_clean_paper),
    ("scanned_noisy_patch.jpg", build_scanned_noisy_patch),
    ("national_id_same_style_edit.jpg", build_national_id_same_style_edit),
    ("national_id_different_style_edit.jpg", build_national_id_different_style_edit),
)


def generate_scenarios(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []
    for filename, builder in SCENARIO_BUILDERS:
        path = output_dir / filename
        path.write_bytes(builder())
        generated.append(path)
    return generated


def main() -> None:
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT_DIR
    for path in generate_scenarios(output_dir):
        print(path.as_posix())


if __name__ == "__main__":
    main()
