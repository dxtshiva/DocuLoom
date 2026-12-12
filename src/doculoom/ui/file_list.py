"""The file list card: rows, page-range editing, drag and drop, and hover preview."""
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHeaderView, QLabel, QLineEdit, QStyle, QStyledItemDelegate,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from doculoom import engine, palette
from doculoom.ui import filetypes, resources, workers

PATH, KIND, PAGES, RANGE, LEVEL, JOB = (Qt.ItemDataRole.UserRole + n for n in range(6))
NAME, TYPE, PAGES_COLUMN, STATUS = range(4)
HEADERS = ["Name", "Type", "Pages", "Status"]
COLUMN_WIDTHS = {TYPE: 110, PAGES_COLUMN: 120, STATUS: 200}
ROW_HEIGHT = 56
ICON_SIZE = 28
PAD = 14
HOVER_DELAY_MS = 500
PREVIEW_CACHE_SIZE = 24
PREVIEW_KINDS = ("pdf", "image")


def status_colour(level, base_palette):
    """Return the text colour for a status level in the current theme."""
    if level not in palette.STATUS_COLOURS:
        return base_palette.placeholderText().color()
    dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return QColor(palette.STATUS_COLOURS[level][1 if dark else 0])


class RowDelegate(QStyledItemDelegate):
    """Paints the 56 px rows and provides the page-range editor."""

    def __init__(self, tree):
        super().__init__(tree)
        self.tree = tree

    def sizeHint(self, option, index):
        return QSize(0, ROW_HEIGHT)

    def createEditor(self, parent, option, index):
        if index.column() != PAGES_COLUMN:
            return None
        editor = QLineEdit(parent)
        editor.setPlaceholderText("All pages")
        return editor

    def setEditorData(self, editor, index):
        editor.setText(index.siblingAtColumn(NAME).data(RANGE) or "")

    def setModelData(self, editor, model, index):
        self.tree.range_committed.emit(self.tree.itemFromIndex(index), editor.text())

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect.adjusted(6, 10, -6, -10))

    def paint(self, painter, option, index):
        painter.save()
        rect = option.rect
        item = self.tree.itemFromIndex(index)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(15, 110, 86, 46))
        elif item is self.tree.hover_item:
            painter.fillRect(rect, QColor(128, 128, 128, 28))
        if index.row() < self.tree.topLevelItemCount() - 1:
            painter.setPen(QColor(128, 128, 128, 64))
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())

        left = rect.left() + PAD
        if index.column() == NAME:
            icon = index.data(Qt.ItemDataRole.DecorationRole)
            if icon:
                icon.paint(painter, QRect(left, rect.center().y() - ICON_SIZE // 2, ICON_SIZE, ICON_SIZE))
            left += ICON_SIZE + 12
        colour = option.palette.text().color()
        if index.column() == STATUS:
            colour = status_colour(index.siblingAtColumn(NAME).data(LEVEL), option.palette)
        mode = Qt.TextElideMode.ElideMiddle if index.column() == NAME else Qt.TextElideMode.ElideRight
        width = rect.right() - PAD - left
        text = option.fontMetrics.elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", mode, width)
        painter.setFont(option.font)
        painter.setPen(colour)
        painter.drawText(QRect(left, rect.top(), width, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class _Tree(QTreeWidget):
    files_dropped = Signal(list)
    hover_changed = Signal(object)
    range_committed = Signal(object, str)

    def __init__(self):
        super().__init__()
        self.hover_item = None
        self.setHeaderLabels(HEADERS)
        self.setRootIsDecorated(False)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setAcceptDrops(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setItemDelegate(RowDelegate(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(NAME, QHeaderView.ResizeMode.Stretch)
        for column, width in COLUMN_WIDTHS.items():
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(column, width)
        header.setSectionsMovable(False)

    def _set_hover(self, item):
        if item is not self.hover_item:
            self.hover_item = item
            self.viewport().update()
            self.hover_changed.emit(item)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.topLevelItemCount() == 0:
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, "Drop files here or click Add files")

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._set_hover(self.itemAt(event.position().toPoint()))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._set_hover(None)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self._set_hover(None)

    def wheelEvent(self, event):
        super().wheelEvent(event)
        self._set_hover(None)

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


class PreviewPopup(QLabel):
    """Floating first-page preview shown while hovering a row."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet("QLabel { background: palette(base); border: 1px solid rgba(128, 128, 128, 0.5); border-radius: 8px; padding: 6px; }")

    def show_pixmap(self, pixmap):
        self.setPixmap(pixmap)
        self.adjustSize()
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = min(pos.x() + 18, area.right() - self.width())
        y = min(pos.y() + 18, area.bottom() - self.height())
        self.move(max(x, area.left()), max(y, area.top()))
        self.show()


class FileList(QFrame):
    """Card holding the file rows, with background checks and hover previews."""

    state_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.tree = _Tree()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.addWidget(self.tree)

        self.inspector = workers.Inspector(self)
        self.inspector.done.connect(self._check_done)
        self.loader = workers.PreviewLoader(self)
        self.loader.ready.connect(self._preview_ready)
        self.popup = PreviewPopup()
        self._cache = OrderedDict()
        self._jobs = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(HOVER_DELAY_MS)
        self._timer.timeout.connect(self._show_preview)

        self.tree.files_dropped.connect(self.add_files)
        self.tree.range_committed.connect(self._commit_range)
        self.tree.hover_changed.connect(self._hover_changed)

    def count(self):
        return self.tree.topLevelItemCount()

    def pending(self):
        return sum(1 for item in self._items() if item.data(NAME, LEVEL) == "busy")

    def _items(self):
        return [self.tree.topLevelItem(i) for i in range(self.count())]

    def sources(self):
        return [engine.Source(Path(item.data(NAME, PATH)), item.data(NAME, RANGE) or "") for item in self._items()]

    def add_files(self, paths):
        for raw in paths:
            path = Path(raw)
            if path.is_file():
                self.tree.addTopLevelItem(self._new_item(path))
        self.state_changed.emit()

    def _new_item(self, path):
        label, key = filetypes.describe(path)
        item = QTreeWidgetItem(["", label, "…", "Checking…"])
        item.setText(NAME, path.name)
        item.setIcon(NAME, resources.file_icon(key))
        item.setData(NAME, PATH, str(path))
        item.setData(NAME, KIND, engine.classify(path))
        item.setData(NAME, LEVEL, "busy")
        item.setFlags((item.flags() | Qt.ItemFlag.ItemIsDragEnabled) & ~Qt.ItemFlag.ItemIsDropEnabled)
        job = self.inspector.submit(path)
        item.setData(NAME, JOB, job)
        self._jobs[job] = item
        return item

    def _check_done(self, job, pages, level, message):
        item = self._jobs.pop(job, None)
        if item is None:
            return
        item.setData(NAME, PAGES, pages)
        item.setData(NAME, LEVEL, level)
        item.setText(STATUS, message)
        item.setText(PAGES_COLUMN, self._pages_text(item))
        if level == "warn":
            item.setIcon(NAME, resources.file_icon("locked"))
        if item.data(NAME, KIND) == "pdf" and level == "ok":
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.tree.viewport().update()
        self.state_changed.emit()

    @staticmethod
    def _pages_text(item):
        if item.data(NAME, LEVEL) == "busy":
            return "…"
        spec = item.data(NAME, RANGE) or ""
        if spec:
            return ", ".join(part.strip() for part in spec.split(",") if part.strip())
        pages = item.data(NAME, PAGES)
        return "–" if pages is None else str(pages)

    def _commit_range(self, item, text):
        if item.data(NAME, PAGES) is None:
            return
        text = text.strip()
        item.setData(NAME, RANGE, text)
        try:
            engine.parse_pages(text, item.data(NAME, PAGES))
            level, message = "ok", "Ready"
        except ValueError as exc:
            level, message = "error", str(exc)
        item.setData(NAME, LEVEL, level)
        item.setText(STATUS, message)
        item.setText(PAGES_COLUMN, self._pages_text(item))

    def _forget(self, item):
        job = item.data(NAME, JOB)
        self.inspector.cancel(job)
        self._jobs.pop(job, None)

    def remove_selected(self):
        for item in self.tree.selectedItems():
            self._forget(item)
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
        self.state_changed.emit()

    def clear(self):
        self.inspector.cancel_all()
        self._jobs.clear()
        self.tree.clear()
        self.state_changed.emit()

    def move_selected(self, step):
        items = sorted(self.tree.selectedItems(), key=self.tree.indexOfTopLevelItem, reverse=step > 0)
        for item in items:
            index = self.tree.indexOfTopLevelItem(item)
            target = index + step
            if 0 <= target < self.count():
                self.tree.takeTopLevelItem(index)
                self.tree.insertTopLevelItem(target, item)
        for item in items:
            item.setSelected(True)

    def _hover_changed(self, item):
        self._timer.stop()
        self.popup.hide()
        if item is not None and item.data(NAME, KIND) in PREVIEW_KINDS and item.data(NAME, LEVEL) == "ok":
            self._timer.start()

    def _show_preview(self):
        item = self.tree.hover_item
        if item is None:
            return
        path = item.data(NAME, PATH)
        if path in self._cache:
            self.popup.show_pixmap(self._cache[path])
        else:
            self.loader.request(path, item.data(NAME, KIND), self.devicePixelRatioF())

    def _preview_ready(self, path, image):
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(self.devicePixelRatioF())
        self._cache[path] = pixmap
        while len(self._cache) > PREVIEW_CACHE_SIZE:
            self._cache.popitem(last=False)
        item = self.tree.hover_item
        if item is not None and item.data(NAME, PATH) == path:
            self.popup.show_pixmap(pixmap)
