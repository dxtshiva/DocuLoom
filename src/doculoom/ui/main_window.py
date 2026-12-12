"""Main window: tool rail, merge page, and theme menu."""
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QListWidget, QMainWindow, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from doculoom import __version__, engine
from doculoom.ui import theme
from doculoom.ui.file_list import FileList
from doculoom.ui.options_panel import OptionsPanel
from doculoom.ui.progress_dialog import ProgressDialog

SCHEMES = {"System": Qt.ColorScheme.Unknown, "Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}


class MergePage(QWidget):
    def __init__(self):
        super().__init__()
        self.last_dir = Path.home()
        self.files = FileList()
        self.options_panel = OptionsPanel()

        add = QPushButton("Add files")
        remove = QPushButton("Remove")
        clear = QPushButton("Clear")
        up = QPushButton("Up")
        down = QPushButton("Down")
        add.clicked.connect(self.choose_files)
        remove.clicked.connect(self.files.remove_selected)
        clear.clicked.connect(self.files.clear)
        up.clicked.connect(lambda: self.files.move_selected(-1))
        down.clicked.connect(lambda: self.files.move_selected(1))
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        for button in (add, remove, clear, up, down):
            toolbar.addWidget(button)
        toolbar.addStretch()

        left = QVBoxLayout()
        left.setSpacing(12)
        left.addLayout(toolbar)
        left.addWidget(self.files, 1)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addLayout(left, 1)
        top.addWidget(self.options_panel)

        self.note = QLabel()
        self.note.setObjectName("muted")
        self.merge_button = QPushButton("Merge")
        self.merge_button.setObjectName("primary")
        self.merge_button.clicked.connect(self.start_merge)
        bottom = QHBoxLayout()
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.merge_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(14)
        layout.addLayout(top, 1)
        layout.addLayout(bottom)

        self.files.state_changed.connect(self.refresh_state)
        self.refresh_state()

    def refresh_state(self):
        count, pending = self.files.count(), self.files.pending()
        if pending:
            self.note.setText(f"Checking {pending} file{'s' if pending != 1 else ''}…")
        elif count:
            self.note.setText(f"{count} file{'s' if count != 1 else ''} ready to merge")
        else:
            self.note.setText("Add files to get started")
        self.merge_button.setEnabled(count > 0 and pending == 0)

    def choose_files(self):
        patterns = " ".join(f"*{ext}" for ext in sorted(engine.SUPPORTED_EXT))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", str(self.last_dir), f"Supported files ({patterns})")
        if paths:
            self.last_dir = Path(paths[0]).parent
            self.files.add_files(paths)

    def start_merge(self):
        name, _ = QFileDialog.getSaveFileName(self, "Save merged PDF", str(self.last_dir / "merged.pdf"), "PDF (*.pdf)")
        if not name:
            return
        out_path = Path(name)
        if out_path.suffix.lower() != ".pdf":
            out_path = out_path.with_suffix(".pdf")
        self.last_dir = out_path.parent
        ProgressDialog(self, self.files.sources(), out_path, self.options_panel.options()).exec()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"DocuLoom {__version__}")
        self.resize(1080, 680)
        self.settings = QSettings("DocuLoom", "DocuLoom")

        rail = QListWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(104)
        rail.addItem("Merge")
        rail.setCurrentRow(0)
        self.merge_page = MergePage()
        stack = QStackedWidget()
        stack.addWidget(self.merge_page)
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

    def set_theme(self, name):
        QGuiApplication.styleHints().setColorScheme(SCHEMES[name])
        self.settings.setValue("theme", name)
        self.refresh_stylesheet()

    def refresh_stylesheet(self):
        app = QApplication.instance()
        app.setStyleSheet("")
        app.setStyleSheet(theme.STYLESHEET)
        self.merge_page.files.tree.viewport().update()
