import pytest
from PIL import Image
from pypdf import PdfReader
from PySide6.QtWidgets import QFileDialog

from doculoom import engine
from doculoom.ui import prompts
from doculoom.ui.file_list import LEVEL, NAME, FileList
from doculoom.ui.main_window import MainWindow
from doculoom.ui.protect_page import ProtectPage
from test_gui import add_and_wait, make_pdf, row, run_dialog, wait_until
from test_password import lock


def pdfs(tmp_path, count):
    paths = [tmp_path / f"file{number}.pdf" for number in range(1, count + 1)]
    for path in paths:
        make_pdf(path, 1)
    return paths


def column(files, key):
    return [row(files, index).text(files.column(key)) for index in range(files.count())]


def select(page, *rows):
    page.files.tree.clearSelection()
    for index in rows:
        row(page.files, index).setSelected(True)


def give(page, password, *rows, confirm=None):
    """Select the rows, type the password twice, and press the button for the selected files."""
    select(page, *rows)
    page.password.setText(password)
    page.confirm_password.setText(password if confirm is None else confirm)
    page.set_selected.click()


@pytest.fixture
def warnings(monkeypatch):
    seen = []
    monkeypatch.setattr(prompts, "warn", lambda parent, title, text: seen.append(text))
    return seen


def opens_with(path, password):
    reader = PdfReader(path)
    return reader.is_encrypted and not reader.decrypt("nope") and bool(reader.decrypt(password))


def test_a_click_on_the_status_works_in_every_tool(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret")
    for mode in ("merge", "compress", "convert", "pages", "protect"):
        files = FileList(mode)
        files.add_files([source])
        wait_until(lambda: not files.pending() and files.tree.topLevelItem(0).text(files.column("status")) == "Password needed")
        asked = []
        files.ask_passwords = lambda parent, wanted: asked.append(len(wanted)) or [None] * len(wanted)
        files._item_clicked(row(files, 0), files.column("name"))
        files._item_clicked(row(files, 0), files.column("status"))
        assert asked == [1], mode


def test_groups_follow_from_equal_passwords(tmp_path, warnings):
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 10))
    assert column(page.files, "password") == ["Not set"] * 10
    assert column(page.files, "status") == ["No password"] * 10
    give(page, "first-group", 0, 1, 2)
    give(page, "second-group", 3, 4)
    for index in range(5, 10):
        give(page, f"own-{index}", index)
    assert column(page.files, "password") == (
        ["Group 1 (3 files)"] * 3 + ["Group 2 (2 files)"] * 2 + ["Own password"] * 5)
    assert column(page.files, "status") == ["Ready"] * 10
    assert page.note.text() == "10 of 10 files ready"
    give(page, "second-group", 0)
    assert column(page.files, "password")[:5] == ["Group 1 (3 files)"] + ["Group 2 (2 files)"] * 2 + ["Group 1 (3 files)"] * 2
    select(page, 3, 4)
    page.files.remove_selected()
    assert column(page.files, "password")[:3] == ["Own password"] + ["Group 1 (2 files)"] * 2
    assert warnings == []


def test_one_password_for_all_files_does_not_reach_files_added_later(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    page = ProtectPage()
    add_and_wait(page, pdfs(first, 3))
    page.password.setText("same for all")
    page.confirm_password.setText("same for all")
    page.set_all.click()
    assert column(page.files, "password") == ["Group 1 (3 files)"] * 3
    assert page.password.text() == page.confirm_password.text() == ""
    add_and_wait(page, pdfs(second, 1))
    assert column(page.files, "password")[3] == "Not set" and page.note.text() == "3 of 4 files ready"


@pytest.mark.parametrize("rows, password, confirm, message", [
    ((), "secret", None, "Select the files first."),
    ((0,), "", None, "Enter a password."),
    ((0,), "   ", None, "Enter a password."),
    ((0,), "secret", "Secret", "The passwords do not match."),
])
def test_a_password_is_set_only_when_it_is_complete(tmp_path, warnings, rows, password, confirm, message):
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 1))
    give(page, password, *rows, confirm=confirm)
    assert warnings == [message] and column(page.files, "password") == ["Not set"]


def test_the_card_names_how_many_files_are_selected(tmp_path):
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 3))
    assert page.heading.text() == "Password"
    select(page, 0, 2)
    assert page.heading.text() == "Password for 2 selected files"
    select(page, 1)
    assert page.heading.text() == "Password for 1 selected file"


def test_only_pdfs_are_accepted(tmp_path):
    Image.new("RGB", (40, 40), "red").save(tmp_path / "b.png")
    page = ProtectPage()
    add_and_wait(page, [*pdfs(tmp_path, 1), tmp_path / "b.png"])
    assert column(page.files, "status")[1] == "Only PDFs" and column(page.files, "password")[1] == "–"
    assert page.accepted == {".pdf"}


def unlock_row(page, path, password):
    page.files.ask_passwords = lambda parent, wanted: [password] * len(wanted)
    add_and_wait(page, [path])
    wait_until(lambda: not page.files.pending() and column(page.files, "status")[-1] != "Password needed")


def test_a_password_can_be_removed_only_where_there_is_one(tmp_path, warnings):
    plain, = pdfs(tmp_path, 1)
    source = lock(tmp_path / "locked.pdf", plain, "old")
    page = ProtectPage()
    add_and_wait(page, [plain])
    select(page, 0)
    page.remove_password.click()
    assert warnings == ["Select files that were opened with a password."]
    unlock_row(page, source, "old")
    select(page, 0, 1)
    page.remove_password.click()
    assert column(page.files, "password") == ["Not set", "Will be removed"]
    assert column(page.files, "status") == ["No password", "Ready"]


@pytest.mark.parametrize("text, hint", [
    ("short", "under 12 characters"), ("123456789012", "Only digits"), ("annual report 2026", "file name"),
    ("a long enough one", ""), ("क" * 43, "first 127 bytes"), ("", ""),
])
def test_weak_passwords_get_a_hint(tmp_path, text, hint):
    make_pdf(tmp_path / "Annual Report 2026.pdf", 1)
    page = ProtectPage()
    add_and_wait(page, [tmp_path / "Annual Report 2026.pdf"])
    select(page, 0)
    page.password.setText(text)
    assert hint in page.hint.text() and bool(page.hint.text()) == bool(hint)


def test_strong_passwords_for_a_group_and_for_each_file(tmp_path):
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 4))
    select(page, 0, 1)
    page.make_strong.click()
    assert len(page.password.text()) == 16 and page.password.text() == page.confirm_password.text()
    page.set_selected.click()
    assert column(page.files, "password")[:2] == ["Group 1 (2 files)"] * 2
    select(page, 2, 3)
    page.strong_each.click()
    assert column(page.files, "password")[2:] == ["Own password"] * 2
    page.files.tree.clearSelection()
    page.strong_each.click()
    assert column(page.files, "password") == ["Own password"] * 4
    made = [source.new_password for source in page.files.sources()]
    assert len(set(made)) == 4 and all(len(password) == 16 for password in made)


def test_passwords_are_hidden_until_asked_for():
    page = ProtectPage()
    hidden = page.password.echoMode()
    page.reveal.setChecked(True)
    assert page.password.echoMode() == page.confirm_password.echoMode() != hidden
    page.reveal.setChecked(False)
    assert page.password.echoMode() == page.confirm_password.echoMode() == hidden


def buttons(dialog):
    return {dialog.actions.itemAt(index).widget().text(): dialog.actions.itemAt(index).widget()
            for index in range(dialog.actions.count()) if dialog.actions.itemAt(index).widget()}


def test_the_window_has_a_protect_tool():
    window = MainWindow()
    assert window.tools[-1] is window.protect_page and not hasattr(window.protect_page, "protect")
    window.close()


def test_nothing_runs_while_a_file_has_no_password(tmp_path, warnings, monkeypatch):
    Image.new("RGB", (40, 40), "red").save(tmp_path / "b.png")
    page = ProtectPage()
    add_and_wait(page, [*pdfs(tmp_path, 2), tmp_path / "b.png"])
    give(page, "first password", 0)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: pytest.fail("a folder was asked for"))
    assert page.action_button.isEnabled()
    page.action_button.click()
    assert len(warnings) == 1 and "file2.pdf: No password\nb.png: Only PDFs" in warnings[0] and "file1" not in warnings[0]


def test_a_long_list_of_files_without_a_password_is_cut_short():
    text = prompts.named([(f"{number}.pdf", "No password") for number in range(20)])
    assert text.splitlines()[-2:] == ["14.pdf: No password", "and 5 more"]


def test_groups_and_single_passwords_are_saved_as_copies(tmp_path, monkeypatch):
    sources, out = pdfs(tmp_path, 10), tmp_path / "out"
    out.mkdir()
    before = [path.read_bytes() for path in sources]
    page = ProtectPage()
    add_and_wait(page, sources)
    give(page, "group of three", 0, 1, 2)
    give(page, "group of two", 3, 4)
    for index in range(5, 10):
        give(page, f"own password {index}", index)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(out))
    opened = []
    monkeypatch.setattr(ProtectPage, "protect_dialog", lambda self, folder, real=ProtectPage.protect_dialog: (
        opened.append(real(self, folder)) or type("Shown", (), {"exec": staticmethod(lambda: run_dialog(opened[-1])),
                                                                "exec_": staticmethod(lambda: run_dialog(opened[-1]))})))
    page.action_button.click()
    expected = ["group of three"] * 3 + ["group of two"] * 2 + [f"own password {index}" for index in range(5, 10)]
    for number, password in enumerate(expected, 1):
        assert opens_with(out / f"file{number}_protected.pdf", password)
    assert [path.read_bytes() for path in sources] == before
    dialog, = opened
    assert dialog.title.text() == "Protect complete"
    assert "Saved 10 of 10 file(s) in out." in dialog.message.text() and "only the new copies" in dialog.message.text()
    assert column(page.files, "status") == ["Locked"] * 10
    assert not dialog.details.isVisibleTo(dialog) and "group of" not in dialog.message.text()


def test_originals_are_replaced_only_after_a_warning_and_can_be_changed_again(tmp_path, monkeypatch):
    first, second = pdfs(tmp_path, 2)
    locked = lock(tmp_path / "locked.pdf", second, "old")
    page = ProtectPage()
    assert not page.replace.isChecked()
    add_and_wait(page, [first])
    unlock_row(page, locked, "old")
    page.replace.setChecked(True)
    give(page, "new password", 0)
    select(page, 1)
    page.remove_password.click()
    asked = []
    monkeypatch.setattr(prompts, "confirm_replace_originals", lambda parent, count, locked: asked.append((count, locked)) or False)
    before = first.read_bytes(), locked.read_bytes()
    page.start()
    assert asked == [(2, 1)] and (first.read_bytes(), locked.read_bytes()) == before
    dialog = page.protect_dialog(None)
    run_dialog(dialog)
    assert opens_with(first, "new password") and not PdfReader(locked).is_encrypted
    assert "in place of the originals" in dialog.message.text()
    assert column(page.files, "status") == ["Locked", "Password removed"]
    assert column(page.files, "password") == ["Own password", "Not set"]
    give(page, "newer password", 0, 1)
    run_dialog(page.protect_dialog(None))
    assert opens_with(first, "newer password") and opens_with(locked, "newer password")


def test_an_original_listed_twice_is_not_replaced(tmp_path, warnings, monkeypatch):
    source, = pdfs(tmp_path, 1)
    page = ProtectPage()
    add_and_wait(page, [source, source])
    give(page, "first password", 0)
    give(page, "second password", 1)
    page.replace.setChecked(True)
    monkeypatch.setattr(prompts, "confirm_replace_originals", lambda *args: pytest.fail("the warning came too early"))
    assert not page.confirm()
    assert len(warnings) == 1 and "file1.pdf: listed more than once" in warnings[0]
    page.replace.setChecked(False)
    assert page.confirm()


def test_a_file_that_fails_is_named_and_the_others_are_saved(tmp_path):
    sources, out = pdfs(tmp_path, 3), tmp_path / "out"
    out.mkdir()
    page = ProtectPage()
    add_and_wait(page, sources)
    give(page, "same password", 0, 1, 2)
    sources[1].unlink()
    dialog = page.protect_dialog(out)
    run_dialog(dialog)
    assert sorted(path.name for path in out.iterdir()) == ["file1_protected.pdf", "file3_protected.pdf"]
    assert "Saved 2 of 3" in dialog.message.text() and dialog.details.toPlainText() == "file2.pdf: File not found"
    assert column(page.files, "status") == ["Locked", "File not found", "Locked"]


def test_cancelling_keeps_the_finished_files_and_no_partial_ones(tmp_path, monkeypatch):
    sources, out = pdfs(tmp_path, 3), tmp_path / "out"
    out.mkdir()
    page = ProtectPage()
    add_and_wait(page, sources)
    give(page, "same password", 0, 1, 2)
    dialog = page.protect_dialog(out)
    real = engine.protect_file

    def second_one_is_cancelled(source, folder, cancelled):
        if source.path.name == "file2.pdf":
            dialog.worker.request_cancel()
        return real(source, folder, cancelled)

    monkeypatch.setattr(engine, "protect_file", second_one_is_cancelled)
    run_dialog(dialog)
    assert [path.name for path in out.iterdir()] == ["file1_protected.pdf"]
    assert dialog.title.text() == "Cancelled" and "2 file(s) were not processed" in dialog.message.text()


def test_passwords_are_shown_and_saved_only_when_asked_for(tmp_path, monkeypatch):
    sources, out = pdfs(tmp_path, 2), tmp_path / "out"
    out.mkdir()
    page = ProtectPage()
    add_and_wait(page, sources)
    give(page, "00123", 0)
    give(page, "=पासवर्ड", 1)
    dialog = page.protect_dialog(out)
    run_dialog(dialog)
    assert dialog.details.toPlainText() == "" and len(list(out.iterdir())) == 2
    show = buttons(dialog)["Show passwords"]
    show.click()
    assert dialog.details.toPlainText() == "file1_protected.pdf: 00123\nfile2_protected.pdf: =पासवर्ड"
    assert show.text() == "Hide passwords" and dialog.details.isVisibleTo(dialog)
    show.click()
    assert dialog.details.toPlainText() == "" and not dialog.details.isVisibleTo(dialog)
    target = tmp_path / "list.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    monkeypatch.setattr(prompts, "confirm_password_list", lambda parent: False)
    buttons(dialog)["Save list…"].click()
    assert not target.exists()
    monkeypatch.setattr(prompts, "confirm_password_list", lambda parent: True)
    buttons(dialog)["Save list…"].click()
    assert target.read_text(encoding="utf-8-sig") == "file1_protected.pdf\t00123\nfile2_protected.pdf\t=पासवर्ड\n"


def test_a_result_without_locked_files_offers_no_passwords(tmp_path):
    plain, = pdfs(tmp_path, 1)
    page = ProtectPage()
    unlock_row(page, lock(tmp_path / "locked.pdf", plain, "old"), "old")
    select(page, 0)
    page.remove_password.click()
    dialog = page.protect_dialog(tmp_path)
    run_dialog(dialog)
    assert not PdfReader(tmp_path / "locked_unlocked.pdf").is_encrypted
    assert "Show passwords" not in buttons(dialog) and "only the new copies" not in dialog.message.text()


def test_passwords_are_never_written_to_the_settings(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    written = []
    monkeypatch.setattr(QSettings, "setValue", lambda self, key, value: written.append((key, value)))
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 1))
    give(page, "secret password", 0)
    run_dialog(page.protect_dialog(tmp_path))
    assert "secret password" not in str(written)


@pytest.mark.parametrize("repaired", [False, True])
def test_a_damaged_original_is_not_replaced(tmp_path, warnings, monkeypatch, repaired):
    from test_compress import damaged, scan_pdf
    source = damaged(tmp_path / "bad.pdf", scan_pdf(tmp_path / "good.pdf", 1))
    page = ProtectPage()
    page.files.ask_repair = lambda parent, names: [repaired] * len(names)
    page.files.add_files([str(source)])
    wait_until(lambda: not page.files.pending() and column(page.files, "status")[0] in (
        ("No password",) if repaired else ("Needs repair", "No password")))
    assert page.files.damaged() == ["bad.pdf"]
    if repaired:
        give(page, "a long password", 0)
        page.replace.setChecked(True)
        monkeypatch.setattr(prompts, "confirm_replace_originals", lambda *args: pytest.fail("the warning came too early"))
        assert not page.confirm()
        assert len(warnings) == 1 and "bad.pdf: damaged" in warnings[0]
        page.replace.setChecked(False)
        assert page.confirm()


def test_an_original_open_in_another_program_stays_as_it_is(tmp_path):
    source, = pdfs(tmp_path, 1)
    before = source.read_bytes()
    page = ProtectPage()
    add_and_wait(page, [source])
    give(page, "a long password", 0)
    dialog = page.protect_dialog(None)
    with open(source, "rb"):
        run_dialog(dialog)
    assert dialog.title.text() == "Nothing was saved" and "open in another program" in dialog.details.toPlainText()
    assert source.read_bytes() == before and [path.name for path in tmp_path.iterdir()] == ["file1.pdf"]


def limit(page, *boxes):
    """Tick exactly these boxes in the Limits card."""
    for box in (page.block_print, page.block_copy, page.block_edit, page.allow_forms):
        box.setChecked(box in boxes)


def test_limits_are_set_for_the_selected_files_and_shown_in_the_list(tmp_path, warnings):
    page = ProtectPage()
    page.limit_selected.click()
    add_and_wait(page, pdfs(tmp_path, 4))
    page.limit_selected.click()
    assert warnings == ["Add files first.", "Select the files first."]
    assert column(page.files, "limits") == ["–"] * 4
    limit(page, page.block_print)
    select(page, 0)
    page.limit_selected.click()
    limit(page, page.block_print, page.block_copy, page.block_edit)
    select(page, 1)
    page.limit_selected.click()
    limit(page, page.block_edit, page.allow_forms)
    select(page, 2)
    page.limit_selected.click()
    assert column(page.files, "limits") == ["No print", "No print, copy, edit", "No edit (forms OK)", "–"]
    assert row(page.files, 1).toolTip(page.files.column("limits")) == "No print, copy, edit"
    assert column(page.files, "status") == ["No password"] * 4
    limit(page, page.block_copy)
    page.limit_all.click()
    assert column(page.files, "limits") == ["No copy"] * 4
    limit(page)
    select(page, 3)
    page.limit_selected.click()
    assert column(page.files, "limits")[2:] == ["No copy", "–"]


def test_forms_can_stay_open_only_while_editing_is_blocked():
    page = ProtectPage()
    assert not page.allow_forms.isEnabled()
    page.block_edit.setChecked(True)
    assert page.allow_forms.isEnabled() and page._ticked_limits() == {"edit", "forms"}
    page.allow_forms.setChecked(True)
    assert page._ticked_limits() == {"edit"}
    page.block_edit.setChecked(False)
    assert not page.allow_forms.isEnabled() and page._ticked_limits() == set()


def test_a_file_opens_without_a_password_only_when_it_is_marked_and_has_limits(tmp_path, warnings):
    page = ProtectPage()
    add_and_wait(page, pdfs(tmp_path, 2))
    select(page, 0)
    page.limits_only.click()
    assert warnings == ["Tick at least one limit."] and column(page.files, "password") == ["Not set"] * 2
    limit(page, page.block_print)
    page.limits_only.click()
    assert column(page.files, "password") == ["None", "Not set"]
    assert column(page.files, "limits") == ["No print", "–"] and column(page.files, "status") == ["Ready", "No password"]
    assert not page.confirm() and "file2.pdf: No password" in warnings[-1] and "file1" not in warnings[-1]
    limit(page)
    page.limit_selected.click()
    assert column(page.files, "password") == ["Not set"] * 2 and column(page.files, "status") == ["No password"] * 2


def test_limits_are_saved_with_one_owner_password_for_the_run(tmp_path, monkeypatch):
    from test_protect_tool import COPY, PRINT, allowed
    sources, out = pdfs(tmp_path, 3), tmp_path / "out"
    out.mkdir()
    page = ProtectPage()
    add_and_wait(page, sources)
    give(page, "opens the first", 0, 1)
    limit(page, page.block_print)
    page.limit_selected.click()
    select(page, 1)
    limit(page)
    page.limit_selected.click()
    select(page, 2)
    limit(page, page.block_copy)
    page.limits_only.click()
    dialog = page.protect_dialog(out)
    run_dialog(dialog)
    assert column(page.files, "status") == ["Locked", "Locked", "Limits set"]
    buttons(dialog)["Show passwords"].click()
    *files, owner_line = dialog.details.toPlainText().splitlines()
    assert files == ["file1_protected.pdf: opens the first", "file2_protected.pdf: opens the first",
                     "file3_protected.pdf: no password"]
    label, owner = owner_line.split(": ")
    assert label == "Owner password, lifts the limits" and len(owner) == 16
    assert not allowed(out / "file1_protected.pdf", "opens the first") & PRINT
    assert allowed(out / "file1_protected.pdf", owner) & PRINT
    assert allowed(out / "file2_protected.pdf", "opens the first") & PRINT
    assert not allowed(out / "file3_protected.pdf", "") & COPY and allowed(out / "file3_protected.pdf", owner) & COPY
    target = tmp_path / "list.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    monkeypatch.setattr(prompts, "confirm_password_list", lambda parent: True)
    buttons(dialog)["Save list…"].click()
    assert target.read_text(encoding="utf-8-sig").splitlines() == [
        "File\tPassword\tOwner password, lifts the limits", f"file1_protected.pdf\topens the first\t{owner}",
        "file2_protected.pdf\topens the first\t", f"file3_protected.pdf\t\t{owner}"]


def test_a_replaced_original_keeps_its_limits_in_the_list(tmp_path):
    from test_protect_tool import PRINT, allowed
    plain, other = pdfs(tmp_path, 2)
    locked = lock(tmp_path / "locked.pdf", other, "old")
    page = ProtectPage()
    add_and_wait(page, [plain])
    unlock_row(page, locked, "old")
    limit(page, page.block_print)
    select(page, 0, 1)
    page.limits_only.click()
    assert column(page.files, "password") == ["None", "Will be removed"]
    for _ in range(2):
        run_dialog(page.protect_dialog(None))
        assert column(page.files, "password") == ["None", "None"] and column(page.files, "limits") == ["No print"] * 2
        assert not allowed(plain, "") & PRINT and not allowed(locked, "") & PRINT
