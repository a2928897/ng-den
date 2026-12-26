"""Resize the house logo into PWA and Apple touch icons. Do not redraw the artwork."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "public" / "ng-den-logo.jpg"
ICONS = ROOT / "public" / "icons"
SIZES = (72, 96, 128, 144, 152, 180, 192, 384, 512)
# Maskable icons need a safe zone so the rounded house stays inside Android masks.
MASKABLE_SCALE = 0.8
BLACK = (0, 0, 0, 255)


def contain_square(image: Image.Image, size: int, scale: float) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), BLACK)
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
    for size in SIZES:
        contain_square(artwork, size, 1.0).save(ICONS / f"icon-{size}x{size}.png", format="PNG")
    for size in (192, 512):
        contain_square(artwork, size, MASKABLE_SCALE).save(
            ICONS / f"icon-{size}x{size}-maskable.png",
            format="PNG",
        )


if __name__ == "__main__":
    main()
