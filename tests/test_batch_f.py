"""Tests of cancelling Office, the picture rules, and the text layer."""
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


class Word2007:
    """Word as Office 2007 has it: no SaveAs2, and PDF files only with an added part."""

    Version = "12.0"
    Options = types.SimpleNamespace()

    def __init__(self, makes_pdf=True, opens=True):
        self.makes_pdf, self.opens = makes_pdf, opens
        self.Documents = self

    def Open(self, *args, **kwargs):
        if not self.opens:
            raise RuntimeError("The file is damaged")
        return types.SimpleNamespace(SaveAs=self.save, ExportAsFixedFormat=self.export, Close=lambda *args: None)

    def save(self, out, kind):
        Path(out).write_bytes(b"saved")

    def export(self, out, kind):
        if not self.makes_pdf:
            raise RuntimeError("Saving as PDF is not installed")
        Path(out).write_bytes(b"%PDF-1.4")

    def Quit(self):
        pass


def convert_with(monkeypatch, tmp_path, app, target):
    monkeypatch.setattr(office, "_pids", lambda image: set())
    monkeypatch.setattr(office, "_find_soffice", lambda: None)
    monkeypatch.setattr(win32com.client, "DispatchEx", lambda name: app)
    (tmp_path / "w").mkdir()
    return office.convert_office(make_docx(tmp_path / "a.docx"), tmp_path / "w", target)


@pytest.mark.parametrize("target", ["pdf", "docx", "doc", "rtf"])
def test_word_2007_saves_every_format(monkeypatch, tmp_path, target):
    ((saved, _),) = convert_with(monkeypatch, tmp_path, Word2007(), target)
    assert saved.exists()


def test_office_2007_that_cannot_make_pdfs_is_not_reported_as_a_damaged_file(monkeypatch, tmp_path):
    with pytest.raises(engine.ConversionError, match="Office 2007 needs Service Pack 2"):
        convert_with(monkeypatch, tmp_path, Word2007(makes_pdf=False), "pdf")


def test_a_file_that_office_2007_cannot_open_is_reported_as_damaged(monkeypatch, tmp_path):
    with pytest.raises(engine.ConversionError, match="damaged"):
        convert_with(monkeypatch, tmp_path, Word2007(opens=False), "pdf")


def test_libreoffice_makes_the_pdf_that_office_2007_cannot(monkeypatch, tmp_path):
    made = tmp_path / "made.pdf"
    made.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(office, "_office_libreoffice", lambda *args: [(made, None)])
    assert convert_with(monkeypatch, tmp_path, Word2007(makes_pdf=False), "pdf") == [(made, None)]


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
