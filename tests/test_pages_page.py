import pytest
from PIL import Image
from pypdf import PdfReader
from PySide6.QtWidgets import QApplication

from doculoom import engine
from doculoom.ui import prompts
from doculoom.ui.file_list import LEVEL, NAME, STATUS
from doculoom.ui.main_window import MainWindow
from doculoom.ui.pages_page import PagesPage
from test_gui import add_and_wait, make_pdf, row, run_dialog, wait_until
from test_pageops import marked_pdf, texts


def choose(page, operation):
    page.operation.setCurrentIndex(page.operation.findData(operation))


def test_the_window_has_a_pages_tool_in_the_rail():
    window = MainWindow()
    names = [window.findChild(type(window.centralWidget().layout().itemAt(0).widget())).item(i).text()
             for i in range(4)]
    assert names == ["Merge", "Compress", "Convert", "Pages"]
    window.close()


def test_only_pdfs_are_accepted_and_the_others_are_marked(tmp_path):
    marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    Image.new("RGB", (40, 40), "red").save(tmp_path / "b.png")
    page = PagesPage()
    choose(page, "rotate")
    add_and_wait(page, [tmp_path / "a.pdf", tmp_path / "b.png"])
    assert row(page.files, 1).text(STATUS) == "Only PDFs" and row(page.files, 1).data(NAME, LEVEL) == "warn"
    assert [source.path.name for source in page.files.sources()] == ["a.pdf"]
    assert page.action_button.isEnabled()
    assert page.accepted == {".pdf"}


def test_pages_needed_by_the_operation_are_asked_for(tmp_path):
    marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    choose(page, "rotate")
    assert row(page.files, 0).text(STATUS) == "Ready"
    choose(page, "extract")
    assert row(page.files, 0).text(STATUS) == "Type the pages to keep"
    assert not page.action_button.isEnabled()
    page.files._commit_range(row(page.files, 0), "2")
    assert row(page.files, 0).text(STATUS) == "Ready" and page.action_button.isEnabled()
    choose(page, "insert")
    page.files._commit_range(row(page.files, 0), "")
    assert "insert after" in row(page.files, 0).text(STATUS)
    page.files._commit_range(row(page.files, 0), "end")
    choose(page, "reorder")
    page.files._commit_range(row(page.files, 0), "2,2")
    assert row(page.files, 0).text(STATUS) == "Page 2 is listed twice"
    choose(page, "rotate")
    page.files._commit_range(row(page.files, 0), "odd")
    assert row(page.files, 0).text(STATUS) == "Ready"
    page.files._commit_range(row(page.files, 0), "9")
    assert "outside 1-3" in row(page.files, 0).text(STATUS)


def shown(page):
    return sorted(name for name, widget in page.rows.items() if name != "operation" and page._form.isRowVisible(widget))


def test_each_operation_shows_only_its_own_settings():
    page = PagesPage()
    expected = {
        "extract": [], "delete": [], "reorder": [], "reverse": [], "rotate": ["angle"], "blanks": ["sensitivity"],
        "insert": ["blanks"], "resize": ["paper"], "twoup": ["paper"],
    }
    for operation, rows in expected.items():
        choose(page, operation)
        assert shown(page) == rows, operation
    choose(page, "split")
    page.split_mode.setCurrentIndex(page.split_mode.findData("every"))
    assert shown(page) == ["split_mode"]
    page.split_mode.setCurrentIndex(page.split_mode.findData("count"))
    assert shown(page) == ["split_every", "split_mode"]
    page.split_mode.setCurrentIndex(page.split_mode.findData("ranges"))
    assert shown(page) == ["split_mode", "split_ranges"] and "leave the Pages column empty" in page.help.text()


def test_the_page_runs_an_operation_and_reports(tmp_path):
    marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D"], outline=True)
    marked_pdf(tmp_path / "b.pdf", ["X", "Y"])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf", tmp_path / "b.pdf"])
    choose(page, "extract")
    page.files._commit_range(row(page.files, 0), "2-3")
    page.files._commit_range(row(page.files, 1), "")
    assert page.files.unusable() == [("b.pdf", "Type the pages to keep")]
    out = tmp_path / "out"
    out.mkdir()
    dialog = page.pages_dialog(out)
    run_dialog(dialog)
    assert dialog.title.text() == "Pages complete"
    assert "Processed 1 of 1 file(s) and wrote 1 file(s)" in dialog.message.text()
    assert "b.pdf: Type the pages to keep" in dialog.details.toPlainText()
    assert texts(out / "a_extracted.pdf") == ["B", "C"]
    assert row(page.files, 0).text(STATUS) == "Saved"
    assert dialog.folder_button.isVisibleTo(dialog)


def test_nothing_to_change_is_reported_without_a_file(tmp_path):
    marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    choose(page, "blanks")
    out = tmp_path / "out"
    out.mkdir()
    dialog = page.pages_dialog(out)
    run_dialog(dialog)
    assert dialog.title.text() == "Nothing was written" and "No blank pages found" in dialog.details.toPlainText()
    assert row(page.files, 0).text(STATUS) == "Nothing to change" and not list(out.iterdir())


def test_a_failing_file_is_named_and_the_rest_go_on(tmp_path):
    marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    marked_pdf(tmp_path / "b.pdf", ["X", "Y", "Z"])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf", tmp_path / "b.pdf"])
    choose(page, "delete")
    page.files._commit_range(row(page.files, 0), "1-2")
    page.files._commit_range(row(page.files, 1), "1")
    out = tmp_path / "out"
    out.mkdir()
    dialog = page.pages_dialog(out)
    run_dialog(dialog)
    assert "a.pdf: Every page would be deleted" in dialog.details.toPlainText()
    assert texts(out / "b_trimmed.pdf") == ["Y", "Z"]
    assert row(page.files, 0).data(NAME, LEVEL) == "error"


def test_results_are_protected_when_asked(tmp_path):
    marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    choose(page, "reverse")
    page.protect.enabled.setChecked(True)
    page.protect.password.setText("pw")
    page.protect.confirm.setText("pw")
    out = tmp_path / "out"
    out.mkdir()
    run_dialog(page.pages_dialog(out))
    reader = PdfReader(out / "a_reversed.pdf")
    assert reader.is_encrypted and reader.decrypt("pw")


def test_two_pages_per_sheet_warns_about_forms_before_starting(tmp_path, monkeypatch):
    marked_pdf(tmp_path / "plain.pdf", ["A", "B"])
    marked_pdf(tmp_path / "form.pdf", ["C", "D"], form=True)
    page = PagesPage()
    add_and_wait(page, [tmp_path / "plain.pdf", tmp_path / "form.pdf"])
    choose(page, "twoup")
    asked = []
    monkeypatch.setattr(prompts, "confirm_flatten", lambda parent, names: asked.append(names) or False)
    assert page.confirm() is False and asked == [["form.pdf"]]
    monkeypatch.setattr(prompts, "confirm_flatten", lambda parent, names: pytest.fail("asked"))
    choose(page, "rotate")
    assert page.confirm() is True


def test_split_at_ranges_needs_ranges_before_a_folder_is_asked_for(tmp_path, monkeypatch):
    marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    choose(page, "split")
    page.split_mode.setCurrentIndex(page.split_mode.findData("ranges"))
    shown = []
    monkeypatch.setattr(prompts, "warn", lambda parent, title, text: shown.append(text))
    assert page.confirm() is False and "Type the ranges" in shown[0]
    page.split_ranges.setText("1-2,3")
    assert page.confirm() is True


def test_cancelling_stops_the_job_and_leaves_no_partial_files(tmp_path):
    marked_pdf(tmp_path / "a.pdf", [str(n) for n in range(40)])
    page = PagesPage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    out = tmp_path / "out"
    out.mkdir()
    dialog = page.pages_dialog(out)
    dialog.worker.request_cancel()
    dialog.start()
    wait_until(lambda: not dialog.running)
    assert not list(out.iterdir())
