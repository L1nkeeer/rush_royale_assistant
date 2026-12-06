"""Render assets/ui/logo_mark.svg into a Windows app icon (.ico + .png)."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
SVG = ROOT / "assets" / "ui" / "logo_mark.svg"
PNG = ROOT / "assets" / "ui" / "app_icon.png"
ICO = ROOT / "assets" / "ui" / "app_icon.ico"


ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render_rgba(renderer: QSvgRenderer, size: int) -> Image.Image:
    """Render SVG into a straight-RGBA Pillow image at the given square size."""
    image = QImage(size, size, QImage.Format.Format_RGBA8888)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    raw_bytes = image.constBits().asstring(image.sizeInBytes())
    return Image.frombuffer(
        "RGBA", (size, size), raw_bytes, "raw", "RGBA", image.bytesPerLine(), 1
    ).copy()


def main() -> int:
    app = QGuiApplication([])  # noqa: F841 - required for QImage/QPainter
    if not SVG.is_file():
        print(f"Missing {SVG}")
        return 1
    renderer = QSvgRenderer(str(SVG))
    if not renderer.isValid():
        print(f"Invalid SVG {SVG}")
        return 1

    render_rgba(renderer, 512).save(PNG, format="PNG")
    frames = [render_rgba(renderer, size) for size in ICO_SIZES]
    frames[-1].save(
        ICO,
        format="ICO",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=frames[:-1],
    )
    print(f"wrote {PNG} and {ICO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
