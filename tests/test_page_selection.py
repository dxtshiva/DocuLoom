from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader
from PySide6.QtWidgets import QAbstractItemView, QApplication, QPushButton

from doculoom import engine
from doculoom.ui import pages_dialog, prompts, workers
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.convert_page import ConvertPage
from doculoom.ui.file_list import COUNTED, LEVEL, NAME, PAGES_COLUMN, STATUS, USABLE
from doculoom.ui.main_window import MergePage
from doculoom.ui.pages_dialog import PagesDialog
from test_gui import add_and_wait, make_docx, make_pdf, row, run_dialog, wait_until


def tiff(path, frames):
    images = [Image.new("RGB", (60, 40), colour) for colour in ("red", "green", "blue", "white")[:frames]]
    images[0].save(path, save_all=True, append_images=images[1:])
    return path


def fake_to_pdf(calls, pages=4):
    def convert(path, workdir, opts, cancelled=lambda: False):
        calls.append(Path(path).name)
        target = Path(workdir) / (Path(path).stem + ".pdf")
        make_pdf(target, pages)
        return target
    return convert


def toolbar_labels(page):
    return [b.text() for b in page.findChildren(QPushButton) if b.text() in ("Pages…", "Add files", "Up")]


def test_a_click_on_the_pages_cell_edits_it(tmp_path):
    make_pdf(tmp_path / "a.pdf", 4)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    item, files = row(page.files, 0), page.files
    assert item.text(PAGES_COLUMN) == "All pages" and "4 pages" in item.toolTip(PAGES_COLUMN)
    files._item_clicked(item, files.column("status"))
    assert files.tree.state() != QAbstractItemView.State.EditingState
    files._item_clicked(item, PAGES_COLUMN)
    assert files.tree.state() == QAbstractItemView.State.EditingState
    editor = files.tree.viewport().findChild(type(files.tree.focusWidget()))
    assert editor.placeholderText() == "All pages" and "odd, even, and last" in editor.toolTip()


def test_the_pages_cell_of_a_single_picture_or_compress_row_is_not_editable(tmp_path):
    Image.new("RGB", (20, 20)).save(tmp_path / "one.png")
    make_pdf(tmp_path / "a.pdf", 2)
    page = MergePage()
    add_and_wait(page, [tmp_path / "one.png", tmp_path / "a.pdf"])
    assert row(page.files, 0).text(PAGES_COLUMN) == "1"
    page.files._item_clicked(row(page.files, 0), PAGES_COLUMN)
    assert page.files.tree.state() != QAbstractItemView.State.EditingState
    compress = CompressPage()
    add_and_wait(compress, [tmp_path / "a.pdf"])
    assert "Pages…" not in toolbar_labels(compress)


def test_the_pages_button_opens_the_window_for_the_selected_row(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 5)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    asked = []

    def answer(parent, name, total, spec, check):
        asked.append((name, total, spec, check("9"), check("2-3")))
        return "2-3"

    page.files.ask_pages = answer
    warned = []
    monkeypatch.setattr(prompts, "warn", lambda parent, title, text: warned.append(text))
    page.choose_pages()
    assert warned and not asked
    row(page.files, 0).setSelected(True)
    page.choose_pages()
    assert asked == [("a.pdf", 5, "", "Page range '9' is outside 1-5", "")]
    assert row(page.files, 0).text(PAGES_COLUMN) == "2-3" and page.files.sources()[0].pages == "2-3"
    page.files.ask_pages = lambda *args: None
    page.choose_pages()
    assert row(page.files, 0).text(PAGES_COLUMN) == "2-3"


def test_the_pages_window_explains_a_bad_range_as_it_is_typed():
    dialog = PagesDialog(None, "report.pdf", 7, "",
                         lambda text: "" if not text or text == "1-3" else "Page range 'x' is outside 1-7")
    assert dialog.ok.isEnabled() and dialog.error.isHidden()
    dialog.edit.setText("x")
    assert not dialog.ok.isEnabled() and not dialog.error.isHidden() and "outside 1-7" in dialog.error.text()
    dialog.edit.setText("1-3")
    assert dialog.ok.isEnabled() and dialog.error.isHidden()
    shown = " ".join(label.text() for label in dialog.findChildren(type(dialog.error)))
    assert "This file has 7 pages." in shown and "odd, even, and last" in shown


def test_ask_pages_returns_the_text_or_none(monkeypatch):
    for accepted, expected in ((True, "2-4"), (False, None)):
        monkeypatch.setattr(PagesDialog, "exec", lambda self, accepted=accepted: (
            self.edit.setText(" 2-4 "), 1 if accepted else 0)[1])
        assert pages_dialog.ask_pages(None, "a.pdf", 5, "", lambda text: "") == expected


def test_a_multi_page_tiff_has_a_page_cell_in_merge_only(tmp_path):
    tiff(tmp_path / "three.tif", 3)
    tiff(tmp_path / "one.tif", 1)
    page = MergePage()
    add_and_wait(page, [tmp_path / "three.tif", tmp_path / "one.tif"])
    assert row(page.files, 0).text(PAGES_COLUMN) == "All pages" and row(page.files, 1).text(PAGES_COLUMN) == "1"
    page.files._commit_range(row(page.files, 0), "2-3")
    out = tmp_path / "out.pdf"
    run_dialog(page.merge_dialog(out, None))
    assert len(PdfReader(out).pages) == 3
    page.files._commit_range(row(page.files, 0), "5")
    assert "outside 1-3" in row(page.files, 0).text(STATUS)
    convert = ConvertPage()
    add_and_wait(convert, [tmp_path / "three.tif"])
    assert row(convert.files, 0).text(PAGES_COLUMN) == "3"


def test_office_pages_are_counted_when_the_cell_is_clicked_and_the_pdf_is_reused(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(engine, "to_pdf", fake_to_pdf(calls))
    make_docx(tmp_path / "w.docx")
    make_pdf(tmp_path / "a.pdf", 2)
    page = MergePage()
    add_and_wait(page, [tmp_path / "w.docx", tmp_path / "a.pdf"])
    item, files = row(page.files, 0), page.files
    assert item.text(PAGES_COLUMN) == "All pages" and calls == [] and "Click to choose pages" in item.toolTip(PAGES_COLUMN)
    files._item_clicked(item, PAGES_COLUMN)
    QApplication.processEvents()
    assert item.text(PAGES_COLUMN) == "…" and item.text(STATUS) == "Counting pages…" and not page.action_button.isEnabled()
    wait_until(lambda: files.pending() == 0)
    assert calls == ["w.docx"] and "4 pages" in item.toolTip(PAGES_COLUMN)
    assert item.text(STATUS) == "Converted on merge" and Path(item.data(NAME, COUNTED)).exists()
    assert files.tree.state() == QAbstractItemView.State.EditingState
    files.tree.closePersistentEditor(item)
    files._commit_range(item, "2-3")
    out = tmp_path / "out.pdf"
    run_dialog(page.merge_dialog(out, None))
    assert len(PdfReader(out).pages) == 4 and calls == ["w.docx"]
    assert [t for t in engine_titles(out)] == ["w", "a"]


def engine_titles(path):
    return [item.title for item in PdfReader(path).outline]


def test_the_pages_button_counts_an_office_file_then_opens_the_window(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(engine, "to_pdf", fake_to_pdf(calls, pages=6))
    make_docx(tmp_path / "w.docx")
    page = MergePage()
    add_and_wait(page, [tmp_path / "w.docx"])
    asked = []
    page.files.ask_pages = lambda parent, name, total, spec, check: asked.append((name, total, check("7"))) or "1,6"
    row(page.files, 0).setSelected(True)
    page.choose_pages()
    wait_until(lambda: page.files.pending() == 0)
    wait_until(lambda: asked)
    assert asked == [("w.docx", 6, "Page range '7' is outside 1-6")] and row(page.files, 0).text(PAGES_COLUMN) == "1, 6"
    page.choose_pages()
    assert len(asked) == 2 and calls == ["w.docx"]


def test_a_file_that_cannot_be_converted_for_counting_is_marked(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise engine.ConversionError("Word could not open it")

    monkeypatch.setattr(engine, "to_pdf", broken)
    make_docx(tmp_path / "w.docx")
    page = MergePage()
    add_and_wait(page, [tmp_path / "w.docx"])
    page.files._item_clicked(row(page.files, 0), PAGES_COLUMN)
    wait_until(lambda: page.files.pending() == 0)
    item = row(page.files, 0)
    assert item.text(STATUS) == "Word could not open it" and item.data(NAME, LEVEL) == "error"
    assert not item.data(NAME, USABLE) and page.files.sources() == []


def test_removing_a_row_while_it_is_counted_leaves_nothing_behind(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(engine, "to_pdf", fake_to_pdf(calls))
    make_docx(tmp_path / "w.docx")
    page = MergePage()
    add_and_wait(page, [tmp_path / "w.docx"])
    page.files._item_clicked(row(page.files, 0), PAGES_COLUMN)
    row(page.files, 0).setSelected(True)
    page.files.remove_selected()
    assert page.files.pending() == 0 and page.files._counting == {}
    wait_until(lambda: page.files.inspector.wait(1000))
    assert not list(Path(page.files.workdir.name).rglob("*.pdf"))


def test_a_counted_pdf_that_has_gone_is_counted_again(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "to_pdf", fake_to_pdf([]))
    make_docx(tmp_path / "w.docx")
    page = MergePage()
    add_and_wait(page, [tmp_path / "w.docx"])
    page.files._item_clicked(row(page.files, 0), PAGES_COLUMN)
    wait_until(lambda: page.files.pending() == 0)
    page.files.tree.closePersistentEditor(row(page.files, 0))
    page.files._commit_range(row(page.files, 0), "2")
    Path(row(page.files, 0).data(NAME, COUNTED)).unlink()
    assert page.files.entries() and page.files.sources()[0].pages == ""
    assert row(page.files, 0).text(PAGES_COLUMN) == "All pages"


def test_a_real_word_file_is_converted_once_for_counting_and_merging(tmp_path, monkeypatch):
    import sys

    from docx import Document

    merge_module = sys.modules["doculoom.engine.merge"]
    real, calls = merge_module.office_to_pdf, []
    monkeypatch.setattr(merge_module, "office_to_pdf", lambda *args, **kwargs: calls.append(1) or real(*args, **kwargs))
    document = Document()
    document.add_paragraph("First page")
    document.add_page_break()
    document.add_paragraph("Second page")
    document.save(tmp_path / "w.docx")
    make_pdf(tmp_path / "a.pdf", 1)
    page = MergePage()
    add_and_wait(page, [tmp_path / "w.docx", tmp_path / "a.pdf"])
    page.files._item_clicked(row(page.files, 0), PAGES_COLUMN)
    wait_until(lambda: page.files.pending() == 0, timeout=120000)
    if "Needs Microsoft Office or LibreOffice" in row(page.files, 0).text(STATUS):
        pytest.skip("no Office converter")
    assert "2 pages" in row(page.files, 0).toolTip(PAGES_COLUMN)
    page.files.tree.closePersistentEditor(row(page.files, 0))
    page.files._commit_range(row(page.files, 0), "2")
    out = tmp_path / "out.pdf"
    run_dialog(page.merge_dialog(out, None))
    assert len(PdfReader(out).pages) == 2 and calls == [1]


@pytest.mark.parametrize("spec", ["1,3,", "1,,3", ","])
def test_an_unfinished_range_is_named_as_such(spec):
    with pytest.raises(ValueError, match="incomplete"):
        engine.parse_pages(spec, 16)


def test_no_preview_appears_while_a_page_range_is_typed(tmp_path):
    make_pdf(tmp_path / "a.pdf", 16)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    files, item = page.files, row(page.files, 0)
    files.tree._set_hover(item)
    files._show_preview()
    wait_until(lambda: files.popup.isVisible())
    files.tree.editItem(item, PAGES_COLUMN)
    assert not files.popup.isVisible()
    files._show_preview()
    files._preview_ready(str(tmp_path / "a.pdf"), files.popup.grab().toImage())
    assert not files.popup.isVisible()
