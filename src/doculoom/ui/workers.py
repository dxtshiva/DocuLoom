"""Background work: file checks, preview rendering, and merging."""
import time
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QImageReader, QPainter
from PySide6.QtPdf import QPdfDocument

from doculoom import engine

PREVIEW_BOX = QSize(240, 320)
CHECK_THREADS = 4
PREVIEW_THREADS = 2
PROGRESS_INTERVAL = 0.04


def check_file(path):
    """Return (page count, level, message) describing a file for the list."""
    try:
        pages = engine.inspect(path)
    except engine.PasswordError:
        return None, "warn", "Password protected"
    except engine.ConversionError as exc:
        return None, "error", str(exc)
    except Exception:
        return None, "error", "Unreadable file"
    if pages is None:
        return None, "info", "Converted on merge"
    return pages, "ok", "Ready"


def render_preview(path, kind, ratio):
    """Render a first-page or image preview that fits the preview box, or return None."""
    box = QSize(round(PREVIEW_BOX.width() * ratio), round(PREVIEW_BOX.height() * ratio))
    if kind == "pdf":
        doc = QPdfDocument()
        if doc.load(str(path)) != QPdfDocument.Error.None_ or doc.pageCount() < 1:
            return None
        size = doc.pagePointSize(0).toSize()
        size.scale(box, Qt.AspectRatioMode.KeepAspectRatio)
        page = QImage(size, QImage.Format.Format_RGB32)
        page.fill(Qt.GlobalColor.white)
        painter = QPainter(page)
        painter.drawImage(0, 0, doc.render(0, size))
        painter.end()
        doc.close()
        return page
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        size.scale(box, Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(size)
    image = reader.read()
    return None if image.isNull() else image


class _CheckTask(QRunnable):
    def __init__(self, owner, job, path):
        super().__init__()
        self.owner, self.job, self.path = owner, job, path

    def run(self):
        if self.job not in self.owner.alive:
            return
        pages, level, message = check_file(self.path)
        if self.job in self.owner.alive:
            try:
                self.owner.done.emit(self.job, pages, level, message)
            except RuntimeError:
                pass  # Ignore results that arrive after the owner is deleted.


class Inspector(QObject):
    """Checks files on a thread pool and reports each result."""

    done = Signal(int, object, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.alive = set()
        self._next = 0
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(CHECK_THREADS)

    def submit(self, path):
        job = self._next
        self._next += 1
        self.alive.add(job)
        self._pool.start(_CheckTask(self, job, path))
        return job

    def cancel(self, job):
        self.alive.discard(job)

    def cancel_all(self):
        self.alive.clear()


class _PreviewTask(QRunnable):
    def __init__(self, owner, path, kind, ratio):
        super().__init__()
        self.owner, self.path, self.kind, self.ratio = owner, path, kind, ratio

    def run(self):
        image = render_preview(self.path, self.kind, self.ratio)
        if image is not None:
            try:
                self.owner.ready.emit(self.path, image)
            except RuntimeError:
                pass  # Ignore results that arrive after the owner is deleted.


class PreviewLoader(QObject):
    """Renders hover previews on a thread pool."""

    ready = Signal(str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(PREVIEW_THREADS)

    def request(self, path, kind, ratio):
        self._pool.start(_PreviewTask(self, path, kind, ratio))


class MergeWorker(QObject):
    """Runs the merge on a background thread and reports progress."""

    progress = Signal(str, int, int, str)
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, sources, out_path, opts):
        super().__init__()
        self.sources, self.out_path, self.opts = sources, Path(out_path), opts
        self._cancel = False
        self._last = 0.0

    def request_cancel(self):
        self._cancel = True

    def _report(self, stage, done, total, label):
        now = time.monotonic()
        if stage == "copy" and done < total and now - self._last < PROGRESS_INTERVAL:
            return
        self._last = now
        self.progress.emit(stage, done, total, label)

    def run(self):
        try:
            result = engine.merge(self.sources, self.out_path, self.opts, self._report, lambda: self._cancel)
        except engine.Cancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.done.emit(result)
