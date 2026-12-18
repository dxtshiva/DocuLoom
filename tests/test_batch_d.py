"""Regression tests for the findings of the second interface pass."""
import os
import stat
from pathlib import Path

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QLineEdit

from doculoom import engine
from doculoom.engine import kinds, protect
from doculoom.ui import prompts, workers
from doculoom.ui.file_list import FileList
from doculoom.ui.merge_page import MergePage
from doculoom.ui.progress_dialog import RESULT_PAGE, ProgressDialog
from test_gui import add_and_wait, make_pdf, row, wait_until
from test_batch_a import make_dialog


def test_a_source_in_the_output_folder_is_not_blamed_on_the_folder(tmp_path):
    describe = kinds.describe_error
    assert describe(FileNotFoundError(2, "x", str(tmp_path / "a.pdf")), tmp_path) == "File not found"
    assert describe(PermissionError(13, "x", str(tmp_path / "a.pdf")), tmp_path) == "File is locked or access is denied"
    part = str(tmp_path / ".doculoom-ab.part")
    assert describe(PermissionError(13, "x", part), tmp_path) == f"Cannot write to the output folder {tmp_path.name}"


def test_a_destination_that_cannot_be_replaced_is_named(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    (tmp_path / "locked.pdf").write_bytes(b"x")
    os.chmod(tmp_path / "locked.pdf", stat.S_IREAD)
    (tmp_path / "folder.pdf").mkdir()
    try:
        for name in ("locked.pdf", "folder.pdf"):
            with pytest.raises(OSError) as caught:
                protect.save_output(tmp_path / "a.pdf", tmp_path / name)
            text = kinds.describe_error(caught.value, tmp_path)
            assert text.startswith(f"Cannot replace {name}") and "output folder" not in text
    finally:
        os.chmod(tmp_path / "locked.pdf", stat.S_IWRITE)
    assert (tmp_path / "a.pdf").exists() and not list(tmp_path.glob(".doculoom-*"))


def test_a_codec_error_is_not_shown_raw():
    error = UnicodeDecodeError("utf-16-le", b"\x00", 0, 1, "truncated data")
    assert kinds.describe_error(error) == "The text could not be read"


def test_the_repaired_copy_of_a_removed_row_is_deleted(tmp_path):
    files = FileList()
    copy = tmp_path / "repaired.pdf"
    copy.write_bytes(b"x")
    files._check_done(999, workers.CheckResult(1, "ok", "Ready", usable=True, repaired=copy))
    assert not copy.exists()


def test_stopping_the_preview_loader_ends_previews_and_waits(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    files = FileList()
    got = []
    files.loader.ready.connect(lambda path, image: got.append(path))
    files.shutdown()
    files.loader.request(str(tmp_path / "a.pdf"), "pdf", 1.0)
    QApplication.processEvents()
    assert files.loader.stopped and got == []


def test_a_preview_is_cached_under_the_file_as_it_was_when_requested(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    files = FileList()
    path = str(tmp_path / "a.pdf")
    files._requested[path] = ("old", 1, 1)
    files._preview_ready(path, files.popup.grab().toImage())
    assert ("old", 1, 1) in files._cache


def test_a_summary_that_raises_still_shows_a_result(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    dialog = page.merge_dialog(tmp_path / "out.pdf", None)

    def broken(outcome, dialog):
        raise RuntimeError("raw python text")

    dialog.summarize = broken
    dialog.start()
    wait_until(lambda: dialog.pages.currentIndex() == RESULT_PAGE)
    assert dialog.title.text() == "Merge failed" and "raw python" not in dialog.message.text()


def test_enter_in_a_box_does_not_press_the_main_button(monkeypatch, tmp_path):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    make_pdf(tmp_path / "a.pdf", 1)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    pressed = []
    page.action_button.clicked.disconnect()
    page.action_button.clicked.connect(lambda: pressed.append(True))
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: QLineEdit()))
    page.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert pressed == []
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: page.files.tree))
    page.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert pressed == [True]


def test_closing_the_password_dialog_does_not_wait_for_checks(tmp_path):
    dialog = make_dialog(tmp_path, ["a"])
    assert dialog._pool is QThreadPool.globalInstance()


def test_sizes_near_a_megabyte_switch_to_megabytes():
    assert prompts.format_size(999_600) == "1.00 MB"
    assert prompts.format_size(999_000) == "999 KB"


def test_the_length_note_goes_away_when_protection_is_off():
    page = MergePage()
    page.protect.enabled.setChecked(True)
    page.protect.password.setText("x" * 200)
    assert not page.protect.hint.isHidden()
    page.protect.enabled.setChecked(False)
    assert page.protect.hint.isHidden()
