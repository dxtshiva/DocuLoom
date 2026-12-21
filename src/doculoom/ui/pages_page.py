"""The Pages page."""
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog, QLabel, QLineEdit, QSpinBox

from doculoom import engine
from doculoom.ui import prompts
from doculoom.ui.merge_page import FilePage
from doculoom.ui.progress_dialog import ProgressDialog, Summary
from doculoom.ui.sections import section
from doculoom.ui.workers import PagesWorker

SPLIT_MODES = (("Every page", "every"), ("Every N pages", "count"), ("Typed ranges", "ranges"))
ANGLES = (("90° right", 90), ("180°", 180), ("90° left", 270))
SENSITIVITIES = ("Strict", "Normal", "Loose")
PAPERS = ("A4", "Letter")
PAGES_COLUMN_HELP = {
    "extract": "Pages column: the pages to keep. Required.",
    "delete": "Pages column: the pages to remove. Required.",
    "split": "Pages column: the pages to split. Empty means every page.",
    "rotate": "Pages column: the pages to rotate. Empty means every page.",
    "reorder": "Pages column: the new order, such as 3,1,2. Pages not typed follow in their old order. Required.",
    "reverse": "Pages column: the pages to put in reverse order among themselves. Empty means every page.",
    "blanks": "Pages column: the pages to check. Empty means every page.",
    "insert": "Pages column: the pages to insert after, or end. Required.",
    "resize": "Pages column: the pages to resize. Empty means every page.",
    "twoup": "Pages column: the pages to place, in the order typed. Empty means every page. "
             "Bookmarks, links, and notes are not kept, and form fields become fixed text.",
}
RANGES_HELP = "Typed ranges are used, so leave the Pages column empty."
ROWS_FOR = {
    "split": ("split_mode", "split_every", "split_ranges"), "rotate": ("angle",), "blanks": ("sensitivity",),
    "insert": ("blanks",), "resize": ("paper",), "twoup": ("paper",),
}


class PagesPage(FilePage):
    mode = "pages"
    action = "Pages"
    protect_note = "Every file written is protected."
    accepted = {".pdf"}

    def __init__(self):
        card, self._form = section("Operation")
        self.operation = QComboBox()
        for key, label in engine.OPERATIONS.items():
            self.operation.addItem(label, key)
        self.split_mode = QComboBox()
        for label, value in SPLIT_MODES:
            self.split_mode.addItem(label, value)
        self.split_every = QSpinBox()
        self.split_every.setRange(1, 1000)
        self.split_every.setValue(2)
        self.split_every.setSuffix(" pages")
        self.split_ranges = QLineEdit()
        self.split_ranges.setPlaceholderText("1-3,4-9")
        self.split_ranges.setToolTip("Each range becomes its own file, using the page numbers of the original")
        self.angle = QComboBox()
        for label, value in ANGLES:
            self.angle.addItem(label, value)
        self.sensitivity = QComboBox()
        self.sensitivity.addItems(SENSITIVITIES)
        self.sensitivity.setCurrentText("Normal")
        self.sensitivity.setToolTip("Strict keeps a page with any mark, Normal ignores scanner speckle, "
                                    "Loose also ignores a page number or a few words")
        self.blanks = QSpinBox()
        self.blanks.setRange(1, 20)
        self.blanks.setSuffix(" per place")
        self.paper = QComboBox()
        self.paper.addItems(PAPERS)
        self.rows = {
            "operation": self.operation, "split_mode": self.split_mode, "split_every": self.split_every,
            "split_ranges": self.split_ranges, "angle": self.angle, "sensitivity": self.sensitivity,
            "blanks": self.blanks, "paper": self.paper,
        }
        labels = {"operation": "Operation", "split_mode": "Split", "split_every": "Size", "split_ranges": "Ranges",
                  "angle": "Turn", "sensitivity": "Blank", "blanks": "Add", "paper": "Paper"}
        for key, widget in self.rows.items():
            self._form.addRow(labels[key], widget)
        self.help = QLabel()
        self.help.setObjectName("muted")
        self.help.setWordWrap(True)
        self._form.addRow(self.help)
        super().__init__([card])
        for widget in (self.operation, self.split_mode):
            widget.currentIndexChanged.connect(self._operation_changed)
        self.files.range_check = lambda spec, total: engine.spec_problem(self.settings(), spec, total)
        self._operation_changed()

    def _operation_changed(self):
        key = self.operation.currentData()
        shown = set(ROWS_FOR.get(key, ()))
        mode = self.split_mode.currentData()
        if mode != "count":
            shown.discard("split_every")
        if mode != "ranges":
            shown.discard("split_ranges")
        for name, widget in self.rows.items():
            if name != "operation":
                self._form.setRowVisible(widget, name in shown)
        self.help.setText(RANGES_HELP if key == "split" and self.split_mode.currentData() == "ranges"
                          else PAGES_COLUMN_HELP[key])
        self.files.set_target(key)

    def settings(self):
        """Return the operation and settings chosen on this page."""
        return engine.PageSettings(
            self.operation.currentData(), self.split_mode.currentData(), self.split_every.value(),
            self.split_ranges.text(), self.angle.currentData(), self.sensitivity.currentText(), self.blanks.value(),
            self.paper.currentText(),
        )

    def confirm(self):
        settings = self.settings()
        if settings.operation == "split" and settings.split_mode == "ranges" and not settings.split_ranges.strip():
            prompts.warn(self, "Split", "Type the ranges to split at, such as 1-3,4-9.")
            return False
        if not super().confirm():
            return False
        if settings.operation == "twoup":
            forms = self.files.names_with("form")
            if forms and not prompts.confirm_flatten(self, forms):
                return False
        return True

    def start(self):
        if not self.confirm():
            return
        folder = QFileDialog.getExistingDirectory(self, "Save the results in", str(self.last_dir))
        if folder:
            self.last_dir = Path(folder)
            self.pages_dialog(Path(folder)).exec()

    def pages_dialog(self, out_dir):
        """Return the progress popup that applies the operation to the listed files and writes into out_dir."""
        left_out = [f"{name}: {status}" for name, status in self.files.unusable()]
        settings = self.settings()
        worker = PagesWorker(self.files.entries(), out_dir, settings, self.protect.value())

        def summarize(outcome, dialog):
            details, done, written = list(left_out), 0, 0
            for key, name, paths, note, reason in outcome.items:
                if reason:
                    self.files.set_outcome(key, reason, "error")
                    details.append(f"{name}: {reason}")
                    continue
                if not paths:
                    self.files.set_outcome(key, "Nothing to change", "info")
                    details.append(f"{name}: {note}")
                    continue
                done += 1
                written += len(paths)
                self.files.set_outcome(key, "Saved", "ok")
                if note:
                    details.append(f"{name}: {note}")
            message = "No files were written."
            if done:
                message = f"Processed {done} of {len(outcome.items)} file(s) and wrote {written} file(s) in {out_dir.name}."
            title = "Cancelled" if outcome.cancelled else "Pages complete" if done else "Nothing was written"
            if outcome.cancelled:
                message += f" {outcome.total - len(outcome.items)} file(s) were not processed."
            return Summary(title, message, details, reveal=out_dir if done else None)

        return ProgressDialog(self, worker, summarize, "Pages")
