"""Resize the house logo into PWA, Apple touch, and favicon icons. Do not redraw the artwork."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "public" / "ng-den-logo.jpg"
ICONS = ROOT / "public" / "icons"
FAVICON = ROOT / "public" / "favicon.ico"
SIZES = (72, 96, 128, 144, 152, 180, 192, 384, 512)
FAVICON_SIZES = (16, 32, 48)
# Maskable icons need a safe zone so the house stays inside Android masks.
MASKABLE_SCALE = 0.8


def median_channel(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def logo_background(image: Image.Image) -> tuple[int, int, int, int]:
    rgb = image.convert("RGB")
    width, height = rgb.size
    reds: list[int] = []
    greens: list[int] = []
    blues: list[int] = []
    for x in range(width):
        for y in (0, height - 1):
            red, green, blue = rgb.getpixel((x, y))
            reds.append(red)
            greens.append(green)
            blues.append(blue)
    for y in range(height):
        for x in (0, width - 1):
            red, green, blue = rgb.getpixel((x, y))
            reds.append(red)
            greens.append(green)
            blues.append(blue)
    return (median_channel(reds), median_channel(greens), median_channel(blues), 255)


def contain_square(
    image: Image.Image,
    size: int,
    scale: float,
    background: tuple[int, int, int, int],
) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), background)
    target = max(1, round(size * scale))
    fitted = image.resize((target, target), Image.Resampling.LANCZOS)
    offset = (size - target) // 2
    canvas.paste(fitted, (offset, offset))
    return canvas


def main() -> None:
    if not SOURCE.is_file():
        raise SystemExit(f"missing logo artwork: {SOURCE}")
    ICONS.mkdir(parents=True, exist_ok=True)
    artwork = Image.open(SOURCE).convert("RGBA")
    background = logo_background(artwork)
    for size in SIZES:
        contain_square(artwork, size, 1.0, background).save(
            ICONS / f"icon-{size}x{size}.png",
            format="PNG",
        )
    for size in (192, 512):
        contain_square(artwork, size, MASKABLE_SCALE, background).save(
            ICONS / f"icon-{size}x{size}-maskable.png",
            format="PNG",
        )
    favicon = contain_square(artwork, 48, 1.0, background)
    favicon.save(FAVICON, format="ICO", sizes=[(size, size) for size in FAVICON_SIZES])


if __name__ == "__main__":
    main()
