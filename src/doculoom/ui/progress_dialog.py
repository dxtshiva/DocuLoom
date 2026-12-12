"""Merge progress popup that turns into the result."""
import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from doculoom.ui.workers import MergeWorker

PROGRESS_PAGE, RESULT_PAGE = 0, 1
DIALOG_WIDTH = 480


def _label(text="", name=None, wrap=False):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


class ProgressDialog(QDialog):
    def __init__(self, parent, sources, out_path, opts):
        super().__init__(parent)
        self.out_path = Path(out_path)
        self.running = False
        self.setWindowTitle("Merge")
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
        self.open_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.out_path))))
        self.folder_button.clicked.connect(
            lambda: subprocess.Popen(["explorer", "/select,", os.path.normpath(self.out_path)])
        )
        self.close_button.clicked.connect(self.accept)
        actions = QHBoxLayout()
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
        self.worker = MergeWorker(sources, out_path, opts)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.cancelled.connect(self._on_cancelled)

    def exec(self):
        self.running = True
        self.thread.start()
        return super().exec()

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

    def _on_progress(self, stage, done, total, label):
        self.detail.setText(label)
        if stage == "convert":
            self.stage.setText("Converting files")
            self.bar.setRange(0, max(total, 1))
            self.bar.setValue(done)
            self.counter.setText(f"File {min(done + 1, total)} of {total}" if done < total else "Preparing pages")
        elif stage == "copy":
            self.stage.setText("Merging pages")
            self.bar.setRange(0, max(total, 1))
            self.bar.setValue(done)
            self.counter.setText(f"{done * 100 // max(total, 1)}% – page {done} of {total}")
        else:
            self.stage.setText("Saving")
            self.bar.setRange(0, 0)
            self.counter.setText("Writing the PDF")

    def _show_result(self, title, message, skipped=(), success=False):
        self._stop_thread()
        self.title.setText(title)
        self.message.setText(message)
        self.details.setVisible(bool(skipped))
        self.details.setPlainText("\n".join(f"{name}: {reason}" for name, reason in skipped))
        self.open_button.setVisible(success)
        self.folder_button.setVisible(success)
        self.pages.setCurrentIndex(RESULT_PAGE)

    def _on_done(self, result):
        message = f"Merged {result.pages} pages into {self.out_path.name}."
        if result.skipped:
            message += f" {len(result.skipped)} file(s) were skipped:"
        self._show_result("Merge complete", message, result.skipped, success=True)

    def _on_failed(self, message):
        self._show_result("Merge failed", message)

    def _on_cancelled(self):
        self._stop_thread()
        super().reject()
