"""Main window: tool rail, tool pages, and theme menu."""
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QWidget

from doculoom import __version__
from doculoom.engine import unfinished
from doculoom.ui import theme
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.convert_page import ConvertPage
from doculoom.ui.file_list import SHUTDOWN_WAIT_MS
from doculoom.ui.merge_page import MergePage
from doculoom.ui.pages_page import PagesPage
from doculoom.ui.protect_page import ProtectPage

SCHEMES = {"System": Qt.ColorScheme.Unknown, "Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"DocuLoom {__version__}")
        self.resize(1180, 680)
        self.settings = QSettings("DocuLoom", "DocuLoom")
        unfinished.sweep()

        rail = QListWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(104)
        rail.addItems(["Merge", "Compress", "Convert", "Pages", "Protect"])
        rail.setCurrentRow(0)
        self.merge_page = MergePage()
        self.compress_page = CompressPage()
        self.convert_page = ConvertPage()
        self.pages_page = PagesPage()
        self.protect_page = ProtectPage()
        self.tools = (self.merge_page, self.compress_page, self.convert_page, self.pages_page, self.protect_page)
        stack = QStackedWidget()
        for page in self.tools:
            stack.addWidget(page)
        rail.currentRowChanged.connect(stack.setCurrentIndex)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(rail)
        layout.addWidget(stack, 1)
        self.setCentralWidget(central)

        theme_menu = self.menuBar().addMenu("View").addMenu("Theme")
        group = QActionGroup(self)
        saved = self.settings.value("theme", "System")
        for name in SCHEMES:
            action = QAction(name, self, checkable=True)
            action.setChecked(name == saved)
            action.triggered.connect(lambda checked, n=name: self.set_theme(n))
            group.addAction(action)
            theme_menu.addAction(action)
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda *_: self.refresh_stylesheet())
        self.set_theme(saved if saved in SCHEMES else "System")

    def closeEvent(self, event):
        for page in self.tools:
            page.files.shutdown()
        self.convert_page.counter.cancel_all()
        self.convert_page.counter.wait(SHUTDOWN_WAIT_MS)
        super().closeEvent(event)

    def set_theme(self, name):
        QGuiApplication.styleHints().setColorScheme(SCHEMES[name])
        self.settings.setValue("theme", name)
        self.refresh_stylesheet()

    def refresh_stylesheet(self):
        app = QApplication.instance()
        app.setStyleSheet("")
        app.setStyleSheet(theme.STYLESHEET)
        for page in self.tools:
            page.files.tree.viewport().update()
