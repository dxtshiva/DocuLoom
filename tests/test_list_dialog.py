from PySide6.QtWidgets import QFileDialog

from doculoom import engine
from doculoom.engine import password_list as lists
from doculoom.ui import list_dialog
from doculoom.ui.list_dialog import NOTE, PASSWORD, ListDialog
from doculoom.ui.protect_page import ProtectPage
from test_gui import add_and_wait
from test_password_list import csv_file
from test_protect_page import column, pdfs, warnings  # noqa: F401


def entries():
    return [lists.Entry("a.pdf", "first secret", row=0), lists.Entry("b.pdf", "9876543210", lists.NUMBER, row=1),
            lists.Entry("c.pdf", "", lists.EMPTY, False)]


def cells(dialog, place):
    return [dialog.lines.topLevelItem(row).text(place) for row in range(dialog.lines.topLevelItemCount())]


def test_good_lines_are_ticked_and_doubtful_ones_are_not():
    dialog = ListDialog(None, entries(), 0)
    assert [entry.name for entry in dialog.chosen()] == ["a.pdf"]
    assert cells(dialog, NOTE) == ["OK", lists.NUMBER, "No password"]
    assert dialog.summary.text() == "1 of 3 lines are ticked."
    dialog.ticks[1].setChecked(True)
    assert [entry.name for entry in dialog.chosen()] == ["a.pdf", "b.pdf"]
    assert dialog.summary.text() == "2 of 3 lines are ticked."


def test_lines_that_cannot_be_used_stay_unticked():
    dialog = ListDialog(None, entries(), 2)
    dialog.tick_all.click()
    assert [entry.name for entry in dialog.chosen()] == ["a.pdf", "b.pdf"]
    assert not dialog.ticks[2].isEnabled()
    assert dialog.summary.text().endswith("2 file(s) in DocuLoom are not in this list and stay as they are.")
    for tick in dialog.ticks:
        tick.setChecked(False)
    assert not dialog.accept_button.isEnabled()


def test_passwords_in_the_window_are_hidden_until_asked_for():
    dialog = ListDialog(None, entries(), 0)
    assert cells(dialog, PASSWORD) == [list_dialog.HIDDEN] * 2 + [""]
    dialog.reveal.setChecked(True)
    assert cells(dialog, PASSWORD) == ["first secret", "9876543210", ""]
    dialog.reveal.setChecked(False)
    assert cells(dialog, PASSWORD) == [list_dialog.HIDDEN] * 2 + [""]


def test_the_ticked_lines_set_the_passwords(tmp_path, warnings, monkeypatch):  # noqa: F811
    page = ProtectPage()
    page.load_list.click()
    page.make_list.click()
    assert warnings == ["Add files first."] * 2
    add_and_wait(page, pdfs(tmp_path, 4))
    source = csv_file(tmp_path, "File name,Password\nfile1,same pass\nFILE3.pdf,same pass\nfile2,123\nother,x\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(source), ""))
    shown = []
    monkeypatch.setattr(list_dialog, "check_list", lambda parent, lines, unlisted: shown.append(unlisted) or [])
    page.load_list.click()
    assert shown == [1] and column(page.files, "password") == ["Not set"] * 4
    monkeypatch.setattr(list_dialog, "check_list", lambda *args: ListDialog(*args).chosen())
    page.load_list.click()
    assert column(page.files, "password") == ["Group 1 (2 files)", "Not set", "Group 1 (2 files)", "Not set"]
    assert [item.new_password for item in page.files.sources()] == ["same pass", None, "same pass", None]
    assert len(warnings) == 2


def test_a_list_that_cannot_be_read_or_is_empty_sets_nothing(tmp_path, warnings, monkeypatch):  # noqa: F811
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 1))
    source = csv_file(tmp_path, "File name,Password\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(source), ""))
    page.load_list.click()
    source.unlink()
    page.load_list.click()
    (tmp_path / "list.csv").with_suffix(".xlsx").write_bytes(b"no list")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(tmp_path / "list.xlsx"), ""))
    page.load_list.click()
    assert warnings == ["This list has no lines.", "File not found", lists.NOT_A_LIST]
    assert column(page.files, "password") == ["Not set"]


def test_a_list_to_fill_in_has_the_names_of_the_files(tmp_path, warnings, monkeypatch):  # noqa: F811
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 2))
    target = tmp_path / "list.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: ("", ""))
    page.make_list.click()
    assert not target.exists()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    page.make_list.click()
    assert [entry.name for entry in engine.read_list(target)] == ["file1.pdf", "file2.pdf"]
    assert page.list_note.text().startswith("Saved list.xlsx. Fill in the Password column")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(tmp_path / "gone" / "list.xlsx"), ""))
    page.make_list.click()
    assert len(warnings) == 1 and "Output folder not found" in warnings[0]


def test_the_choice_counts_only_when_it_is_accepted(monkeypatch):
    for answer, expected in ((ListDialog.DialogCode.Accepted, ["a.pdf"]), (ListDialog.DialogCode.Rejected, [])):
        for name in ("exec", "exec_"):
            monkeypatch.setattr(ListDialog, name, lambda self, answer=answer: answer, raising=False)
        assert [entry.name for entry in list_dialog.check_list(None, entries(), 0)] == expected
