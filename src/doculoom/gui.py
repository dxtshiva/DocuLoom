"""DocuLoom main window."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QGuiApplication, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFontComboBox, QFormLayout,
    QGroupBox, QHBoxLayout, QListWidget, QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QSpinBox, QStackedWidget, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from doculoom import __version__, engine, theme

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "assets"
THUMB = QSize(40, 52)
COLUMNS = ["Name", "Type", "Pages", "Range", "Status"]
RANGE_COLUMN = 3
SCHEMES = {"System": Qt.ColorScheme.Unknown, "Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}
TYPE_LABELS = {
    ".pdf": "PDF", ".doc": "Word", ".docx": "Word", ".rtf": "Word", ".xls": "Excel", ".xlsx": "Excel",
    ".ppt": "PowerPoint", ".pptx": "PowerPoint", ".txt": "Text", ".md": "Markdown", ".html": "HTML",
    ".htm": "HTML", ".csv": "CSV",
}


def type_label(path):
    ext = path.suffix.lower()
    return "Image" if ext in engine.IMAGE_EXT else TYPE_LABELS.get(ext, "Unknown")


def thumbnail(path, kind):
    """Return a small preview pixmap for PDFs and images, or None."""
    if kind == "pdf":
        doc = QPdfDocument()
        if doc.load(str(path)) == QPdfDocument.Error.None_ and doc.pageCount() > 0:
            size = doc.pagePointSize(0).toSize()
            size.scale(THUMB, Qt.AspectRatioMode.KeepAspectRatio)
            page = QImage(size, QImage.Format.Format_RGB32)
            page.fill(Qt.GlobalColor.white)
            painter = QPainter(page)
            painter.drawImage(0, 0, doc.render(0, size))
            painter.setPen(QColor("#B4B2A9"))
            painter.drawRect(0, 0, size.width() - 1, size.height() - 1)
            painter.end()
            return QPixmap.fromImage(page)
    elif kind == "image":
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            size.scale(THUMB, Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(size)
        image = reader.read()
        if not image.isNull():
            return QPixmap.fromImage(image)
    return None


class ReadOnlyDelegate(QStyledItemDelegate):
    """Item delegate that makes a column read-only."""

    def createEditor(self, parent, option, index):
        return None


class FileTree(QTreeWidget):
    """File list that accepts dropped files and internal reordering."""

    files_dropped = Signal(list)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.topLevelItemCount() == 0:
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, "Drop files here or click Add files")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            self.files_dropped.emit([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class MergeWorker(QObject):
    """Runs engine.merge on a background thread."""

    progress = Signal(int, int, str)
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, sources, out_path, opts):
        super().__init__()
        self.sources, self.out_path, self.opts = sources, out_path, opts
        self.cancel_requested = False

    def run(self):
        try:
            skipped = engine.merge(
                self.sources, self.out_path, self.opts,
                progress=self.progress.emit, cancelled=lambda: self.cancel_requested,
            )
        except engine.Cancelled:
            self.failed.emit("Merge cancelled.")
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.done.emit(skipped)


class MergePage(QWidget):
    def __init__(self):
        super().__init__()
        self.last_dir = Path.home()
        self.thread = None
        self.worker = None
        self.out_path = None

        self.tree = FileTree()
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(THUMB)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setAcceptDrops(True)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        for column in (0, 1, 2, 4):
            self.tree.setItemDelegateForColumn(column, ReadOnlyDelegate(self.tree))
        self.tree.header().setStretchLastSection(True)
        for column, width in enumerate((250, 90, 60, 90)):
            self.tree.setColumnWidth(column, width)
        self.tree.files_dropped.connect(self.add_files)
        self.tree.itemChanged.connect(self.validate_range)

        add = QPushButton("Add files")
        remove = QPushButton("Remove")
        clear = QPushButton("Clear")
        up = QPushButton("Up")
        down = QPushButton("Down")
        add.clicked.connect(self.choose_files)
        remove.clicked.connect(self.remove_selected)
        clear.clicked.connect(self.tree.clear)
        up.clicked.connect(lambda: self.move_selected(-1))
        down.clicked.connect(lambda: self.move_selected(1))
        buttons = QHBoxLayout()
        for button in (add, remove, clear, up, down):
            buttons.addWidget(button)
        buttons.addStretch()

        left = QVBoxLayout()
        left.addLayout(buttons)
        left.addWidget(self.tree)

        self.image_size = QComboBox()
        for label, value in (("Original", "original"), ("A4", "A4"), ("Letter", "Letter")):
            self.image_size.addItem(label, value)
        self.image_size.setCurrentIndex(1)
        self.image_margin = QSpinBox()
        self.image_margin.setRange(0, 50)
        self.image_margin.setSuffix(" mm")
        self.image_margin.setValue(10)
        self.image_size.currentIndexChanged.connect(lambda: self.image_margin.setEnabled(self.image_size.currentData() != "original"))
        images = QGroupBox("Images")
        form = QFormLayout(images)
        form.addRow("Page size", self.image_size)
        form.addRow("Margin", self.image_margin)

        self.text_size = QComboBox()
        self.text_size.addItems(["A4", "Letter"])
        self.text_margin = QSpinBox()
        self.text_margin.setRange(0, 50)
        self.text_margin.setSuffix(" mm")
        self.text_margin.setValue(15)
        self.text_font = QFontComboBox()
        self.text_font.setCurrentFont(QGuiApplication.font())
        self.text_pt = QSpinBox()
        self.text_pt.setRange(6, 72)
        self.text_pt.setSuffix(" pt")
        self.text_pt.setValue(10)
        text = QGroupBox("Text files")
        form = QFormLayout(text)
        form.addRow("Page size", self.text_size)
        form.addRow("Margin", self.text_margin)
        form.addRow("Font", self.text_font)
        form.addRow("Size", self.text_pt)

        self.bookmarks = QCheckBox("Bookmark per file")
        self.bookmarks.setChecked(True)
        output = QGroupBox("Output")
        QVBoxLayout(output).addWidget(self.bookmarks)

        right = QVBoxLayout()
        right.addWidget(images)
        right.addWidget(text)
        right.addWidget(output)
        right.addStretch()
        options = QWidget()
        options.setLayout(right)
        options.setFixedWidth(240)

        top = QHBoxLayout()
        top.addLayout(left, 1)
        top.addWidget(options)
        self.content = QWidget()
        self.content.setLayout(top)

        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.setFormat("")
        self.bar.setFixedHeight(16)
        self.merge_button = QPushButton("Merge")
        self.merge_button.setObjectName("primary")
        self.merge_button.clicked.connect(self.start_merge)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_merge)
        bottom = QHBoxLayout()
        bottom.addWidget(self.bar, 1)
        bottom.addWidget(self.cancel_button)
        bottom.addWidget(self.merge_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.content, 1)
        layout.addLayout(bottom)

    def choose_files(self):
        patterns = " ".join(f"*{ext}" for ext in sorted(engine.SUPPORTED_EXT))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", str(self.last_dir), f"Supported files ({patterns})")
        if paths:
            self.last_dir = Path(paths[0]).parent
            self.add_files(paths)

    def add_files(self, paths):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for raw in paths:
                path = Path(raw)
                if path.is_file():
                    self.tree.addTopLevelItem(self.make_item(path))
        finally:
            QApplication.restoreOverrideCursor()

    def make_item(self, path):
        kind = engine.classify(path)
        pages, status, error = None, "Ready", False
        try:
            pages = engine.inspect(path)
        except engine.ConversionError as exc:
            status, error = str(exc), True
        except Exception:
            status, error = "Unreadable file", True
        item = QTreeWidgetItem([path.name, type_label(path), "" if pages is None else str(pages), "", status])
        item.setData(0, Qt.ItemDataRole.UserRole, str(path))
        item.setData(RANGE_COLUMN, Qt.ItemDataRole.UserRole, pages)
        item.setToolTip(0, str(path))
        flags = item.flags() | Qt.ItemFlag.ItemIsDragEnabled
        if kind == "pdf" and not error:
            flags |= Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags & ~Qt.ItemFlag.ItemIsDropEnabled)
        pixmap = None if error else thumbnail(path, kind)
        item.setIcon(0, QIcon(pixmap) if pixmap else self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon))
        if error:
            item.setForeground(4, QColor(theme.CORAL))
        return item

    def validate_range(self, item, column):
        pages = item.data(RANGE_COLUMN, Qt.ItemDataRole.UserRole)
        if column != RANGE_COLUMN or pages is None:
            return
        self.tree.blockSignals(True)
        try:
            engine.parse_pages(item.text(RANGE_COLUMN), pages)
            item.setText(4, "Ready")
            item.setData(4, Qt.ItemDataRole.ForegroundRole, None)
        except ValueError as exc:
            item.setText(4, str(exc))
            item.setForeground(4, QColor(theme.CORAL))
        finally:
            self.tree.blockSignals(False)

    def remove_selected(self):
        for item in self.tree.selectedItems():
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))

    def move_selected(self, step):
        items = sorted(self.tree.selectedItems(), key=self.tree.indexOfTopLevelItem, reverse=step > 0)
        for item in items:
            index = self.tree.indexOfTopLevelItem(item)
            target = index + step
            if 0 <= target < self.tree.topLevelItemCount():
                self.tree.takeTopLevelItem(index)
                self.tree.insertTopLevelItem(target, item)
        for item in items:
            item.setSelected(True)

    def sources(self):
        items = (self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))
        return [engine.Source(Path(item.data(0, Qt.ItemDataRole.UserRole)), item.text(RANGE_COLUMN).strip()) for item in items]

    def options(self):
        return engine.Options(
            image_size=self.image_size.currentData(),
            margin_mm=self.image_margin.value(),
            text_size=self.text_size.currentText(),
            text_margin_mm=self.text_margin.value(),
            text_font=self.text_font.currentFont().family(),
            text_pt=self.text_pt.value(),
            bookmarks=self.bookmarks.isChecked(),
        )

    def start_merge(self):
        if self.tree.topLevelItemCount() == 0:
            QMessageBox.information(self, "DocuLoom", "Add at least one file to merge.")
            return
        name, _ = QFileDialog.getSaveFileName(self, "Save merged PDF", str(self.last_dir / "merged.pdf"), "PDF (*.pdf)")
        if name:
            out_path = Path(name)
            self.last_dir = out_path.parent
            self.merge_to(out_path.with_suffix(".pdf") if out_path.suffix.lower() != ".pdf" else out_path)

    def merge_to(self, out_path):
        self.out_path = out_path
        self.content.setEnabled(False)
        self.merge_button.setEnabled(False)
        self.cancel_button.setVisible(True)
        self.bar.setValue(0)
        self.thread = QThread()
        self.worker = MergeWorker(self.sources(), out_path, self.options())
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.show_progress)
        self.worker.done.connect(self.merge_done)
        self.worker.failed.connect(self.merge_failed)
        self.thread.start()

    def show_progress(self, index, total, name):
        self.bar.setMaximum(max(total, 1))
        self.bar.setValue(index)
        self.bar.setFormat(name)

    def cancel_merge(self):
        if self.worker:
            self.worker.cancel_requested = True

    def finish_ui(self):
        self.thread.quit()
        self.thread.wait()
        self.content.setEnabled(True)
        self.merge_button.setEnabled(True)
        self.cancel_button.setVisible(False)
        self.bar.setFormat("")
        self.bar.setValue(0)

    def merge_done(self, skipped):
        self.finish_ui()
        self.show_result(skipped)

    def merge_failed(self, message):
        self.finish_ui()
        QMessageBox.warning(self, "Merge", message)

    def show_result(self, skipped):
        from pypdf import PdfReader

        count = len(PdfReader(str(self.out_path)).pages)
        box = QMessageBox(self)
        box.setWindowTitle("Merge complete")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"Merged {count} pages into {self.out_path.name}.")
        if skipped:
            box.setInformativeText(f"{len(skipped)} file(s) were skipped.")
            box.setDetailedText("\n".join(f"{name}: {reason}" for name, reason in skipped))
        open_button = box.addButton("Open", QMessageBox.ButtonRole.AcceptRole)
        folder_button = box.addButton("Show in folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.out_path)))
        elif box.clickedButton() is folder_button:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(self.out_path)])


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"DocuLoom {__version__}")
        self.resize(1000, 620)
        self.settings = QSettings("DocuLoom", "DocuLoom")

        rail = QListWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(96)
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


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DocuLoom.DocuLoom")
    app = QApplication(sys.argv)
    app.setApplicationName("DocuLoom")
    app.setStyleSheet(theme.STYLESHEET)
    app.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
