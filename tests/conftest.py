import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from doculoom.ui import prompts

app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def skip_password_dialog(monkeypatch):
    """Answer the password dialog with "Skip for now" in tests that do not replace it."""
    monkeypatch.setattr(prompts, "ask_passwords", lambda parent, files: [None] * len(files))
