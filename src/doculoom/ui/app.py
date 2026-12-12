"""Application entry point."""
import ctypes
import sys

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from doculoom.ui import theme
from doculoom.ui.main_window import MainWindow
from doculoom.ui.resources import ASSETS

APP_ID = "DocuLoom.DocuLoom"
FONT_POINT_SIZE = 10


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    app = QApplication(sys.argv)
    app.setApplicationName("DocuLoom")
    family = theme.load_font()
    if family:
        app.setFont(QFont(family, FONT_POINT_SIZE))
    app.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
