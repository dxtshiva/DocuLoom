"""Pages chosen for text recognition in PDF to Word."""
import pytest
from pypdf import PdfWriter

from doculoom import engine
from doculoom.engine import ocr, scan, word
from doculoom.engine.pages import listed_pages
from doculoom.ui import prompts
from doculoom.ui.convert_page import ConvertPage
from test_convert import words_pdf


@pytest.mark.parametrize("spec, total, pages", [
    ("", 5, set()), ("2-3", 5, {1, 2}), ("2-9", 3, {1, 2}), ("7", 3, set()), ("4-", 3, set()), ("2-", 4, {1, 2, 3}),
    ("last", 4, {3}), ("odd", 5, {0, 2, 4}), ("1, 3", 9, {0, 2}), ("-", 2, {0, 1}),
])
def test_listed_pages_are_those_that_the_file_has(spec, total, pages):
    assert listed_pages(spec, total) == pages


@pytest.mark.parametrize("spec", ["x", "1,", "3-1"])
def test_a_list_that_cannot_be_read_is_an_error(spec):
    with pytest.raises(ValueError):
        listed_pages(spec, 5)


class Recorder:
    def __init__(self, folder):
        pass

    def close(self):
        pass


@pytest.fixture
def read_pages(monkeypatch):
    """Collect the pages that text recognition is run on, by the text they hold."""
    seen = []

    def read(reader, page, languages):
        seen.append((page.extract_text() or "").split()[0])
        return None
    monkeypatch.setattr(ocr, "Reader", Recorder)
    monkeypatch.setattr(word, "_ocr_page", read)
    return seen


def five_pages(tmp_path):
    names = ["first", "second", "third", "fourth", "fifth"]
    writer = PdfWriter()
    for name in names:
        writer.append(words_pdf(tmp_path / f"{name}.pdf", f"{name} page with enough words to be used as it is"))
    writer.write(tmp_path / "a.pdf")
    return tmp_path / "a.pdf"


@pytest.mark.parametrize("chosen, listed, expected", [
    ("", "2-3", ["second", "third"]), ("3-5", "2-3", ["third"]), ("5,2", "2", ["second"]), ("", "", []),
])
def test_only_the_listed_pages_of_a_text_pdf_are_read_from_their_picture(tmp_path, read_pages, chosen, listed, expected):
    source = engine.Source(five_pages(tmp_path), chosen)
    out = tmp_path / "out"
    out.mkdir()
    engine.convert_file(source, out, "docx", tmp_path, engine.Options(ocr_pages=listed))
    assert read_pages == expected


def test_the_page_passes_on_the_listed_pages_and_refuses_a_wrong_list(monkeypatch):
    warned = []
    monkeypatch.setattr(prompts, "warn", lambda parent, title, text: warned.append(text))
    page = ConvertPage()
    page.format.setCurrentIndex(page.format.findData("docx"))
    page.ocr_pages.setText(" 2-5 ")
    assert page.options().ocr_pages == "2-5" and page.confirm() and not warned
    page.ocr_pages.setText("2-5,")
    assert not page.confirm() and "2-5," in warned[0]
    page.force_ocr.setChecked(True)
    assert not page.ocr_pages.isEnabled() and page.options().ocr_pages == "" and page.confirm()


def test_the_list_is_only_looked_at_for_word_files(monkeypatch):
    monkeypatch.setattr(prompts, "warn", lambda *parts: pytest.fail("nothing to warn about"))
    page = ConvertPage()
    page.ocr_pages.setText("x")
    page.format.setCurrentIndex(page.format.findData("png"))
    assert page.confirm()
