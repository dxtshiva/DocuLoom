"""The Convert page."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QMenu, QSpinBox, QToolButton

from doculoom.ui.compression_card import DPI_RANGE
from doculoom.ui.merge_page import FilePage
from doculoom.ui.options_panel import MergeOptions
from doculoom.ui.progress_dialog import ProgressDialog, Summary
from doculoom.ui.sections import section
from doculoom.ui.workers import ConvertWorker

FORMATS = (
    ("PDF", "pdf"), ("JPG image", "jpg"), ("PNG image", "png"), ("TIFF image", "tiff"), ("BMP image", "bmp"),
    ("Word (.docx)", "docx"), ("Word 97-2003 (.doc)", "doc"), ("Rich text (.rtf)", "rtf"),
    ("Excel (.xlsx)", "xlsx"), ("Excel 97-2003 (.xls)", "xls"), ("CSV", "csv"),
    ("PowerPoint (.pptx)", "pptx"), ("PowerPoint 97-2003 (.ppt)", "ppt"), ("Text (.txt)", "txt"),
)
PAGE_IMAGE_FORMATS = ("jpg", "png", "tiff")
DEFAULT_DPI = 150
OCR_LANGUAGES = (("English", "eng"), ("Hindi", "hin"))


class ConvertPage(FilePage):
    mode = "convert"
    action = "Convert"
    protect_note = "Only PDF results are protected."

    def __init__(self):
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
        self.files.set_target(target)

    def _languages_changed(self):
        chosen = [action.text() for action in self.languages if action.isChecked()]
        self.language.setText(", ".join(chosen) or "Automatic")

    def options(self):
        """Return the output settings chosen on this page."""
        chosen = sorted((action.data() for action in self.languages if action.isChecked()), key="eng".__eq__)
        codes = "+".join(chosen)
        return replace(self.settings.options(), ocr_languages=codes, ocr_force=self.force_ocr.isChecked())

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
        worker = ConvertWorker(
            self.files.entries(), out_dir, self.format.currentData(), self.options(), self.protect.value(),
            self.dpi.value(),
        )

        def summarize(outcome, dialog):
            details, converted, written = list(left_out), 0, 0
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
