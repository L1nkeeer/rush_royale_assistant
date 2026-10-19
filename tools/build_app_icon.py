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


def render(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer = QSvgRenderer(str(SVG))
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return image


def main() -> int:
    app = QGuiApplication([])  # noqa: F841 - required for QImage/QPainter
    if not SVG.is_file():
        print(f"Missing {SVG}")
        return 1
    big = render(512)
    big.save(str(PNG))
    frames = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        image = render(size)
        # Convert through a temp buffer so Pillow sees straight RGBA.
        buf = image.convertToFormat(QImage.Format.Format_RGBA8888)
        ptr = buf.bits()
        ptr.setsize(buf.sizeInBytes())
        pil = Image.frombuffer(
            "RGBA", (size, size), bytes(ptr), "raw", "RGBA", 0, 1
        ).copy()
        frames.append(pil)
    frames[-1].save(ICO, format="ICO", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print(f"wrote {PNG} and {ICO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
