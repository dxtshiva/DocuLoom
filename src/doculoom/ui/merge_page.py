"""The Merge page."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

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
    """A file list with a settings panel, a status note, and one main action.

    protect_note is the note in the Protect output card; a page without that card sets it to None.
    """

    mode = "merge"
    action = "Merge"
    protect_note = ""
    accepted = engine.SUPPORTED_EXT

    def __init__(self, cards, buttons=()):
        super().__init__()
        self.last_dir = Path.home()
        self.files = FileList(self.mode)

        actions = [("Add files", self.choose_files), ("Remove", self.files.remove_selected), ("Clear", self.files.clear)]
        if "pages" in self.files.tree.keys:
            actions.append(("Pages…", self.choose_pages))
        left = QVBoxLayout()
        left.setSpacing(12)
        bar = toolbar(actions + [(label, callback) for label, callback in buttons])
        left.addLayout(bar)
        left.addWidget(self.files, 1)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addLayout(left, 1)
        if self.protect_note is not None:
            self.protect = ProtectCard(self.protect_note)
            cards = [*cards, self.protect.frame]
        side = side_panel(cards)
        top.addWidget(side)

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

        toolbar_buttons = [bar.itemAt(i).widget() for i in range(bar.count()) if bar.itemAt(i).widget()]
        inside = [w for w in side.widget().findChildren(QWidget) if w.focusPolicy() & Qt.FocusPolicy.TabFocus]
        order = [*toolbar_buttons, self.files.tree, *inside, self.action_button]
        for before, after in zip(order, order[1:]):
            QWidget.setTabOrder(before, after)

        self.files.state_changed.connect(self.refresh_state)
        self.refresh_state()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focus = QApplication.focusWidget()
            if isinstance(focus, QPushButton):
                focus.click()
            elif (focus is None or focus is self.files.tree) and self.action_button.isEnabled():
                self.action_button.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def refresh_state(self):
        count, pending = self.files.count(), self.files.pending()
        usable = len(self.files.entries())
        if pending:
            self.note.setText(f"Checking {pending} file{'s' if pending != 1 else ''}…")
        elif count:
            self.note.setText(f"{self.ready(usable)} of {count} file{'s' if count != 1 else ''} ready")
        else:
            self.note.setText("Add files to get started")
        self.action_button.setEnabled(usable > 0 and pending == 0)

    def ready(self, usable):
        """Return how many of the files that can be processed are ready for it."""
        return usable

    def choose_files(self):
        patterns = " ".join(f"*{ext}" for ext in sorted(self.accepted))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", str(self.last_dir), f"Supported files ({patterns})")
        if paths:
            self.last_dir = Path(paths[0]).parent
            self.files.add_files(paths)

    def choose_pages(self):
        if not self.files.choose_pages():
            prompts.warn(self, "Pages", "Select a file that has pages to choose from.")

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
        out_path = self.output_path(name)
        if out_path is None:
            return
        self.last_dir = out_path.parent
        self.merge_dialog(out_path, compression).exec()

    def output_path(self, name):
        """Return the file to write for the name typed in the save dialog, or None when the user backs out.

        A name that does not end in .pdf gets .pdf added; the save dialog has not asked about that name.
        """
        if not name:
            return None
        path = Path(name)
        if path.suffix.lower() != ".pdf":
            path = path.with_name(path.name + ".pdf")
            if path.exists() and not prompts.ask_replace(self, path, f"{path.name} already exists."):
                return None
        origins = {(source.origin or source.path).resolve(): (source.origin or source.path).name
                   for source in self.files.sources()}
        if path.resolve() in origins and not prompts.ask_replace(
                self, path, f"{origins[path.resolve()]} is one of the files being merged. Merging into it replaces it."):
            return None
        return path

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
            return Summary("Merge complete", message, details, open_path=out_path, reveal=out_path)

        dialog = ProgressDialog(self, worker, summarize, "Merge")
        dialog.failure_details = left_out
        return dialog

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

