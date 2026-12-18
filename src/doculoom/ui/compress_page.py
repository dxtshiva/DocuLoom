"""The Compress page."""
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog

from doculoom import engine
from doculoom.ui import prompts
from doculoom.ui.compression_card import CompressionCard
from doculoom.ui.merge_page import FilePage
from doculoom.ui.progress_dialog import ProgressDialog, Summary
from doculoom.ui.sections import section
from doculoom.ui.workers import CompressWorker


class CompressPage(FilePage):
    mode = "compress"
    action = "Compress"
    protect_note = "Files kept in their own format are not protected."

    def __init__(self):
        self.compression = CompressionCard("Compression", include_off=False)
        output, form = section("Output")
        self.image_output = QComboBox()
        self.image_output.addItem("Keep format", "keep")
        self.image_output.addItem("Convert to PDF", "pdf")
        form.addRow("Format", self.image_output)
        super().__init__([self.compression.frame, output])

    def start(self):
        if not self.confirm():
            return
        folder = QFileDialog.getExistingDirectory(self, "Save compressed files in", str(self.last_dir))
        if folder:
            self.last_dir = Path(folder)
            self.compress_dialog(Path(folder)).exec()

    def compress_dialog(self, out_dir):
        """Return the progress popup that compresses the listed files into out_dir."""
        compression = self.compression.settings(self.image_output.currentData())
        left_out = [f"{name}: {status}" for name, status in self.files.unusable()]
        password = self.protect.value()
        worker = CompressWorker(self.files.entries(), out_dir, compression, password)

        def summarize(outcome, dialog):
            details, saved, gained = list(left_out), 0, 0
            for key, result, reason in outcome.items:
                details.extend(f"{result.name}: {note}" for note in result.notes)
                if result.status == "missed":
                    if prompts.ask_keep(dialog, result.name, result.size, compression.target_bytes):
                        try:
                            engine.keep(result, password)
                        except OSError:
                            result.status, reason = "failed", "Could not save the file"
                    else:
                        result.status = "discarded"
                if result.status == "saved":
                    saved += 1
                    gained += max(result.original_size - result.size, 0)
                    self.files.set_outcome(key, "Saved", "ok", result.size)
                    if password and result.destination.suffix.lower() != ".pdf":
                        details.append(f"{result.name}: saved without a password")
                    continue
                status, level = {
                    "unchanged": ("Already optimised", "info"),
                    "discarded": ("Discarded", "warn"),
                }.get(result.status, (reason, "error"))
                self.files.set_outcome(key, status, level)
                details.append(f"{result.name}: {status}")
            message = "No files were saved."
            if saved:
                smaller = f", {prompts.format_size(gained)} smaller" if gained else ""
                message = f"Saved {saved} of {len(outcome.items)} file(s) in {out_dir.name}{smaller}."
            title = "Compression cancelled" if outcome.cancelled else "Compression complete" if saved else "Nothing was saved"
            if outcome.cancelled:
                message += f" {outcome.total - len(outcome.items)} file(s) were not processed."
            return Summary(title, message, details, reveal=out_dir if saved else None)

        return ProgressDialog(self, worker, summarize, "Compression")
