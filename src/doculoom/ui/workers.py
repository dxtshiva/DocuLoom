"""Background work: file checks, repair, preview rendering, merging, compression, and conversion."""
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage, QImageReader

from doculoom import engine

FIRST_FRAME = "First frame only"
PREVIEW_BOX = QSize(240, 320)
CHECK_THREADS = 4
PREVIEW_THREADS = 2
PROGRESS_INTERVAL = 0.04
# The part of the progress bar, from start to end, that each stage of a merge fills.
MERGE_SPANS = {"read": (0, 0.5), "convert": (0, 0.5), "copy": (0.5, 0.9), "write": (0.9, 1)}
COMPRESSED_MERGE_SPANS = {"read": (0, 0.25), "convert": (0, 0.25), "copy": (0.25, 0.4), "write": (0.4, 0.45),
                          "compress": (0.45, 1)}
REPAIR_MESSAGES = {"repaired": "Repaired", "partial": "Partly repaired", "blank": "Looks blank"}
PDF_SCAN_BYTES = 4_000_000
FEATURE_MESSAGES = {
    frozenset(): "Ready",
    frozenset({"signed"}): "Signed",
    frozenset({"form"}): "Fillable form",
    frozenset({"signed", "form"}): "Signed form",
}


@dataclass
class CheckResult:
    pages: int | None
    level: str
    message: str
    usable: bool = False
    features: frozenset = frozenset()
    repairable: bool = False
    repaired: Path | None = None
    locked: bool = False
    counted: Path | None = None


@dataclass
class MergeOutcome:
    result: engine.MergeResult
    compressed: engine.CompressResult | None = None
    note: str = ""


@dataclass
class CompressOutcome:
    items: list = field(default_factory=list)
    cancelled: bool = False
    total: int = 0


def _page_count(source):
    """Return the number of pages of a PDF source, or 0 for other files."""
    if engine.classify(source.path) != "pdf":
        return 0
    return len(engine.open_pdf(source.path, source.password).pages)


def _looks_like_pdf(path):
    if engine.classify(path) != "pdf":
        return False
    with open(path, "rb") as handle:
        if b"%PDF-" not in handle.read(1024):
            return False
        handle.seek(0)
        return any(marker in handle.read(PDF_SCAN_BYTES) for marker in (b" obj", b"\nobj", b"startxref"))


def check_file(path, cancelled=lambda: False, read_through=True, password=""):
    """Describe a file for the list. read_through also reads every page of a PDF for damage."""
    try:
        return _check(path, cancelled, read_through, password)
    except engine.Cancelled:
        raise
    except Exception as exc:
        return CheckResult(None, "error", engine.describe_error(exc))


def _check(path, cancelled, read_through, password):
    try:
        pages = engine.inspect(path, password)
    except engine.PasswordError:
        return CheckResult(None, "warn", "Password needed", locked=True)
    except engine.ConversionError as exc:
        return CheckResult(None, "error", str(exc))
    except (FileNotFoundError, PermissionError):
        raise
    except Exception:
        if _looks_like_pdf(path):
            return CheckResult(None, "warn", "Needs repair", repairable=True)
        return CheckResult(None, "error", "Unreadable file")
    if engine.classify(path) != "pdf":
        return _described(path, pages)
    try:
        features = frozenset(engine.pdf_features(path, password))
    except Exception:
        features = frozenset()
    verdict = engine.looks_damaged(path, cancelled, password) if read_through else False
    if verdict is None:
        return CheckResult(pages, "warn", "Could not be checked", usable=True, features=features)
    if verdict:
        return CheckResult(pages, "warn", "Damaged", usable=True, features=features, repairable=True)
    level = "warn" if features else "ok"
    message = "Restricted" if "restricted" in features else FEATURE_MESSAGES[features]
    return CheckResult(pages, level, message, usable=True, features=features)


def _described(path, pages):
    """Describe a file that is not a PDF."""
    kind = engine.classify(path)
    if kind == "text":
        encoding, guessed = engine.text_encoding(path)
        if guessed:
            return CheckResult(None, "warn", f"Text read as {encoding}", usable=True)
    elif kind == "image" and _animated(path):
        return CheckResult(pages, "warn", FIRST_FRAME, usable=True)
    if pages is None:
        return CheckResult(None, "info", "Converted on merge", usable=True)
    return CheckResult(pages, "ok", "Ready", usable=True)


def _animated(path):
    with Image.open(path) as image:
        return bool(getattr(image, "is_animated", False)) and image.format != "TIFF"


def repair_file(path, out, cancelled, password=""):
    """Repair a PDF into out and describe the repaired copy."""
    try:
        verdict = engine.repair_pdf(path, out, cancelled, password)
    except engine.PasswordError:
        message = "Wrong password" if password else "Password needed"
        return CheckResult(None, "warn", message, locked=True)
    except Exception:
        return CheckResult(None, "error", "Could not be repaired")
    result = check_file(out, read_through=False)
    if not result.usable or not result.pages:
        return CheckResult(None, "error", "Could not be repaired")
    result.level, result.message, result.repaired = "warn", REPAIR_MESSAGES[verdict], Path(out)
    return result


def count_pages(path, folder, cancelled):
    """Convert a Word, Excel, or PowerPoint file into folder and report its page count and the PDF."""
    try:
        pdf = engine.to_pdf(path, folder, engine.Options(), cancelled)
        return CheckResult(len(engine.open_pdf(pdf).pages), "info", "Converted on merge", usable=True, counted=pdf)
    except engine.Cancelled:
        raise
    except Exception as exc:
        return CheckResult(None, "error", engine.describe_error(exc))


def render_preview(path, kind, ratio, password="", cancelled=lambda: False):
    """Render a first-page or image preview that fits the preview box, or return None."""
    box = QSize(round(PREVIEW_BOX.width() * ratio), round(PREVIEW_BOX.height() * ratio))
    if kind == "pdf":
        try:
            page = engine.open_pdf(path, password).pages[0]
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            if page.rotation % 180:
                width, height = height, width
            scale = min(box.width() / width, box.height() / height)
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "page.png"
                engine.render_first_page(path, out, max(round(width * scale), 1), max(round(height * scale), 1),
                                         password, cancelled)
                image = QImage(str(out))
        except Exception:
            return None
        return None if image.isNull() else image
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        size.scale(box, Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(size)
    image = reader.read()
    return None if image.isNull() else image


class _FileTask(QRunnable):
    def __init__(self, owner, job, work):
        super().__init__()
        self.owner, self.job, self.work = owner, job, work

    def run(self):
        if self.job not in self.owner.alive:
            return
        try:
            result = self.work()
        except engine.Cancelled:
            return
        except Exception as exc:
            result = CheckResult(None, "error", engine.describe_error(exc))
        if self.job in self.owner.alive:
            try:
                self.owner.done.emit(self.job, result)
            except RuntimeError:
                pass  # Ignore results that arrive after the owner is deleted.
        else:
            for leftover in (getattr(result, "repaired", None), getattr(result, "counted", None)):
                if leftover:
                    Path(leftover).unlink(missing_ok=True)


class Inspector(QObject):
    """Checks and repairs files on a thread pool and reports each result."""

    done = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.alive = set()
        self._next = 0
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(CHECK_THREADS)

    def _start(self, make_work):
        job = self._next
        self._next += 1
        self.alive.add(job)
        self._pool.start(_FileTask(self, job, make_work(job)))
        return job

    def submit(self, path, password=""):
        return self._start(
            lambda job: lambda: check_file(path, lambda: job not in self.alive, password=password))

    def submit_count(self, path, folder):
        return self._start(lambda job: lambda: count_pages(path, folder, lambda: job not in self.alive))

    def submit_scan_count(self, path, password):
        return self._start(lambda job: lambda: pages_to_scan(path, password, lambda: job not in self.alive))

    def submit_repair(self, path, out, password=""):
        return self._start(lambda job: lambda: repair_file(path, out, lambda: job not in self.alive, password))

    def cancel(self, job):
        self.alive.discard(job)

    def cancel_all(self):
        self.alive.clear()
        self._pool.clear()

    def wait(self, milliseconds):
        """Wait for running checks to end and return whether they all have."""
        return self._pool.waitForDone(milliseconds)


def pages_to_scan(path, password, cancelled):
    """Return the number of pages of a PDF and the set of zero-based pages without usable text."""
    import pdfplumber

    from doculoom.engine.textlayer import garbled

    without = set()
    with pdfplumber.open(path, password=password or None) as pdf:
        for index, page in enumerate(pdf.pages):
            if cancelled():
                break
            if garbled(page.extract_text() or ""):
                without.add(index)
            page.close()
        return len(pdf.pages), without


class _PreviewTask(QRunnable):
    def __init__(self, owner, path, kind, ratio, password):
        super().__init__()
        self.owner, self.path, self.kind, self.ratio, self.password = owner, path, kind, ratio, password

    def run(self):
        if self.owner.stopped:
            return
        image = render_preview(self.path, self.kind, self.ratio, self.password, lambda: self.owner.stopped)
        if image is not None and not self.owner.stopped:
            try:
                self.owner.ready.emit(self.path, image)
            except RuntimeError:
                pass  # Ignore results that arrive after the owner is deleted.


class PreviewLoader(QObject):
    """Renders hover previews on a thread pool."""

    ready = Signal(str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stopped = False
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(PREVIEW_THREADS)

    def stop(self):
        """Stop rendering previews and wait for the running ones to end."""
        self.stopped = True
        self._pool.clear()
        self._pool.waitForDone(5000)

    def request(self, path, kind, ratio, password=""):
        self._pool.start(_PreviewTask(self, path, kind, ratio, password))


class _Worker(QObject):
    """Base for long jobs that run on a background thread and report progress.

    spans gives each stage its part of one progress bar; without it, the bar fills for each stage.
    """

    progress = Signal(str, int, int, str)
    done = Signal(object)
    verb = "Compressing"
    spans = None
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self._cancel = False
        self._last = 0.0

    def request_cancel(self):
        self._cancel = True

    def is_cancelled(self):
        return self._cancel

    def report(self, stage, done, total, label):
        now = time.monotonic()
        if stage in ("copy", "compress") and done < total and now - self._last < PROGRESS_INTERVAL:
            return
        self._last = now
        self.progress.emit(stage, done, total, label)

    def cleanup(self):
        """Remove the working files of the job."""

    def run(self):
        try:
            outcome = self.work()
        except engine.Cancelled:
            self.cancelled.emit()
        except BaseException as exc:
            self.failed.emit(engine.describe_error(exc, self.out_folder(), "The job could not be completed"))
        else:
            self.done.emit(outcome)

    def out_folder(self):
        """Return the folder the job writes into."""
        return None


class MergeWorker(_Worker):
    """Merges the sources, then compresses the result when asked to."""

    def __init__(self, sources, out_path, opts, compression=None, password=""):
        super().__init__()
        self.sources, self.out_path, self.opts, self.compression = sources, Path(out_path), opts, compression
        self.password = password
        self.spans = COMPRESSED_MERGE_SPANS if compression else MERGE_SPANS
        self.staging = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

    def cleanup(self):
        self.staging.cleanup()

    def out_folder(self):
        return self.out_path.parent

    def work(self):
        if not self.compression:
            return MergeOutcome(engine.merge(
                self.sources, self.out_path, self.opts, self.report, self.is_cancelled, self.password))
        # A result that will be encrypted is merged and compressed in the temporary folder first.
        target = self.out_path
        if self.password:
            plain = Path(self.staging.name) / "plain"
            plain.mkdir(exist_ok=True)
            target = plain / self.out_path.name
        result = engine.merge(self.sources, target, self.opts, self.report, self.is_cancelled)
        outcome = MergeOutcome(result)
        name = self.out_path.name
        self.report("compress", 0, result.pages, name)
        try:
            outcome.compressed = engine.compress_output(
                target, self.compression, self.staging.name,
                lambda page: self.report("compress", page, result.pages, name), self.is_cancelled,
                lambda number, most: self.report("attempt", number, most, name),
            )
        except engine.Cancelled:
            outcome.note = "Compression was cancelled, so the merged file was saved uncompressed."
        except Exception as exc:
            outcome.note = (f"Compression failed ({engine.describe_error(exc, self.out_path.parent)}), "
                            "so the merged file was saved uncompressed.")
        if self.password:
            engine.save_output(target, self.out_path, self.password)
            if outcome.compressed:
                outcome.compressed.destination = self.out_path
        return outcome


class CompressWorker(_Worker):
    """Compresses each (key, source) pair into a folder."""

    def __init__(self, entries, out_dir, compression, password=""):
        super().__init__()
        self.entries, self.out_dir, self.compression = entries, Path(out_dir), compression
        self.password = password
        self.staging = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

    def cleanup(self):
        self.staging.cleanup()

    def out_folder(self):
        return self.out_dir

    def work(self):
        outcome = CompressOutcome(total=len(self.entries))
        for index, (key, source) in enumerate(self.entries):
            if self.is_cancelled():
                outcome.cancelled = True
                break
            original = source.origin or source.path
            name = original.name
            self.report("file", index, len(self.entries), name)
            try:
                pages = _page_count(source)
                result = engine.compress_file(
                    source, self.out_dir, self.compression, self.staging.name,
                    lambda page: self.report("compress", page, max(pages, page), name), self.is_cancelled,
                    self.password, lambda number, most: self.report("attempt", number, most, name),
                )
                outcome.items.append((key, result, ""))
            except engine.Cancelled:
                outcome.cancelled = True
                break
            except Exception as exc:
                size = original.stat().st_size if original.exists() else 0
                result = engine.CompressResult(name=name, original_size=size, status="failed")
                outcome.items.append((key, result, engine.describe_error(exc, self.out_dir)))
        return outcome


class ConvertWorker(_Worker):
    """Converts each (key, source) pair into a folder.

    Each outcome item is (key, name, files written, note, failure reason).
    """

    verb = "Converting"

    def __init__(self, entries, out_dir, target, opts, password="", dpi=150):
        super().__init__()
        self.entries, self.out_dir, self.target = entries, Path(out_dir), target
        self.opts, self.password, self.dpi = opts, password, dpi

    def out_folder(self):
        return self.out_dir

    def convert(self, source, staging, on_page):
        """Convert one source and return the files written and a note."""
        return engine.convert_file(
            source, self.out_dir, self.target, staging, self.opts, self.password, self.dpi, on_page, self.is_cancelled)

    def work(self):
        outcome = CompressOutcome(total=len(self.entries))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as staging:
            for index, (key, source) in enumerate(self.entries):
                if self.is_cancelled():
                    outcome.cancelled = True
                    break
                name = (source.origin or source.path).name
                self.report("file", index, len(self.entries), name)
                try:
                    pages = _page_count(source)
                    paths, note = self.convert(
                        source, staging, lambda page: self.report("compress", page, max(pages, page), name))
                    outcome.items.append((key, name, paths, note, ""))
                except engine.Cancelled:
                    outcome.cancelled = True
                    break
                except Exception as exc:
                    folder = self.out_dir or (source.origin or source.path).parent
                    outcome.items.append((key, name, [], "", engine.describe_error(exc, folder)))
        return outcome


class PagesWorker(ConvertWorker):
    """Applies a Pages tool operation to each (key, source) pair and writes the results into a folder."""

    verb = "Processing"

    def __init__(self, entries, out_dir, settings, password=""):
        super().__init__(entries, out_dir, settings.operation, None, password)
        self.settings = settings

    def convert(self, source, staging, on_page):
        return engine.pages_file(
            source, self.out_dir, staging, self.settings, self.password, on_page, self.is_cancelled)


class ProtectWorker(ConvertWorker):
    """Gives each (key, source) pair its new password, as a copy in a folder or, without a folder, in its place."""

    verb = "Protecting"

    def __init__(self, entries, out_dir):
        super().__init__(entries, out_dir or ".", "pdf", None)
        self.out_dir = out_dir

    def convert(self, source, staging, on_page):
        return [engine.protect_file(source, self.out_dir, self.is_cancelled)], ""
