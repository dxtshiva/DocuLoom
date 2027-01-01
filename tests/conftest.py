import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from doculoom.engine import unfinished
from doculoom.ui import prompts

app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def skip_password_dialog(monkeypatch):
    """Answer the password dialog with "Skip for now" in tests that do not replace it."""
    monkeypatch.setattr(prompts, "ask_passwords", lambda parent, files: [None] * len(files))


@pytest.fixture(autouse=True)
def own_unfinished_folder(monkeypatch, tmp_path_factory):
    """Keep the pages of stopped conversions in a folder of the test."""
    folder = tmp_path_factory.mktemp("unfinished")
    monkeypatch.setattr(unfinished, "root", lambda: folder)
