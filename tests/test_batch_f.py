"""Tests for the answers given after the second pass: Office cancel, picture rules, text layer."""
import threading
import time
import types

import pytest
import win32com.client

from doculoom import engine
from doculoom.engine import office
from test_gui import make_docx


def test_cancel_stops_word_at_once(monkeypatch, tmp_path):
    release = threading.Event()

    class Docs:
        def Open(self, *args, **kwargs):
            release.wait(20)
            raise RuntimeError("Office was stopped")

    class App:
        Documents = Docs()
        Options = types.SimpleNamespace()

        def Quit(self):
            pass

    pids = iter([set(), {4242}])
    killed = []
    monkeypatch.setattr(office, "_pids", lambda image: next(pids))
    monkeypatch.setattr(office.os, "kill", lambda pid, sig: (killed.append(pid), release.set()))
    monkeypatch.setattr(win32com.client, "DispatchEx", lambda name: App())
    doc = make_docx(tmp_path / "a.docx")
    started = time.monotonic()
    with pytest.raises(engine.Cancelled):
        office.convert_office(doc, tmp_path, "pdf", lambda: time.monotonic() - started > 0.5)
    assert killed == [4242] and time.monotonic() - started < 5


# Hindi, Arabic and Hebrew in text files


import subprocess
import sys
from pathlib import Path

import pypdfium2
from PIL import Image
from pypdf import PdfReader

from doculoom.engine import ghostscript, shaped

LINES = ["नमस्ते दुनिया", "बिक्री की रिपोर्ट", "مرحبا بالعالم", "שלום עולם", "Hello world"]


def make_shaped_pdf(tmp_path, text, name="h"):
    (tmp_path / f"{name}.txt").write_text(text, encoding="utf-8")
    script = (
        "import os, sys\n"
        "os.environ['QT_QPA_PLATFORM'] = 'windows'\n"
        f"sys.path.insert(0, r'{Path(engine.__file__).parents[2]}')\n"
        "from PySide6.QtGui import QGuiApplication\n"
        "from PySide6.QtCore import Qt\n"
        "app = QGuiApplication([]); app.styleHints().setColorScheme(Qt.ColorScheme.Dark)\n"
        "from pathlib import Path\n"
        "from doculoom import engine\n"
        f"engine.merge([engine.Source(Path(r'{tmp_path / (name + '.txt')}'))], r'{tmp_path / (name + '.pdf')}', "
        "engine.Options(text_font='Nirmala UI', text_pt=14))\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return tmp_path / f"{name}.pdf"


def test_complex_scripts_are_found():
    assert shaped.has_complex_script("नमस्ते") and shaped.has_complex_script("שלום")
    assert not shaped.has_complex_script("Hello wörld")


def test_hindi_arabic_and_hebrew_text_keeps_a_correct_hidden_text_layer(tmp_path):
    pdf = make_shaped_pdf(tmp_path, "\n".join(LINES))
    got = pypdfium2.PdfDocument(str(pdf))[0].get_textpage().get_text_range().replace("\r", "")
    assert got.splitlines() == LINES
    assert PdfReader(pdf).pages[0].extract_text().splitlines()[:2] == LINES[:2]
    assert not ghostscript.looks_damaged(pdf)


def test_shaped_pages_look_right_and_run_over_several_pages(tmp_path):
    pdf = make_shaped_pdf(tmp_path, ("नमस्ते दुनिया " * 6 + "\n") * 120, "long")
    assert len(PdfReader(pdf).pages) >= 2
    ghostscript.run(["-sDEVICE=png16m", "-r50", ghostscript.output_arg(tmp_path / "p.png"), "-dFirstPage=1",
                     "-dLastPage=1"], pdf)
    with Image.open(tmp_path / "p.png") as page:
        box = page.convert("L").point(lambda value: 255 if value < 128 else 0).getbbox()
        assert box and 10 <= box[0] / 50 * 25.4 <= 20 and 10 <= box[1] / 50 * 25.4 <= 20
    texts = [pypdfium2.PdfDocument(str(pdf))[number].get_textpage().get_text_range() for number in range(2)]
    assert all("नमस्ते" in text for text in texts)
