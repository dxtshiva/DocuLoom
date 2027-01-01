"""Progress popup that turns into the result."""
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QThread, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from doculoom import engine

PROGRESS_PAGE, RESULT_PAGE = 0, 1
DIALOG_WIDTH = 480
DIALOG_WIDTH_WITH_ACTIONS = 620
BAR_STEPS = 1000


@dataclass
class Summary:
    title: str
    message: str
    details: list = field(default_factory=list)
    open_path: Path | None = None
    reveal: Path | None = None
    actions: list = field(default_factory=list)


def _label(text="", name=None, wrap=False):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def reveal_in_explorer(path):
    """Open a folder, or select a file in its folder."""
    path = Path(path)
    if path.is_dir():
        os.startfile(path)
    else:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])


class ProgressDialog(QDialog):
    """Runs a worker on a thread and shows the summary that summarize(outcome, dialog) returns.

    Each action of a summary is a (label, callback) pair shown as a button; callback(dialog, button) runs on a click.
    """

    def __init__(self, parent, worker, summarize, title):
        super().__init__(parent)
        self.summarize = summarize
        self.summary = None
        self.failure_details = []
        self.running = False
        self._job = "Compressing"
        self._attempt = self._attempts = 0
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(DIALOG_WIDTH)

        self.stage = _label("Preparing", "heading")
        self.detail = _label("", "muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.counter = _label("")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.cancel_button)
        progress = QWidget()
        layout = QVBoxLayout(progress)
        layout.setSpacing(10)
        for widget in (self.stage, self.detail, self.bar, self.counter):
            layout.addWidget(widget)
        layout.addSpacing(8)
        layout.addLayout(buttons)

        self.title = _label("", "heading")
        self.message = _label("", wrap=True)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(110)
        self.open_button = QPushButton("Open")
        self.folder_button = QPushButton("Show in folder")
        self.close_button = QPushButton("Close")
        self.close_button.setObjectName("primary")
        self.open_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.summary.open_path)))
        )
        self.folder_button.clicked.connect(lambda: reveal_in_explorer(self.summary.reveal))
        self.close_button.clicked.connect(self.accept)
        self.actions = actions = QHBoxLayout()
        actions.addStretch()
        for button in (self.open_button, self.folder_button, self.close_button):
            actions.addWidget(button)
        result = QWidget()
        layout = QVBoxLayout(result)
        layout.setSpacing(10)
        for widget in (self.title, self.message, self.details):
            layout.addWidget(widget)
        layout.addSpacing(8)
        layout.addLayout(actions)

        self.pages = QStackedWidget()
        self.pages.addWidget(progress)
        self.pages.addWidget(result)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 20)
        outer.addWidget(self.pages)

        self.thread = QThread(self)
        self.worker = worker
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.cancelled.connect(self._on_cancelled)

    def start(self):
        self.running = True
        self.thread.start()

    def exec(self):
        self.start()
        try:
            return super().exec()
        finally:
            self.deleteLater()

    def reject(self):
        if self.running:
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText("Cancelling…")
            self.worker.request_cancel()
        else:
            super().reject()

    def _stop_thread(self):
        self.running = False
        self.thread.quit()
        self.thread.wait()

    def _set_bar(self, stage, done, total):
        """Show how much of a stage is done, within its part of the bar when the worker has spans."""
        total = max(total, 1)
        if self.worker.spans:
            start, end = self.worker.spans[stage]
            share = done / total
            if self._attempt:
                share = (self._attempt - 1 + share) / self._attempts
            done, total = round(BAR_STEPS * (start + share * (end - start))), BAR_STEPS
        self.bar.setRange(0, total)
        self.bar.setValue(done)

    def _show_job(self):
        self.stage.setText(f"{self._job}, attempt {self._attempt}" if self._attempt else self._job)

    def _on_progress(self, stage, done, total, label):
        self.detail.setText(label)
        if stage in ("read", "convert"):
            self.stage.setText("Reading files" if stage == "read" else "Converting files")
            self._set_bar(stage, done, total)
            self.counter.setText(f"File {min(done + 1, total)} of {total}" if done < total else "Preparing pages")
        elif stage == "file":
            self._job, self._attempt = f"{self.worker.verb} file {done + 1} of {total}", 0
            self._show_job()
            self.bar.setRange(0, 0)
            self.counter.setText("Working")
        elif stage == "attempt":
            self._attempt, self._attempts = done, total
            self._show_job()
        elif stage in ("copy", "compress"):
            if stage == "copy":
                self.stage.setText("Merging pages")
            else:
                self._show_job()
            self._set_bar(stage, done, total)
            self.counter.setText(f"{self.bar.value() * 100 // self.bar.maximum()}% – page {done} of {total}")
        else:
            self.stage.setText("Saving")
            self._set_bar(stage, 0, total)
            self.counter.setText("Writing the PDF")

    def _show(self, summary):
        self.summary = summary
        self.title.setText(summary.title)
        self.message.setText(summary.message)
        self.details.setVisible(bool(summary.details))
        self.details.setPlainText("\n".join(summary.details))
        self.open_button.setVisible(summary.open_path is not None)
        self.folder_button.setVisible(summary.reveal is not None)
        if summary.actions:
            self.setMinimumWidth(DIALOG_WIDTH_WITH_ACTIONS)
        for place, (label, callback) in enumerate(summary.actions, 1):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, run=callback, pressed=button: run(self, pressed))
            self.actions.insertWidget(place, button)
        self.pages.setCurrentIndex(RESULT_PAGE)

    def _on_done(self, outcome):
        self._stop_thread()
        try:
            try:
                summary = self.summarize(outcome, self)
            except Exception as exc:
                summary = Summary(f"{self.windowTitle()} failed",
                                  engine.describe_error(exc, self.worker.out_folder(), "The result could not be shown"))
            self._show(summary)
        finally:
            self.worker.cleanup()

    def _on_failed(self, message):
        self._stop_thread()
        self.worker.cleanup()
        message, *reasons = message.split("\n")
        self._show(Summary(f"{self.windowTitle()} failed", message, self.failure_details + reasons))

    def _on_cancelled(self):
        self._stop_thread()
        self.worker.cleanup()
        super().reject()
