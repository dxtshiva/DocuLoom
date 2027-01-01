"""The file list card: rows, page-range editing, drag and drop, passwords, repair, and hover preview."""
import contextlib
import tempfile
from collections import Counter, OrderedDict
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHeaderView, QLabel, QLineEdit, QStyle, QStyledItemDelegate, QToolTip,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from doculoom import engine, palette
from doculoom.ui import filetypes, pages_dialog, prompts, resources, workers

(PATH, KIND, PAGES, RANGE, LEVEL, JOB, KEY, USABLE, FEATURES, REPAIRABLE, PROMPTED, WORK, CHECKED,
 LOCKED, PASSWORD, ASKED, COUNTED) = (Qt.ItemDataRole.UserRole + n for n in range(17))
NAME, TYPE, PAGES_COLUMN, STATUS = range(4)
COLUMNS = {
    "merge": [("name", "Name", 0), ("type", "Type", 110), ("pages", "Pages", 120), ("status", "Status", 200)],
    "convert": [("name", "Name", 0), ("type", "Type", 110), ("pages", "Pages", 120), ("status", "Status", 200)],
    "pages": [("name", "Name", 0), ("type", "Type", 110), ("pages", "Pages", 120), ("status", "Status", 200)],
    "compress": [("name", "Name", 0), ("type", "Type", 90), ("original", "Original size", 120),
                 ("compressed", "Compressed size", 140), ("status", "Status", 160)],
    "protect": [("name", "Name", 0), ("type", "Type", 60), ("password", "Password", 160), ("limits", "Limits", 170),
                ("status", "Status", 140)],
}
ROW_HEIGHT = 56
ICON_SIZE = 28
PAD = 14
PENCIL_SIZE = 14
ALL_PAGES = "All pages"
NO_PASSWORD = "No password"
LIMIT_WORDS = ("print", "copy", "edit")
HOVER_DELAY_MS = 500
PREVIEW_CACHE_SIZE = 24
PREVIEW_KINDS = ("pdf", "image")
SHUTDOWN_WAIT_MS = 5000


def status_colour(level, base_palette):
    """Return the text colour for a status level in the current theme."""
    if level not in palette.STATUS_COLOURS:
        return base_palette.placeholderText().color()
    dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return QColor(palette.STATUS_COLOURS[level][1 if dark else 0])


def limits_text(limits):
    """Return the limits of a file in a few words."""
    blocked = ", ".join(word for word in LIMIT_WORDS if word in limits)
    return f"No {blocked}{' (forms OK)' if 'edit' in limits and 'forms' not in limits else ''}" if blocked else "–"


class RowDelegate(QStyledItemDelegate):
    """Paints the 56 px rows and provides the page-range editor."""

    def __init__(self, tree):
        super().__init__(tree)
        self.tree = tree

    def sizeHint(self, option, index):
        return QSize(0, ROW_HEIGHT)

    def createEditor(self, parent, option, index):
        if self.tree.keys[index.column()] != "pages":
            return None
        self.tree._set_hover(None)
        editor = QLineEdit(parent)
        editor.setPlaceholderText("All pages")
        editor.setToolTip("For example 1-3,5,8-. A missing first page means page 1 and a missing last page means "
                          "the last page, so a lone - is every page and -3 is pages 1 to 3. "
                          "You can also type odd, even, and last, as in 2-last.")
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
        if self.tree.keys[index.column()] == "status":
            colour = status_colour(index.siblingAtColumn(NAME).data(LEVEL), option.palette)
        mode = Qt.TextElideMode.ElideMiddle if index.column() == NAME else Qt.TextElideMode.ElideRight
        width = rect.right() - PAD - left
        shown = index.data(Qt.ItemDataRole.DisplayRole) or ""
        if self.tree.keys[index.column()] == "pages" and item.flags() & Qt.ItemFlag.ItemIsEditable:
            width -= PENCIL_SIZE + 6
            resources.file_icon("pencil", PENCIL_SIZE).paint(
                painter, QRect(rect.right() - PAD - PENCIL_SIZE, rect.center().y() - PENCIL_SIZE // 2,
                               PENCIL_SIZE, PENCIL_SIZE))
            if shown == ALL_PAGES:
                colour = option.palette.placeholderText().color()
        painter.setFont(option.font)
        text = painter.fontMetrics().elidedText(shown, mode, width)
        painter.setPen(colour)
        painter.drawText(QRect(left, rect.top(), width, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class _Tree(QTreeWidget):
    files_dropped = Signal(list)
    hover_changed = Signal(object)
    range_committed = Signal(object, str)

    def __init__(self, columns):
        super().__init__()
        self.hover_item = None
        self.keys = [key for key, _, _ in columns]
        self.setHeaderLabels([label for _, label, _ in columns])
        self.setRootIsDecorated(False)
        self.setAccessibleName("Files to process")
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
        for column, (_, _, width) in enumerate(columns):
            if width:
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
                self.setColumnWidth(column, width)
        header.setSectionsMovable(False)

    def _set_hover(self, item):
        """Set the row under the mouse; there is none while a page range is typed."""
        if self.state() == QAbstractItemView.State.EditingState:
            item = None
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
        QToolTip.hideText()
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
    """Card holding the file rows, with background checks, repair, and hover previews."""

    state_changed = Signal()

    def __init__(self, mode="merge"):
        super().__init__()
        self.mode = mode
        self.target = ""
        self.range_check = None
        self.setObjectName("card")
        self.tree = _Tree(COLUMNS[mode])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.addWidget(self.tree)

        self.ask_repair = prompts.ask_repair
        self.ask_passwords = prompts.ask_passwords
        self.workdir = tempfile.TemporaryDirectory()
        self.inspector = workers.Inspector(self)
        self.inspector.done.connect(self._check_done)
        self.loader = workers.PreviewLoader(self)
        self.loader.ready.connect(self._preview_ready)
        self.popup = PreviewPopup()
        self._cache = OrderedDict()
        self._requested = {}
        self._jobs = {}
        self._counting = {}
        self._new_passwords = {}
        self._limits = {}
        self.ask_pages = pages_dialog.ask_pages
        self._next_key = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(HOVER_DELAY_MS)
        self._timer.timeout.connect(self._show_preview)
        self._notify_timer = QTimer(self)
        self._notify_timer.setSingleShot(True)
        self._notify_timer.timeout.connect(self.state_changed.emit)
        if mode == "protect":
            self.state_changed.connect(self._show_protection)

        self.tree.files_dropped.connect(self.add_files)
        self.tree.range_committed.connect(self._commit_range)
        self.tree.hover_changed.connect(self._hover_changed)
        self.tree.itemClicked.connect(self._item_clicked)

    def column(self, key):
        return self.tree.keys.index(key)

    def set_cell(self, item, key, text):
        if key in self.tree.keys:
            item.setText(self.column(key), text)
            if key in ("status", "limits"):
                item.setToolTip(self.column(key), text)

    def count(self):
        return self.tree.topLevelItemCount()

    def pending(self):
        return len(self._jobs)

    def _notify(self):
        """Report a changed state at once when the checks are over, else once for results that arrive together."""
        if self.pending():
            if not self._notify_timer.isActive():
                self._notify_timer.start(0)
        else:
            self._notify_timer.stop()
            self.state_changed.emit()

    def _items(self):
        return [self.tree.topLevelItem(i) for i in range(self.count())]

    def _source(self, item):
        original, work = Path(item.data(NAME, PATH)), item.data(NAME, WORK) or item.data(NAME, COUNTED)
        return engine.Source(
            Path(work) if work else original, item.data(NAME, RANGE) or "", original if work else None,
            item.data(NAME, PASSWORD) or "", self._new_password(item), self._limits_of(item),
        )

    def _blocked(self, item):
        """Return why the row cannot be turned into the target format, or an empty string."""
        if self.mode in ("pages", "protect"):
            return "" if item.data(NAME, KIND) == "pdf" else "Only PDFs"
        return engine.why_not(Path(item.data(NAME, PATH)), self.target) if self.target else ""

    def _range_error(self, item):
        """Return why the page range of the row is not valid, or an empty string."""
        pages = item.data(NAME, PAGES)
        if pages is None:
            return ""
        return self._problem(item.data(NAME, RANGE) or "", pages)

    def _problem(self, spec, total):
        """Return why the page selection is not valid for a file of this many pages, or an empty string."""
        if self.range_check:
            return self.range_check(spec, total)
        try:
            engine.parse_pages(spec, total)
        except ValueError as exc:
            return str(exc)
        return ""

    def _usable(self, item):
        return bool(item.data(NAME, USABLE)) and not self._blocked(item) and not self._range_error(item)

    def set_target(self, target):
        """Set the format the files are to be converted to, and update every row."""
        self.target = target
        for item in self._items():
            self._show_status(item)
        self.tree.viewport().update()
        self.state_changed.emit()

    def _show_status(self, item):
        """Show the check result of a row, or why it cannot be processed."""
        checked = item.data(NAME, CHECKED)
        if item.data(NAME, LEVEL) == "busy" or not checked:
            return
        level, message = checked
        if item.data(NAME, USABLE):
            reason = self._blocked(item)
            if reason:
                level, message = "warn", reason
            elif self._range_error(item):
                level, message = "error", self._range_error(item)
            elif self.mode == "protect" and self._new_password(item) is None:
                level, message = "warn", NO_PASSWORD
        item.setData(NAME, LEVEL, level)
        self.set_cell(item, "status", message)

    def _check_repaired_copies(self):
        """Mark a row whose repaired copy has been deleted as needing repair again."""
        for item in self._items():
            work = item.data(NAME, WORK)
            if work and not Path(work).exists():
                item.setData(NAME, WORK, None)
                item.setData(NAME, USABLE, False)
                item.setData(NAME, REPAIRABLE, True)
                item.setData(NAME, PROMPTED, False)
                item.setData(NAME, CHECKED, ("warn", "Repaired copy is gone"))
                item.setData(NAME, LEVEL, "warn")
                self.set_cell(item, "status", "Repaired copy is gone")
                self.tree.viewport().update()
            counted = item.data(NAME, COUNTED)
            if counted and not Path(counted).exists():
                for role, value in ((COUNTED, None), (PAGES, None), (RANGE, "")):
                    item.setData(NAME, role, value)
                self._show_status(item)
                self._refresh_pages(item)

    def entries(self):
        """Return (key, Source) for every file that can be processed."""
        self._check_repaired_copies()
        return [(item.data(NAME, KEY), self._source(item)) for item in self._items() if self._usable(item)]

    def sources(self):
        return [source for _, source in self.entries()]

    def unusable(self):
        """Return (name, status) for every file that cannot be processed."""
        self._check_repaired_copies()
        status = self.column("status")
        return [(item.text(NAME), item.text(status)) for item in self._items() if not self._usable(item)]

    def risks(self):
        """Return the names of the signed files and of the restricted files."""
        usable = [item for item in self._items() if self._usable(item)]
        return tuple(
            [item.text(NAME) for item in usable if feature in (item.data(NAME, FEATURES) or [])]
            for feature in ("signed", "restricted")
        )

    def names_with(self, feature):
        """Return the names of the files that can be processed and have the feature, such as "form"."""
        return [item.text(NAME) for item in self._items()
                if self._usable(item) and feature in (item.data(NAME, FEATURES) or [])]

    def password_rows(self, selected_only=False):
        """Return the PDF rows, or only the selected ones."""
        return [item for item in self._items()
                if item.data(NAME, KIND) == "pdf" and (item.isSelected() or not selected_only)]

    @staticmethod
    def opened_with_password(item):
        return bool(item.data(NAME, PASSWORD))

    def _new_password(self, item):
        """Return the password the file is to get, an empty string to remove the one it has, or None when not set."""
        return self._new_passwords.get(item.data(NAME, KEY))

    def give_passwords(self, items, make):
        """Set the new password of each row to what make() returns; an empty one removes the password of the file."""
        for item in items:
            self._new_passwords[item.data(NAME, KEY)] = make()
            self._show_status(item)
        self.tree.viewport().update()
        self.state_changed.emit()

    def _limits_of(self, item):
        return self._limits.get(item.data(NAME, KEY), frozenset())

    def give_limits(self, items, limits):
        """Set what each file is not to allow. A file that has neither a password nor limits then counts as not set."""
        for item in items:
            key = item.data(NAME, KEY)
            self._limits[key] = frozenset(limits)
            if not limits and self._new_password(item) == "" and not self.opened_with_password(item):
                del self._new_passwords[key]
            self._show_status(item)
        self.tree.viewport().update()
        self.state_changed.emit()

    def without_password(self):
        """Return (name, reason) for every file that cannot be protected yet."""
        self._check_repaired_copies()
        status = self.column("status")
        return [(item.text(NAME), NO_PASSWORD if self._usable(item) else item.text(status)) for item in self._items()
                if not self._usable(item) or self._new_password(item) is None]

    def damaged(self):
        """Return the names of the files that are damaged, or were and have a repaired copy."""
        return [item.text(NAME) for item in self._items() if item.data(NAME, REPAIRABLE) or item.data(NAME, WORK)]

    def replaced(self, key):
        """Note that the file of this row now has its new password and limits, or none."""
        for item in self._items():
            if item.data(NAME, KEY) == key:
                item.setData(NAME, PASSWORD, self._new_password(item))
                if not self._new_password(item) and not self._limits_of(item):
                    self._new_passwords.pop(key, None)
                item.setData(NAME, FEATURES, [])
                item.setData(NAME, CHECKED, ("ok", "Ready"))
        self._show_protection()

    def _show_protection(self):
        """Show the limits of each row and which rows share a password, numbering the groups from the top."""
        counts = Counter(self._new_password(item) for item in self._items())
        groups = {}
        for item in self._items():
            password = self._new_password(item)
            if item.data(NAME, KIND) != "pdf":
                text = "–"
            elif password is None:
                text = "Not set"
            elif not password:
                text = "Will be removed" if self.opened_with_password(item) else "None"
            elif counts[password] == 1:
                text = "Own password"
            else:
                text = f"Group {groups.setdefault(password, len(groups) + 1)} ({counts[password]} files)"
            self.set_cell(item, "password", text)
            self.set_cell(item, "limits", limits_text(self._limits_of(item)))

    def set_outcome(self, key, status, level, size=None):
        """Show the result of processing on the row with this key."""
        for item in self._items():
            if item.data(NAME, KEY) == key:
                item.setData(NAME, LEVEL, level)
                self.set_cell(item, "status", status)
                self.set_cell(item, "compressed", prompts.format_size(size) if size else "–")
        self.tree.viewport().update()

    def add_files(self, paths):
        for raw in paths:
            path = Path(raw)
            try:
                if path.is_file():
                    self.tree.addTopLevelItem(self._new_item(path))
            except OSError:
                continue
        self.state_changed.emit()

    def _new_item(self, path):
        label, icon = filetypes.describe(path)
        item = QTreeWidgetItem([""] * len(self.tree.keys))
        item.setText(NAME, path.name)
        item.setToolTip(NAME, str(path))
        self.set_cell(item, "type", label)
        self.set_cell(item, "pages", "…")
        self.set_cell(item, "original", prompts.format_size(path.stat().st_size))
        self.set_cell(item, "compressed", "–")
        self.set_cell(item, "status", "Checking…")
        item.setIcon(NAME, resources.file_icon(icon))
        item.setData(NAME, PATH, str(path))
        item.setData(NAME, KIND, engine.classify(path))
        item.setData(NAME, LEVEL, "busy")
        item.setData(NAME, KEY, self._next_key)
        self._next_key += 1
        item.setFlags((item.flags() | Qt.ItemFlag.ItemIsDragEnabled) & ~Qt.ItemFlag.ItemIsDropEnabled)
        self._start(item, self.inspector.submit(path))
        return item

    def _start(self, item, job):
        item.setData(NAME, JOB, job)
        self._jobs[job] = item

    def _check_done(self, job, result):
        item = self._jobs.pop(job, None)
        then = self._counting.pop(job, None)
        if item is None:
            for leftover in (result.repaired, result.counted):
                if leftover:
                    with contextlib.suppress(OSError):
                        Path(leftover).unlink()
            return
        if then is not None:
            self._count_done(item, result, then)
            return
        if item.data(NAME, USABLE) and not result.usable:
            result = workers.CheckResult(item.data(NAME, PAGES), "warn", "Repair failed", usable=True,
                                         features=frozenset(item.data(NAME, FEATURES)))
        level, message = result.level, result.message
        if self.mode == "compress" and message == workers.FIRST_FRAME:
            level, message = "ok", "Ready"
        if self.mode != "merge" and level == "info":
            if self.mode == "convert" or Path(item.data(NAME, PATH)).suffix.lower() in engine.OOXML_EXT:
                level, message = "ok", "Ready"
            else:
                message = "Converted to PDF"
        item.setData(NAME, PAGES, result.pages)
        item.setData(NAME, CHECKED, (level, message))
        item.setData(NAME, LEVEL, level)
        item.setData(NAME, USABLE, result.usable)
        item.setData(NAME, FEATURES, sorted(result.features.union(item.data(NAME, FEATURES) or [])))
        item.setData(NAME, LOCKED, result.locked)
        item.setData(NAME, REPAIRABLE, result.repairable)
        if result.repaired:
            item.setData(NAME, WORK, str(result.repaired))
        self._show_status(item)
        icon = "locked" if result.locked else filetypes.describe(Path(item.data(NAME, PATH)))[1]
        item.setIcon(NAME, resources.file_icon(icon))
        if result.usable and self._selectable(item.data(NAME, KIND), result.pages):
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self._refresh_pages(item)
        self.tree.viewport().update()
        self._notify()
        if not self.pending():
            QTimer.singleShot(0, self._after_checks)

    def _after_checks(self):
        """Ask for the passwords of newly locked files, then offer repairs."""
        if self.pending():
            return
        locked = [i for i in self._items() if i.data(NAME, LOCKED) and not i.data(NAME, ASKED)]
        if locked:
            self._ask_for_passwords(locked)
        else:
            self._offer_repairs()

    def _ask_for_passwords(self, items):
        for item in items:
            item.setData(NAME, ASKED, True)
        answers = self.ask_passwords(self, [(item.text(NAME), item.data(NAME, PATH)) for item in items])
        unlocked = [(item, password) for item, password in zip(items, answers) if password is not None]
        for item, password in unlocked:
            self._unlock(item, password)
        if unlocked:
            self.state_changed.emit()
        else:
            self._offer_repairs()

    def _unlock(self, item, password):
        item.setData(NAME, PASSWORD, password)
        item.setData(NAME, LOCKED, False)
        item.setData(NAME, PROMPTED, False)
        item.setData(NAME, LEVEL, "busy")
        self.set_cell(item, "pages", "…")
        self.set_cell(item, "status", "Checking…")
        self._start(item, self.inspector.submit(Path(item.data(NAME, PATH)), password))

    def _selectable(self, kind, pages):
        """Return whether a file of this kind can have its pages chosen in this tool."""
        if "pages" not in self.tree.keys:
            return False
        if kind == "pdf":
            return True
        return self.mode == "merge" and (kind == "office" or (kind == "image" and (pages or 0) > 1))

    def _count(self, item, then):
        """Convert a file in the background to learn its page count, then edit the cell or open the window."""
        folder = Path(self.workdir.name) / f"{item.data(NAME, KEY)}-counted"
        folder.mkdir(exist_ok=True)
        item.setData(NAME, LEVEL, "busy")
        self.set_cell(item, "status", "Counting pages…")
        self.set_cell(item, "pages", "…")
        job = self.inspector.submit_count(Path(item.data(NAME, PATH)), folder)
        self._counting[job] = then
        self._start(item, job)
        self._notify()

    def _count_done(self, item, result, then):
        if result.counted:
            item.setData(NAME, COUNTED, str(result.counted))
            item.setData(NAME, PAGES, result.pages)
            item.setData(NAME, LEVEL, item.data(NAME, CHECKED)[0])
            self._show_status(item)
        else:
            item.setData(NAME, USABLE, False)
            item.setData(NAME, CHECKED, (result.level, result.message))
            item.setData(NAME, LEVEL, result.level)
            self._show_status(item)
        self._refresh_pages(item)
        self.tree.viewport().update()
        self._notify()
        if not self.pending():
            QTimer.singleShot(0, self._after_checks)
        if result.counted and then == "dialog":
            self._open_pages_dialog(item)
        elif result.counted and then == "edit":
            self.tree.editItem(item, self.column("pages"))

    def choose_pages(self, item=None):
        """Open the page window for a row, or for the selected row; return False when no row can be used."""
        item = item or next(iter(self.tree.selectedItems()), None)
        if item is None or not item.flags() & Qt.ItemFlag.ItemIsEditable or self.pending():
            return False
        if item.data(NAME, PAGES) is None:
            self._count(item, "dialog")
        else:
            self._open_pages_dialog(item)
        return True

    def _open_pages_dialog(self, item):
        total = item.data(NAME, PAGES)
        spec = self.ask_pages(self, item.text(NAME), total, item.data(NAME, RANGE) or "",
                              lambda text: self._problem(text, total))
        if spec is not None:
            self._commit_range(item, spec)

    def _item_clicked(self, item, column):
        if self.pending():
            return
        if self.tree.keys[column] == "pages":
            if item.flags() & Qt.ItemFlag.ItemIsEditable and item.data(NAME, LEVEL) != "busy":
                if item.data(NAME, PAGES) is None:
                    self._count(item, "edit")
                else:
                    self.tree.editItem(item, column)
            return
        if self.tree.keys[column] != "status":
            return
        if item.data(NAME, LOCKED):
            self._ask_for_passwords([i for i in self._items() if i.data(NAME, LOCKED)])
        elif item.data(NAME, REPAIRABLE):
            self._offer_repairs(again=True)

    def _offer_repairs(self, again=False):
        if self.pending():
            return
        items = [i for i in self._items() if i.data(NAME, REPAIRABLE) and (again or not i.data(NAME, PROMPTED))]
        if not items:
            return
        for item in items:
            item.setData(NAME, PROMPTED, True)
        choices = self.ask_repair(self, [item.text(NAME) for item in items])
        for item, accepted in zip(items, choices):
            if accepted:
                self._repair(item)
        self.state_changed.emit()

    def _repair(self, item):
        item.setData(NAME, LEVEL, "busy")
        item.setData(NAME, REPAIRABLE, False)
        self.set_cell(item, "status", "Repairing…")
        out = Path(self.workdir.name) / f"{item.data(NAME, KEY)}.pdf"
        self._start(item, self.inspector.submit_repair(
            Path(item.data(NAME, PATH)), out, item.data(NAME, PASSWORD) or ""))

    @staticmethod
    def _pages_text(item):
        if item.data(NAME, LEVEL) == "busy":
            return "…"
        spec = item.data(NAME, RANGE) or ""
        if spec:
            return ", ".join(part.strip() for part in spec.split(",") if part.strip())
        if item.flags() & Qt.ItemFlag.ItemIsEditable:
            return ALL_PAGES
        pages = item.data(NAME, PAGES)
        return "–" if pages is None else str(pages)

    def _refresh_pages(self, item):
        """Show the pages of a row and what clicking its cell does."""
        self.set_cell(item, "pages", self._pages_text(item))
        if "pages" not in self.tree.keys:
            return
        tip = ""
        if item.flags() & Qt.ItemFlag.ItemIsEditable:
            pages = item.data(NAME, PAGES)
            tip = "Click to choose pages" if pages is None else f"{pages} page{'s' if pages != 1 else ''}. Click to choose pages"
        item.setToolTip(self.column("pages"), tip)

    def _commit_range(self, item, text):
        if item.data(NAME, PAGES) is None:
            return
        item.setData(NAME, RANGE, text.strip())
        self._show_status(item)
        self._refresh_pages(item)
        self.state_changed.emit()

    def _forget(self, item):
        job = item.data(NAME, JOB)
        self._new_passwords.pop(item.data(NAME, KEY), None)
        self.inspector.cancel(job)
        self._jobs.pop(job, None)
        self._counting.pop(job, None)
        for leftover in (item.data(NAME, WORK), item.data(NAME, COUNTED)):
            if leftover:
                with contextlib.suppress(OSError):
                    Path(leftover).unlink()

    def remove_selected(self):
        self.tree._set_hover(None)
        for item in self.tree.selectedItems():
            self._forget(item)
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
        self.state_changed.emit()
        if not self.pending():
            QTimer.singleShot(0, self._after_checks)

    def clear(self):
        self.tree._set_hover(None)
        for item in self._items():
            self._forget(item)
        self.inspector.cancel_all()
        self._jobs.clear()
        self.tree.clear()
        self.state_changed.emit()

    def shutdown(self):
        """Stop every check and wait for the running ones to end."""
        self.inspector.cancel_all()
        self.loader.stop()
        self.inspector.wait(SHUTDOWN_WAIT_MS)
        self.popup.hide()

    def move_selected(self, step):
        items = sorted(self.tree.selectedItems(), key=self.tree.indexOfTopLevelItem, reverse=step > 0)
        for item in items:
            index = self.tree.indexOfTopLevelItem(item)
            target = index + step
            if 0 <= target < self.count() and not self.tree.topLevelItem(target).isSelected():
                self.tree.takeTopLevelItem(index)
                self.tree.insertTopLevelItem(target, item)
            item.setSelected(True)

    def _hover_changed(self, item):
        self._timer.stop()
        self.popup.hide()
        if item is not None and item.data(NAME, KIND) in PREVIEW_KINDS and item.data(NAME, USABLE):
            self._timer.start()

    def _show_preview(self):
        item = self.tree.hover_item
        if item is None:
            return
        path = item.data(NAME, WORK) or item.data(NAME, PATH)
        key = self._stamp(path)
        if key in self._cache:
            self.popup.show_pixmap(self._cache[key])
        else:
            self._requested[path] = key
            self.loader.request(path, item.data(NAME, KIND), self.devicePixelRatioF(), item.data(NAME, PASSWORD) or "")

    @staticmethod
    def _stamp(path):
        """Return a key that changes when the file at path is replaced."""
        try:
            info = Path(path).stat()
        except OSError:
            return path
        return path, info.st_mtime_ns, info.st_size

    def _preview_ready(self, path, image):
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(self.devicePixelRatioF())
        self._cache[self._requested.pop(path, None) or self._stamp(path)] = pixmap
        while len(self._cache) > PREVIEW_CACHE_SIZE:
            self._cache.popitem(last=False)
        item = self.tree.hover_item
        if item is not None and (item.data(NAME, WORK) or item.data(NAME, PATH)) == path:
            self.popup.show_pixmap(pixmap)
