"""Image loading and tone preparation on top of Pillow (optional dependency).

The text engine has no dependencies; converting images requires Pillow.
"""
from __future__ import annotations

import io
import os
import re
import sys
from typing import Callable

try:
    from PIL import Image, ImageOps
    PIL_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without Pillow
    Image = None
    ImageOps = None
    PIL_AVAILABLE = False

Color = tuple[int, int, int]


def require_pillow() -> None:
    if not PIL_AVAILABLE:
        raise RuntimeError(
            "image conversion requires Pillow; install it with: pip install pillow"
        )


def load_image(
    source: str | bytes | os.PathLike[str], background: str | Color = "#000000"
) -> "Image.Image":
    """Load a path, raw bytes or stdin (``-``) as RGB.

    Alpha is composited onto *background* (a ``#rrggbb`` string or an RGB
    tuple) and the EXIF orientation, if any, is applied like any viewer
    would.
    """
    require_pillow()
    base_color = parse_hex(background) if isinstance(background, str) else background
    try:
        if isinstance(source, bytes):
            img = Image.open(io.BytesIO(source))
        elif source == "-":
            img = Image.open(io.BytesIO(sys_stdin_bytes()))
        else:
            if not os.path.isfile(source):
                raise FileNotFoundError(f"no such file: {source}")
            img = Image.open(source)
        img.load()
    except Image.DecompressionBombError as exc:
        raise ValueError(f"image too large: {exc}") from exc
    if "exif" in img.info:
        img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGBA", rgba.size, base_color)
        base.alpha_composite(rgba)
        img = base
    return img.convert("RGB")


def sys_stdin_bytes() -> bytes:
    stdin = sys.stdin
    buffer = getattr(stdin, "buffer", None)
    if buffer is None:
        raise ValueError("standard input is not available")
    data = buffer.read()
    if not data:
        raise ValueError("no image data on stdin")
    return data


_HEX_RE = re.compile(r"^#?([0-9a-f]{3}|[0-9a-f]{6})$", re.IGNORECASE)


def parse_hex(color: str) -> Color:
    """``#rgb``, ``#rrggbb`` or ``rrggbb`` to an RGB tuple; anything else is an error."""
    match = _HEX_RE.match(color.strip()) if isinstance(color, str) else None
    if match is None:
        raise ValueError(f"invalid color: {color!r} (expected #rrggbb)")
    value = match.group(1)
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def to_grid(
    img: "Image.Image",
    cols: int,
    aspect: float = 0.5,
    rows: int | None = None,
) -> "Image.Image":
    """Resize to a character grid; *aspect* compensates tall terminal cells."""
    if cols < 1:
        raise ValueError("width must be at least 1 column")
    w, h = img.size
    if rows is None:
        rows = max(1, round(cols * h / w * aspect)) if w else 1
    return img.resize((cols, rows), Image.Resampling.LANCZOS)  # type: ignore[attr-defined]


def _lut_for(img: "Image.Image", make: "Callable[[int], int]") -> list[int]:
    """256-entry LUT, repeated per band so multiband point() accepts it."""
    lut = [make(v) for v in range(256)]
    return lut * len(img.getbands()) if len(img.getbands()) > 1 else lut


def _clamp(value: float) -> int:
    """Round and clip to a byte; extreme multipliers may overflow to inf."""
    return round(min(255.0, max(0.0, value)))


def adjust_tone(
    gray: "Image.Image",
    brightness: float = 1.0,
    contrast: float = 1.0,
    gamma: float = 1.0,
    invert: bool = False,
    auto_levels: bool = False,
) -> "Image.Image":
    """Apply tone controls to an image (L or RGB), in a sensible order.

    Point LUTs apply equally to every band, so RGB survives intact; only
    auto-levels needs band separation (per-channel histogram stretch).
    """
    out = gray
    if auto_levels:
        if out.mode == "RGB":
            out = Image.merge("RGB", [ImageOps.autocontrast(band, cutoff=2)
                                      for band in out.split()])
        else:
            out = ImageOps.autocontrast(out, cutoff=2)
    if brightness != 1.0:
        out = out.point(_lut_for(out, lambda v: _clamp(v * brightness)))
    if contrast != 1.0:
        out = out.point(_lut_for(out, lambda v: _clamp((v - 128) * contrast + 128)))
    if gamma != 1.0:
        # Exponent > 1 darkens midtones, matching e.g. ImageMagick -gamma.
        out = out.point(_lut_for(out, lambda v: _clamp(255 * ((v / 255) ** gamma))))
    if invert:
        out = ImageOps.invert(out)
    return out


def pixel_grid_gray(img: "Image.Image") -> list[list[int]]:
    if img.mode != "L":
        img = img.convert("L")
    raw = img.tobytes()
    w = img.width
    return [list(raw[y * w : (y + 1) * w]) for y in range(img.height)]


def pixel_grid_rgb(img: "Image.Image") -> list[list[tuple[int, int, int]]]:
    if img.mode != "RGB":
        img = img.convert("RGB")
    raw = img.tobytes()
    w = img.width
    return [
        [tuple(raw[(y * w + x) * 3 : (y * w + x) * 3 + 3]) for x in range(w)]
        for y in range(img.height)
    ]
