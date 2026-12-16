"""The Merge page."""
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from doculoom import engine
from doculoom.ui import prompts
from doculoom.ui.file_list import FileList
from doculoom.ui.options_panel import MergeOptions
from doculoom.ui.progress_dialog import ProgressDialog, Summary
from doculoom.ui.protect_card import ProtectCard
from doculoom.ui.sections import side_panel
from doculoom.ui.workers import MergeWorker


def toolbar(actions):
    """Return a row of buttons from (label, callback) pairs."""
    row = QHBoxLayout()
    row.setSpacing(8)
    for label, callback in actions:
        button = QPushButton(label)
        button.clicked.connect(callback)
        row.addWidget(button)
    row.addStretch()
    return row


class FilePage(QWidget):
    """A file list with a settings panel, a status note, and one main action."""

    mode = "merge"
    action = "Merge"
    protect_note = ""

    def __init__(self, cards, buttons=()):
        super().__init__()
        self.last_dir = Path.home()
        self.files = FileList(self.mode)

        actions = [("Add files", self.choose_files), ("Remove", self.files.remove_selected), ("Clear", self.files.clear)]
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addLayout(toolbar(actions + [(label, callback) for label, callback in buttons]))
        left.addWidget(self.files, 1)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addLayout(left, 1)
        self.protect = ProtectCard(self.protect_note)
        top.addWidget(side_panel([*cards, self.protect.frame]))

        self.note = QLabel()
        self.note.setObjectName("muted")
        self.action_button = QPushButton(self.action)
        self.action_button.setObjectName("primary")
        self.action_button.clicked.connect(self.start)
        bottom = QHBoxLayout()
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.action_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(14)
        layout.addLayout(top, 1)
        layout.addLayout(bottom)

        self.files.state_changed.connect(self.refresh_state)
        self.refresh_state()

    def refresh_state(self):
        count, pending = self.files.count(), self.files.pending()
        ready = len(self.files.entries())
        if pending:
            self.note.setText(f"Checking {pending} file{'s' if pending != 1 else ''}…")
        elif count:
            self.note.setText(f"{ready} of {count} file{'s' if count != 1 else ''} ready")
        else:
            self.note.setText("Add files to get started")
        self.action_button.setEnabled(ready > 0 and pending == 0)

    def choose_files(self):
        patterns = " ".join(f"*{ext}" for ext in sorted(engine.SUPPORTED_EXT))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", str(self.last_dir), f"Supported files ({patterns})")
        if paths:
            self.last_dir = Path(paths[0]).parent
            self.files.add_files(paths)

    def confirm(self):
        problem = self.protect.problem()
        if problem:
            prompts.warn(self, "Protect output", problem)
            return False
        signed, restricted = self.files.risks()
        return prompts.confirm_risks(self, signed, restricted)


class MergePage(FilePage):
    def __init__(self):
        self.settings = MergeOptions()
        super().__init__(
            self.settings.cards,
            [("Up", lambda: self.files.move_selected(-1)), ("Down", lambda: self.files.move_selected(1))],
        )

    def start(self):
        compression = self.settings.compression.settings()
        if not self.confirm():
            return
        name, _ = QFileDialog.getSaveFileName(self, "Save merged PDF", str(self.last_dir / "merged.pdf"), "PDF (*.pdf)")
        if not name:
            return
        out_path = Path(name)
        if out_path.suffix.lower() != ".pdf":
            out_path = out_path.with_suffix(".pdf")
        self.last_dir = out_path.parent
        self.merge_dialog(out_path, compression).exec()

    def merge_dialog(self, out_path, compression):
        """Return the progress popup that merges the listed files into out_path."""
        left_out = [f"{name}: {status}" for name, status in self.files.unusable()]
        password = self.protect.value()
        worker = MergeWorker(self.files.sources(), out_path, self.settings.options(), compression, password)

        def summarize(outcome, dialog):
            result = outcome.result
            details = left_out + [f"{name}: {reason}" for name, reason in result.skipped]
            message = f"Merged {result.pages} pages into {out_path.name}."
            compressed = outcome.compressed
            if compressed:
                message += " " + self._compression_message(compressed, compression.target_bytes, dialog, password)
            elif outcome.note:
                message += " " + outcome.note
            if details:
                message += f" {len(details)} file(s) were skipped:"
            worker.staging.cleanup()
            return Summary("Merge complete", message, details, open_path=out_path, reveal=out_path)

        return ProgressDialog(self, worker, summarize, "Merge")

    def _compression_message(self, compressed, target, dialog, password):
        before = prompts.format_size(compressed.original_size)
        if compressed.status == "missed":
            if not prompts.ask_keep(dialog, compressed.name, compressed.size, target, "Keep uncompressed"):
                return f"The uncompressed file ({before}) was kept."
            try:
                engine.replace_output(compressed, password)
            except OSError:
                return f"The smaller file could not be saved, so the uncompressed file ({before}) was kept."
        if compressed.status == "unchanged":
            return "Compression would not make it smaller, so it was left as it is."
        return f"Compressed from {before} to {prompts.format_size(compressed.size)}."

