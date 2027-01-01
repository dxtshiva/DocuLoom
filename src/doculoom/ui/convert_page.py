"""The Convert page."""
from dataclasses import replace
import time
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QLineEdit, QMenu, QSpinBox, QToolButton

from doculoom import engine
from doculoom.engine.pages import listed_pages
from doculoom.engine.unfinished import kept_pages
from doculoom.ui import prompts
from doculoom.ui.compression_card import DPI_RANGE
from doculoom.ui.merge_page import FilePage
from doculoom.ui.options_panel import MergeOptions
from doculoom.ui.progress_dialog import ProgressDialog, Summary
from doculoom.ui.sections import section
from doculoom.ui.workers import ConvertWorker, Inspector

FORMATS = (
    ("PDF", "pdf"), ("JPG image", "jpg"), ("PNG image", "png"), ("TIFF image", "tiff"), ("BMP image", "bmp"),
    ("Word (.docx)", "docx"), ("Word 97-2003 (.doc)", "doc"), ("Rich text (.rtf)", "rtf"),
    ("Excel (.xlsx)", "xlsx"), ("Excel 97-2003 (.xls)", "xls"), ("CSV", "csv"),
    ("PowerPoint (.pptx)", "pptx"), ("PowerPoint 97-2003 (.ppt)", "ppt"), ("Text (.txt)", "txt"),
)
PAGE_IMAGE_FORMATS = ("jpg", "png", "tiff")
DEFAULT_DPI = 150
OCR_LANGUAGES = (("English", "eng"), ("Hindi", "hin"))
USUAL_SCAN_SECONDS = 15.0
SCAN_SECONDS = "scan_seconds"


def time_text(seconds):
    """Return a length of time in words, rounded up."""
    if seconds < 60:
        return "less than a minute"
    minutes = -int(-seconds // 60)
    hours, rest = divmod(minutes, 60)
    parts = [f"{count} {unit}{'s' if count != 1 else ''}" for count, unit in ((hours, "hour"), (rest, "minute")) if count]
    return "about " + " ".join(parts)


class ConvertPage(FilePage):
    mode = "convert"
    action = "Convert"
    protect_note = "Only PDF results are protected."

    def __init__(self):
        self.store = QSettings("DocuLoom", "DocuLoom")
        self.counter = Inspector()
        self.counter.done.connect(self._counted)
        self._counts, self._counting = {}, {}
        self._going_on = False
        output, self._output_form = section("Output")
        self.format = QComboBox()
        self.format.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.format.setMinimumContentsLength(10)
        for label, value in FORMATS:
            self.format.addItem(label, value)
        self.dpi = QSpinBox()
        self.dpi.setRange(*DPI_RANGE)
        self.dpi.setSuffix(" DPI")
        self.dpi.setValue(DEFAULT_DPI)
        self._output_form.addRow("Format", self.format)
        self._output_form.addRow("Resolution", self.dpi)
        self.language = QToolButton()
        self.language.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.language)
        self.languages = []
        for label, code in OCR_LANGUAGES:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setData(code)
            action.toggled.connect(self._languages_changed)
            self.languages.append(action)
        self.language.setMenu(menu)
        self.force_ocr = QCheckBox("Scan every page")
        self.force_ocr.setToolTip("Read each PDF page from its picture, even when the PDF already holds text")
        self._output_form.addRow("Language", self.language)
        self._output_form.addRow("", self.force_ocr)
        self.ocr_pages = QLineEdit()
        self.ocr_pages.setPlaceholderText("Pages, such as 2-5")
        self.ocr_pages.setToolTip("Pages to read from their picture even when they hold text. The other pages stay automatic")
        self.force_ocr.toggled.connect(self.ocr_pages.setDisabled)
        self._output_form.addRow("Always scan", self.ocr_pages)
        self.force_ocr.toggled.connect(lambda: self.refresh_state())
        self.ocr_pages.textChanged.connect(lambda: self.refresh_state())
        self._languages_changed()
        self.settings = MergeOptions()
        self.page_cards = self.settings.cards[:2]
        super().__init__([output, *self.page_cards])
        self.format.currentIndexChanged.connect(self._format_changed)
        self._format_changed()

    def _format_changed(self):
        target = self.format.currentData()
        for card in self.page_cards:
            card.setVisible(target == "pdf")
        self.protect.frame.setEnabled(target == "pdf")
        self._output_form.setRowVisible(self.dpi, target in PAGE_IMAGE_FORMATS)
        self._output_form.setRowVisible(self.language, target == "docx")
        self._output_form.setRowVisible(self.force_ocr, target == "docx")
        self._output_form.setRowVisible(self.ocr_pages, target == "docx")
        self.files.set_target(target)

    def refresh_state(self):
        super().refresh_state()
        estimate = self.estimate() if self.format.currentData() == "docx" and self.action_button.isEnabled() else ""
        if estimate:
            self.note.setText(f"{self.note.text()} · {estimate}")

    def _counted(self, job, result):
        key = self._counting.pop(job, None)
        self._counts[key] = result if isinstance(result, tuple) else (0, set())
        self.refresh_state()

    def pages_to_scan(self):
        """Return how many pages of the listed files text recognition will read, or None while that is being counted."""
        options, pages = self.options(), 0
        for _, source in self.files.entries():
            path = Path(source.path)
            if engine.classify(path) != "pdf":
                continue
            key = str(path), path.stat().st_mtime_ns if path.exists() else 0, source.password
            if key not in self._counts:
                self._counts[key] = None
                self._counting[self.counter.submit_scan_count(path, source.password)] = key
            if self._counts[key] is None:
                pages = None
            elif pages is not None:
                total, without = self._counts[key]
                try:
                    chosen, listed = engine.parse_pages(source.pages, total), listed_pages(options.ocr_pages, total)
                except ValueError:
                    continue
                pages += sum(options.ocr_force or page in without or page in listed for page in chosen)
        return pages

    def estimate(self):
        """Return the pages to scan and the time they are likely to take, as text."""
        pages = self.pages_to_scan()
        if pages is None:
            return "working out the time…"
        seconds = pages * float(self.store.value(SCAN_SECONDS, USUAL_SCAN_SECONDS))
        return f"{pages} page{'s' if pages != 1 else ''} to scan, {time_text(seconds)}" if pages else ""

    def _languages_changed(self):
        chosen = [action.text() for action in self.languages if action.isChecked()]
        self.language.setText(", ".join(chosen) or "Automatic")

    def options(self):
        """Return the output settings chosen on this page."""
        chosen = sorted((action.data() for action in self.languages if action.isChecked()), key="eng".__eq__)
        codes = "+".join(chosen)
        listed = self.ocr_pages.text().strip() if self.ocr_pages.isEnabled() else ""
        return replace(self.settings.options(), ocr_languages=codes, ocr_force=self.force_ocr.isChecked(), ocr_pages=listed)

    def confirm(self):
        if self.format.currentData() == "docx":
            try:
                listed_pages(self.options().ocr_pages, 1)
            except ValueError as exc:
                prompts.warn(self, "Always scan", str(exc))
                return False
        return super().confirm() and self._go_on_or_start_over()

    def _go_on_or_start_over(self):
        """Ask about conversions of these files that were stopped, and return whether to continue."""
        self._going_on = False
        if self.format.currentData() != "docx":
            return True
        sources = [source for _, source in self.files.entries() if engine.classify(Path(source.path)) == "pdf"]
        stopped = [((source.origin or source.path).name, kept) for source in sources
                   if (kept := kept_pages(source, self.options())) and kept.numbers()]
        if not stopped:
            return True
        go_on = prompts.ask_continue(self, [(name, len(kept.numbers())) for name, kept in stopped])
        if go_on is False:
            for _, kept in stopped:
                kept.clear()
        self._going_on = bool(go_on)
        return go_on is not None

    def start(self):
        if not self.confirm():
            return
        folder = QFileDialog.getExistingDirectory(self, "Save converted files in", str(self.last_dir))
        if folder:
            self.last_dir = Path(folder)
            self.convert_dialog(Path(folder)).exec()

    def convert_dialog(self, out_dir):
        """Return the progress popup that converts the listed files into out_dir."""
        left_out = [f"{name}: {status}" for name, status in self.files.unusable()]
        pages = self.pages_to_scan() if self.format.currentData() == "docx" else 0
        started = time.monotonic()
        worker = ConvertWorker(
            self.files.entries(), out_dir, self.format.currentData(), self.options(), self.protect.value(),
            self.dpi.value(),
        )

        def summarize(outcome, dialog):
            details, converted, written = list(left_out), 0, 0
            if pages and not self._going_on and not outcome.cancelled and not any(item[-1] for item in outcome.items):
                self.store.setValue(SCAN_SECONDS, (time.monotonic() - started) / pages)
            for key, name, paths, note, reason in outcome.items:
                if reason:
                    self.files.set_outcome(key, reason, "error")
                    details.append(f"{name}: {reason}")
                    continue
                converted += 1
                written += len(paths)
                self.files.set_outcome(key, "Saved", "ok")
                if note:
                    details.append(f"{name}: {note}")
            message = "No files were converted."
            if converted:
                message = f"Converted {converted} of {len(outcome.items)} file(s) into {written} file(s) in {out_dir.name}."
            title = "Conversion cancelled" if outcome.cancelled else "Conversion complete" if converted else "Nothing was converted"
            if outcome.cancelled:
                message += f" {outcome.total - len(outcome.items)} file(s) were not processed."
            return Summary(title, message, details, reveal=out_dir if converted else None)

        return ProgressDialog(self, worker, summarize, "Conversion")
