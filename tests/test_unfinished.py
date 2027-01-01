"""Going on with a PDF to Word conversion that was stopped."""
import os
import time

import pytest
from docx import Document
from PIL import Image

from doculoom import engine
from doculoom.engine import ocr, unfinished, word
from doculoom.engine.report import PageReading
from doculoom.engine.unfinished import MISSING, KeptPages, kept_pages
from doculoom.engine.word import Block


def scan_of(path, pages, shade=255):
    sheets = [Image.new("RGB", (620, 877), (shade, shade, 255 - n)) for n in range(pages)]
    sheets[0].save(path, "PDF", resolution=75, save_all=True, append_images=sheets[1:])
    return path


class Reader:
    def __init__(self, folder):
        pass

    def close(self):
        pass


@pytest.fixture
def read(monkeypatch):
    """Record the pages that are read; each gives one paragraph with its number."""
    seen = []

    def page(reader, sheet, languages):
        seen.append(sheet.page_number)
        style = (False, False, 11)
        return 595, 842, [Block("text", (72, 700, 500, 720), [[f"text of page {sheet.page_number}", style, False]])], \
            PageReading(how="recognised", languages="eng", lines=[("x" * 200, 95.0, "line 1")])
    monkeypatch.setattr(ocr, "Reader", Reader)
    monkeypatch.setattr(word, "_ocr_page", page)
    return seen


def convert(path, out, stop_after=None, opts=None, password=""):
    done = []
    out.mkdir(exist_ok=True)
    return engine.convert_file(engine.Source(path, "", password=password), out, "docx", out.parent, opts or engine.Options(),
                               on_page=done.append, cancelled=lambda: stop_after is not None and len(done) >= stop_after)


def test_a_stopped_conversion_goes_on_after_the_pages_already_read(tmp_path, read):
    pdf = scan_of(tmp_path / "a.pdf", 5)
    with pytest.raises(engine.Cancelled):
        convert(pdf, tmp_path / "out", stop_after=3)
    assert kept_pages(engine.Source(pdf), engine.Options()).numbers() == [1, 2, 3]
    (made, _), _ = convert(pdf, tmp_path / "out")
    assert read == [1, 2, 3, 4, 5]
    texts = [paragraph.text for paragraph in Document(made).paragraphs]
    assert texts == [f"text of page {n}" for n in range(1, 6)]
    assert not list(unfinished.root().glob("*"))


@pytest.mark.parametrize("opts", [engine.Options(ocr_languages="hin"), engine.Options(ocr_pages="2"), engine.Options(ocr_force=True)])
def test_other_settings_start_from_the_first_page(tmp_path, read, opts):
    pdf = scan_of(tmp_path / "a.pdf", 3)
    with pytest.raises(engine.Cancelled):
        convert(pdf, tmp_path / "out", stop_after=2)
    convert(pdf, tmp_path / "out", opts=opts)
    assert read == [1, 2, 1, 2, 3]


def test_a_changed_file_starts_from_the_first_page_and_a_moved_one_goes_on(tmp_path, read):
    pdf = scan_of(tmp_path / "a.pdf", 3)
    with pytest.raises(engine.Cancelled):
        convert(pdf, tmp_path / "out", stop_after=2)
    assert kept_pages(engine.Source(scan_of(tmp_path / "b.pdf", 3, 200)), engine.Options()).numbers() == []
    os.rename(pdf, tmp_path / "moved.pdf")
    assert kept_pages(engine.Source(tmp_path / "moved.pdf"), engine.Options()).numbers() == [1, 2]


def test_nothing_is_kept_of_a_file_with_a_password(tmp_path):
    assert kept_pages(engine.Source(tmp_path / "a.pdf", password="secret"), engine.Options()) is None


def test_every_part_of_a_page_comes_back_as_it_was(tmp_path):
    kept = KeptPages(tmp_path / "kept")
    blocks = [
        Block("text", (1.5, 2, 3, 4), [["नमस्ते", (True, False, 11.5), True]], level=2),
        Block("list", (0, 0, 1, 1), ("bullet", 1, 3, [["item", (False, False, 10), False]])),
        Block("picture", (0, 0, 9, 9), b"\x89PNG\x00\xff"),
        Block("table", (0, 0, 9, 9), [["a", ""], ["b", "c"]], frozenset({(0, 1)}), ((0, 0, 1, 2),), (40.0, 60.0), pictures={(1, 1): b"png"}),
    ]
    reading = PageReading(3, "recognised", "hin+eng", True, lines=[("text", 88.5, "line 1")], tables=1, numbers=[("12", "line 1")],
                          covered=["table row 2, column 2"])
    kept.save(3, (595.0, 842.0, blocks, reading))
    kept.save(4, None)
    assert kept.load(3, Block) == (595.0, 842.0, blocks, reading)
    assert kept.load(4, Block) is None and kept.load(5, Block) is MISSING


def test_a_damaged_page_file_is_read_again(tmp_path, read):
    pdf = scan_of(tmp_path / "a.pdf", 3)
    with pytest.raises(engine.Cancelled):
        convert(pdf, tmp_path / "out", stop_after=2)
    kept = kept_pages(engine.Source(pdf), engine.Options())
    kept._path(1).write_text('{"tuple": [1', encoding="utf-8")
    convert(pdf, tmp_path / "out")
    assert read == [1, 2, 1, 3]


def test_pages_are_deleted_after_seven_days(tmp_path):
    for name, days in (("old", 8), ("new", 6)):
        kept = KeptPages(unfinished.root() / name)
        kept.save(1, None)
        when = time.time() - days * 86400
        os.utime(kept.folder, (when, when))
    unfinished.sweep()
    assert [folder.name for folder in unfinished.root().glob("*")] == ["new"]
