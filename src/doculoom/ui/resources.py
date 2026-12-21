"""Locations of bundled files and the tinted SVG file icons."""
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from doculoom import palette

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3])) / "assets"
ICON_FILES = {
    "pdf": "file-type-pdf", "image": "photo", "word": "file-text", "excel": "file-spreadsheet",
    "powerpoint": "presentation", "text": "file-type-txt", "locked": "lock", "pencil": "pencil",
}
_cache = {}


def file_icon(key, size=28):
    """Return the file-type icon for a key, drawn in its colour at the given size."""
    if (key, size) not in _cache:
        svg = (ASSETS / "icons" / f"{ICON_FILES[key]}.svg").read_text(encoding="utf-8")
        svg = svg.replace("currentColor", palette.ICON_COLOURS[key])
        ratio = QGuiApplication.primaryScreen().devicePixelRatio()
        pixmap = QPixmap(round(size * ratio), round(size * ratio))
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(ratio)
        _cache[(key, size)] = QIcon(pixmap)
    return _cache[(key, size)]
