"""PyInstaller build definition for DocuLoom."""
from PyInstaller.utils.hooks import collect_data_files

# Bundled files whose path contains one of these fragments are left out of the executable.
DROP = (
    "opengl32sw", "qt6quick", "qt6qml", "qt6opengl", "qt6virtualkeyboard",
    "imageformats/qwebp", "imageformats/qicns", "imageformats/qtga",
    "imageformats/qwbmp", "imageformats/qpdf", "imageformats/qsvg", "opencv_videoio_ffmpeg", "rapidocr/models",
    "pil/_avif", "pil/_webp", "plugins/tls", "translations", "qt6pdf", "qtpdf", "qt6network", "qtnetwork",
)


def kept(entry):
    name = entry[0].replace("\\", "/").lower()
    return not any(fragment in name for fragment in DROP)


a = Analysis(
    ["src/doculoom/__main__.py"],
    pathex=["src"],
    datas=[("assets/icon.ico", "assets"), ("assets/icons", "assets/icons"), ("assets/fonts", "assets/fonts"),
           ("vendor/ghostscript", "ghostscript"), ("vendor/ocr", "ocr"), *collect_data_files("rapidocr")],
    excludes=["PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtOpenGL", "PySide6.QtPdf", "PySide6.QtNetwork"],
)
a.binaries = [entry for entry in a.binaries if kept(entry)]
a.datas = [entry for entry in a.datas if kept(entry)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="DocuLoom", console=False, icon="assets/icon.ico", upx=False,
)
