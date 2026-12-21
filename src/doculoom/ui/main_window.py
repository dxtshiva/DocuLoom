"""Main window: tool rail, tool pages, and theme menu."""
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QWidget

from doculoom import __version__
from doculoom.ui import theme
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.convert_page import ConvertPage
from doculoom.ui.merge_page import MergePage
from doculoom.ui.pages_page import PagesPage

SCHEMES = {"System": Qt.ColorScheme.Unknown, "Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"DocuLoom {__version__}")
        self.resize(1080, 680)
        self.settings = QSettings("DocuLoom", "DocuLoom")

        rail = QListWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(104)
        rail.addItems(["Merge", "Compress", "Convert", "Pages"])
        rail.setCurrentRow(0)
        self.merge_page = MergePage()
        self.compress_page = CompressPage()
        self.convert_page = ConvertPage()
        self.pages_page = PagesPage()
        stack = QStackedWidget()
        stack.addWidget(self.merge_page)
        stack.addWidget(self.compress_page)
        stack.addWidget(self.convert_page)
        stack.addWidget(self.pages_page)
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
        for page in (self.merge_page, self.compress_page, self.convert_page, self.pages_page):
            page.files.shutdown()
        super().closeEvent(event)

    def set_theme(self, name):
        QGuiApplication.styleHints().setColorScheme(SCHEMES[name])
        self.settings.setValue("theme", name)
        self.refresh_stylesheet()

    def refresh_stylesheet(self):
        app = QApplication.instance()
        app.setStyleSheet("")
        app.setStyleSheet(theme.STYLESHEET)
        for page in (self.merge_page, self.compress_page, self.convert_page, self.pages_page):
            page.files.tree.viewport().update()
