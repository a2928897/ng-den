"""Image derivatives produced during archive: display/thumb WebP, color, blurhash."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

from PIL import Image, ImageOps

from ng_den.ingest_validation import SubmissionError, sanitize_image

DISPLAY_MAX_EDGE = 1600
THUMB_MAX_EDGE = 480
_BLURHASH_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~"


@dataclass(frozen=True)
class ImageDerivatives:
    original: bytes
    original_ext: str
    width: int
    height: int
    display: bytes
    display_width: int
    display_height: int
    thumb: bytes
    thumb_width: int
    thumb_height: int
    dominant_color: str
    blurhash: str


def build_image_derivatives(data: bytes) -> ImageDerivatives:
    """Decode an Inbox image and produce the archive variants.

    The original bytes are kept as stored in Inbox. Display and thumb are
    WebP images whose long edge is at most 1600px and 480px.
    """
    sanitized = sanitize_image(data)
    try:
        with Image.open(io.BytesIO(sanitized.data)) as img:
            img = ImageOps.exif_transpose(img)
            img.load()
            rgb = img.convert("RGB")
            width, height = rgb.size
            display, display_size = _webp_resized(rgb, DISPLAY_MAX_EDGE)
            thumb, thumb_size = _webp_resized(rgb, THUMB_MAX_EDGE)
            dominant = _dominant_color(rgb)
            blur = encode_blurhash(rgb)
    except SubmissionError:
        raise
    except Exception as exc:
        raise SubmissionError("image could not be decoded", status=415) from exc
    return ImageDerivatives(
        original=data,
        original_ext=sanitized.extension,
        width=width,
        height=height,
        display=display,
        display_width=display_size[0],
        display_height=display_size[1],
        thumb=thumb,
        thumb_width=thumb_size[0],
        thumb_height=thumb_size[1],
        dominant_color=dominant,
        blurhash=blur,
    )


def _webp_resized(image: Image.Image, max_edge: int) -> tuple[bytes, tuple[int, int]]:
    resized = image.copy()
    resized.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    resized.save(out, format="WEBP", quality=82, method=4)
    return out.getvalue(), resized.size


def _dominant_color(image: Image.Image) -> str:
    sample = image.copy()
    sample.thumbnail((32, 32), Image.Resampling.BOX)
    raw = sample.tobytes()
    if not raw:
        return "#000000"
    count = len(raw) // 3
    red = sum(raw[0::3]) // count
    green = sum(raw[1::3]) // count
    blue = sum(raw[2::3]) // count
    return f"#{red:02x}{green:02x}{blue:02x}"


def encode_blurhash(image: Image.Image, components_x: int = 4, components_y: int = 3) -> str:
    """Encode a BlurHash placeholder for ``image``."""
    sample = image.convert("RGB")
    sample.thumbnail((64, 64), Image.Resampling.BOX)
    width, height = sample.size
    pixels = sample.load()

    factors: list[tuple[float, float, float]] = []
    for y in range(components_y):
        for x in range(components_x):
            norm = 1.0 if x == 0 and y == 0 else 2.0
            r = g = b = 0.0
            for j in range(height):
                for i in range(width):
                    basis = norm * math.cos(math.pi * x * i / width) * math.cos(math.pi * y * j / height)
                    pr, pg, pb = pixels[i, j]
                    r += basis * _srgb_to_linear(pr)
                    g += basis * _srgb_to_linear(pg)
                    b += basis * _srgb_to_linear(pb)
            scale = 1.0 / (width * height)
            factors.append((r * scale, g * scale, b * scale))

    dc = factors[0]
    ac = factors[1:]
    size_flag = (components_x - 1) + (components_y - 1) * 9
    parts = [_encode83(size_flag, 1)]
    if ac:
        actual_max = max(max(abs(c) for c in component) for component in ac)
        quant_max = max(0, min(82, int(math.floor(actual_max * 166 - 0.5))))
        maximum = (quant_max + 1) / 166
        parts.append(_encode83(quant_max, 1))
    else:
        maximum = 1.0
        parts.append(_encode83(0, 1))
    parts.append(_encode83(_encode_dc(dc), 4))
    for component in ac:
        parts.append(_encode83(_encode_ac(component, maximum), 2))
    return "".join(parts)


def _srgb_to_linear(value: int) -> float:
    channel = value / 255.0
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(value: float) -> int:
    value = max(0.0, min(1.0, value))
    if value <= 0.0031308:
        return int(value * 12.92 * 255 + 0.5)
    return int((1.055 * (value ** (1 / 2.4)) - 0.055) * 255 + 0.5)


def _encode_dc(value: tuple[float, float, float]) -> int:
    r = _linear_to_srgb(value[0])
    g = _linear_to_srgb(value[1])
    b = _linear_to_srgb(value[2])
    return (r << 16) + (g << 8) + b


def _encode_ac(value: tuple[float, float, float], maximum: float) -> int:
    def quant(channel: float) -> int:
        scaled = _sign_pow(channel / maximum, 0.5) * 9 + 9.5
        return max(0, min(18, int(math.floor(scaled))))

    return quant(value[0]) * 19 * 19 + quant(value[1]) * 19 + quant(value[2])


def _sign_pow(value: float, exp: float) -> float:
    return math.copysign(abs(value) ** exp, value)


def _encode83(value: int, length: int) -> str:
    chars: list[str] = []
    for i in range(1, length + 1):
        digit = (value // (83 ** (length - i))) % 83
        chars.append(_BLURHASH_CHARS[digit])
    return "".join(chars)
