"""Load phone photos (including iPhone HEIC) and shrink them before sending."""
from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageOps

try:  # iPhone photos are often HEIC
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}


def load_image(path: str | Path) -> Image.Image:
    """Open a photo upright (phones store rotation in EXIF) as RGB."""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


def to_jpeg_bytes(img: Image.Image, max_side: int = 1568, quality: int = 85) -> bytes:
    """Downscale so the long side is at most max_side, then encode as JPEG."""
    img = img.copy()
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def to_base64_jpeg(path: str | Path, max_side: int = 1568) -> str:
    return base64.standard_b64encode(to_jpeg_bytes(load_image(path), max_side)).decode("ascii")
