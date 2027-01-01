import subprocess

import pytest
from PIL import Image
from PySide6.QtWidgets import QDialog, QLineEdit
from pypdf import PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions as Rights
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NullObject, NumberObject

from doculoom import engine
from doculoom.engine import compress
from doculoom.ui import prompts, workers
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.convert_page import ConvertPage
from doculoom.ui.file_list import ASKED, NAME, FileList
from doculoom.ui.merge_page import MergePage
from doculoom.ui.pages_page import PagesPage
from doculoom.ui.protect_page import ProtectPage
from test_compress import cut, photo, scan_pdf
from test_gui import add_and_wait, make_pdf, row, run_dialog, wait_until


def lock(path, source, password, algorithm="AES-256", blocked=0):
    writer = PdfWriter(clone_from=source)
    writer.encrypt(password, owner_password="owner", algorithm=algorithm, permissions_flag=Rights.all() & ~blocked)
    writer.write(path)
    return path


def locked_scan(tmp_path, password="secret", pages=2, algorithm="AES-256"):
    return lock(tmp_path / "locked.pdf", scan_pdf(tmp_path / "plain.pdf", pages), password, algorithm)


@pytest.mark.parametrize("algorithm", ["AES-256", "AES-128", "RC4-128"])
def test_open_pdf_accepts_the_password_and_reports_a_wrong_one(tmp_path, algorithm):
    make_pdf(tmp_path / "plain.pdf", 2)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret", algorithm)
    assert engine.inspect(source, "secret") == 2
    with pytest.raises(engine.PasswordError, match="password protected"):
        engine.inspect(source)
    with pytest.raises(engine.PasswordError, match="Wrong password"):
        engine.inspect(source, "nope")


def test_restricted_file_is_marked(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "")
    assert engine.pdf_features(source) == {"restricted"}


@pytest.mark.parametrize("algorithm", ["AES-256", "AES-128", "RC4-128"])
@pytest.mark.parametrize("password", ["secret", "owner"])
@pytest.mark.parametrize("blocked", [Rights.PRINT, Rights.EXTRACT, Rights.MODIFY, Rights.FILL_FORM_FIELDS])
def test_limited_file_is_marked_when_opened_with_a_password(tmp_path, algorithm, password, blocked):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret", algorithm, blocked)
    assert engine.pdf_features(source, password) == {"restricted"}


@pytest.mark.parametrize("password", ["secret", "owner"])
def test_locked_file_without_limits_is_not_marked(tmp_path, password):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret")
    assert engine.pdf_features(source, password) == set()


def test_merge_unlocks_files_with_different_passwords(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 2)
    a = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "first")
    b = lock(tmp_path / "b.pdf", tmp_path / "plain.pdf", "गामा")
    out = tmp_path / "out.pdf"
    result = engine.merge([engine.Source(a, password="first"), engine.Source(b, password="गामा")], out)
    assert (result.pages, result.skipped) == (4, [])
    assert not PdfReader(out).is_encrypted


def test_password_is_not_shown_when_a_source_is_printed():
    assert "secret" not in repr(engine.Source("a.pdf", password="secret"))


@pytest.mark.parametrize("password,algorithm", [("secret", "AES-256"), ("pässwörd", "AES-128"), ("pässwörd", "RC4-128")])
def test_compress_a_protected_file_without_putting_the_password_on_any_command_line(
        tmp_path, monkeypatch, password, algorithm):
    source = locked_scan(tmp_path, password, algorithm=algorithm)
    commands, real = [], subprocess.Popen

    def record(command, *args, **kwargs):
        commands.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", record)
    pages = []
    result = engine.compress_file(engine.Source(source, password=password), tmp_path,
                                  engine.Compression(100, 60), tmp_path, pages.append)
    assert result.status == "saved" and pages == [1, 2]
    assert len(PdfReader(result.destination).pages) == 2
    assert not any(password in part for command in commands for part in command)


def test_ghostscript_rejects_a_wrong_password(tmp_path):
    source = locked_scan(tmp_path)
    with pytest.raises(engine.PasswordError, match="Wrong password"):
        compress.compress_pdf(source, tmp_path, engine.Compression(100, 60), password="nope")


def test_repair_and_check_of_a_protected_file(tmp_path):
    source = locked_scan(tmp_path)
    assert engine.looks_damaged(source, password="secret") is False
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(source.read_bytes().replace(b"\n", b"\n" + b"% padding\n" * 30, 1))
    fixed = tmp_path / "fixed.pdf"
    assert engine.repair_pdf(bad, fixed, password="secret") == "repaired"
    assert engine.inspect(fixed) == 2


def test_preview_of_a_protected_file(tmp_path):
    source = locked_scan(tmp_path, pages=1)
    out = tmp_path / "page.png"
    engine.render_first_page(source, out, 120, 170, password="secret")
    assert out.stat().st_size > 1000


def test_protected_file_in_a_folder_with_spaces_and_non_latin_name(tmp_path):
    folder = tmp_path / "नया folder (1)"
    folder.mkdir()
    source = lock(folder / "फ़ाइल 50%.pdf", scan_pdf(tmp_path / "plain.pdf", 1), "secret")
    out = tmp_path / "page.png"
    engine.render_first_page(source, out, 120, 170, password="secret")
    assert out.stat().st_size > 1000


@pytest.mark.parametrize("password", ["", "secret"])
@pytest.mark.parametrize("name", ["हिंदी रिपोर्ट", "comma, semi; (1)", "x" * 120 + "/" + "y" * 120])
def test_ghostscript_opens_awkward_paths(tmp_path, name, password):
    folder = tmp_path / name
    folder.mkdir(parents=True)
    source = scan_pdf(tmp_path / "plain.pdf", 1)
    if password:
        source = lock(folder / "f.pdf", source, password)
    else:
        source = source.rename(folder / "f.pdf")
    out = tmp_path / "page.png"
    engine.render_first_page(source, out, 120, 170, password=password)
    assert out.stat().st_size > 1000
    assert source.exists()


def answering(*answers):
    """Return a stand-in for the password dialog and the list of names it was asked about."""
    asked, replies = [], list(answers)

    def ask(parent, files):
        asked.append([name for name, _ in files])
        reply = replies.pop(0) if replies else None
        return [reply] * len(files)

    return ask, asked


def test_skipped_file_stays_marked_and_its_status_reopens_the_dialog(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 2)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret")
    files = FileList()
    files.ask_passwords, asked = answering(None, "secret")
    files.add_files([str(source)])
    wait_until(lambda: asked)
    item, status = row(files, 0), files.column("status")
    assert item.text(status) == "Password needed"
    assert files.sources() == [] and files.unusable() == [("a.pdf", "Password needed")]
    files.tree.itemClicked.emit(item, status)
    wait_until(lambda: item.text(status) == "Ready")
    assert asked == [["a.pdf"], ["a.pdf"]]
    assert item.text(files.column("pages")) == "All pages"
    assert [source.password for source in files.sources()] == ["secret"]


def test_unlocked_file_merges(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 2)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret")
    page = MergePage()
    page.files.ask_passwords, _ = answering("secret")
    add_and_wait(page, [source])
    wait_until(lambda: page.files.sources())
    out = tmp_path / "out.pdf"
    run_dialog(page.merge_dialog(out, None))
    assert len(PdfReader(out).pages) == 2 and not PdfReader(out).is_encrypted


def test_unlocked_file_compresses_and_previews(tmp_path):
    source = locked_scan(tmp_path, pages=1)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    page.files.ask_passwords, _ = answering("secret")
    add_and_wait(page, [source])
    wait_until(lambda: page.files.sources())
    run_dialog(page.compress_dialog(out))
    assert (out / "locked_compressed.pdf").exists()
    assert workers.render_preview(str(source), "pdf", 1.0, "secret") is not None


def unlock_in(dialog, *texts):
    for field, text in zip(dialog.fields, texts):
        field.setText(text)
    dialog.unlock_button.click()
    wait_until(lambda: dialog.unlock_button.isEnabled())


def test_dialog_reports_a_wrong_password_and_allows_a_retry(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 1)
    a = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "first")
    b = lock(tmp_path / "b.pdf", tmp_path / "plain.pdf", "second")
    dialog = prompts.PasswordDialog(None, [("a.pdf", str(a)), ("b.pdf", str(b))])
    assert not dialog.use_all.isChecked()
    assert dialog.fields[0].echoMode() == QLineEdit.EchoMode.Password
    dialog.reveal.setChecked(True)
    assert dialog.fields[0].echoMode() == QLineEdit.EchoMode.Normal
    unlock_in(dialog, "first", "nope")
    assert dialog.passwords == ["first", None]
    assert dialog.errors[1].text() == "Wrong password" and not dialog.fields[0].isEnabled()
    unlock_in(dialog, "first", "second")
    assert dialog.passwords == ["first", "second"]
    assert dialog.result() == QDialog.DialogCode.Accepted


@pytest.mark.parametrize("use_all,expected", [(True, ["same", "same"]), (False, ["same", None])])
def test_dialog_reuses_a_password_only_when_asked(tmp_path, use_all, expected):
    make_pdf(tmp_path / "plain.pdf", 1)
    files = [(name, str(lock(tmp_path / name, tmp_path / "plain.pdf", "same"))) for name in ("a.pdf", "b.pdf")]
    dialog = prompts.PasswordDialog(None, files)
    dialog.use_all.setChecked(use_all)
    unlock_in(dialog, "same", "")
    assert dialog.passwords == expected
    assert dialog.errors[1].text() == ("Unlocked" if use_all else "")


def test_restricted_file_is_listed_and_confirmed(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "")
    files = FileList()
    files.add_files([str(source)])
    wait_until(lambda: files.pending() == 0)
    assert row(files, 0).text(files.column("status")) == "Restricted"
    assert files.risks() == ([], ["a.pdf"])


@pytest.mark.parametrize("page_type", [MergePage, CompressPage, PagesPage, ConvertPage, ProtectPage])
@pytest.mark.parametrize("blocked, warned", [(Rights.PRINT, ["a.pdf"]), (0, [])])
def test_every_tool_warns_about_the_limits_of_an_unlocked_file(tmp_path, monkeypatch, page_type, blocked, warned):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret", blocked=blocked)
    page = page_type()
    if page_type is PagesPage:
        page.operation.setCurrentIndex(page.operation.findData("rotate"))
    if page_type is ConvertPage:
        page.format.setCurrentIndex(page.format.findData("docx"))
    files = page.files
    files.ask_passwords = lambda parent, entries: ["secret"]
    files.add_files([str(source)])
    wait_until(lambda: files.pending() == 0 and files.sources())
    if page_type is ProtectPage:
        files.give_passwords(files.password_rows(), lambda: "New-Pass 1")
    asked = []
    monkeypatch.setattr(prompts, "warn", lambda parent, title, text: pytest.fail(text))
    monkeypatch.setattr(prompts, "confirm_risks", lambda parent, signed, restricted: asked.append(restricted) or False)
    page.confirm()
    assert asked == [warned]


def test_repair_of_a_protected_file_asks_for_the_password(tmp_path):
    source = locked_scan(tmp_path, pages=1)
    result = workers.repair_file(source, tmp_path / "fixed.pdf", lambda: False)
    assert (result.message, result.locked) == ("Password needed", True)
    wrong = workers.repair_file(source, tmp_path / "fixed.pdf", lambda: False, "nope")
    assert (wrong.message, wrong.locked) == ("Wrong password", True)


def test_removing_a_row_deletes_its_repaired_copy(tmp_path):
    bad = cut(tmp_path / "bad.pdf", scan_pdf(tmp_path / "good.pdf", 4), 0.6)
    files = FileList()
    files.ask_repair = lambda parent, names: [True]
    files.add_files([str(bad)])
    status = files.column("status")
    wait_until(lambda: row(files, 0).text(status) == "Partly repaired")
    copy = files.sources()[0].path
    assert copy.exists()
    files.clear()
    assert not copy.exists()


def opens_only_with(path, password):
    reader = PdfReader(path)
    assert reader.is_encrypted and not PdfReader(path).decrypt("")
    assert reader.decrypt(password)
    assert reader.trailer["/Encrypt"]["/V"] == 5
    return reader


def test_merge_output_is_encrypted_and_keeps_bookmarks(tmp_path):
    make_pdf(tmp_path / "a.pdf", 2)
    out = tmp_path / "out.pdf"
    engine.merge([engine.Source(tmp_path / "a.pdf")], out, password="new")
    reader = opens_only_with(out, "new")
    assert len(reader.pages) == 2 and [item.title for item in reader.outline] == ["a"]


@pytest.mark.parametrize("smaller", [True, False])
def test_protected_compression_is_saved_even_when_not_smaller(tmp_path, smaller):
    source = tmp_path / "a.pdf"
    scan_pdf(source, 2) if smaller else make_pdf(source, 2)
    out, work = tmp_path / "out", tmp_path / "work"
    out.mkdir(), work.mkdir()
    before = source.read_bytes()
    result = engine.compress_file(engine.Source(source), out, engine.Compression(100, 60), work, output_password="new")
    assert result.status == "saved" and result.size == result.destination.stat().st_size
    assert len(opens_only_with(result.destination, "new").pages) == 2
    assert source.read_bytes() == before
    assert list(work.iterdir()) == []


def test_locked_source_that_cannot_shrink_gets_the_new_password(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "old")
    out = tmp_path / "out"
    out.mkdir()
    result = engine.compress_file(engine.Source(source, password="old"), out, engine.Compression(100, 60),
                                  tmp_path, output_password="new")
    opens_only_with(result.destination, "new")


def test_images_are_protected_only_when_converted_to_pdf(tmp_path):
    source = tmp_path / "photo.jpg"
    photo((2000, 1500)).save(source, quality=95)
    kept = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(100, 60), tmp_path,
                                output_password="new")
    with Image.open(kept.destination) as image:
        assert image.format == "JPEG"
    converted = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(100, 60, image_output="pdf"),
                                     tmp_path, output_password="new")
    opens_only_with(converted.destination, "new")


def test_keeping_a_result_above_the_target_still_protects_it(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 1)
    result = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(150, 75, target_bytes=1000),
                                  tmp_path, output_password="new")
    assert result.status == "missed" and not result.destination.exists()
    staged = result.staged
    engine.keep(result, "new")
    opens_only_with(result.destination, "new")
    assert not staged.exists()


@pytest.mark.parametrize("page_class", [MergePage, CompressPage])
@pytest.mark.parametrize("first,second,message", [
    ("", "", "Enter a password for the output."), ("a", "b", "The passwords do not match."),
])
def test_output_password_must_be_entered_twice(monkeypatch, page_class, first, second, message):
    shown = []
    monkeypatch.setattr(prompts, "warn", lambda parent, title, text: shown.append(text))
    page = page_class()
    page.protect.enabled.setChecked(True)
    page.protect.password.setText(first)
    page.protect.confirm.setText(second)
    assert page.confirm() is False
    assert shown == [message]


def protect(page, password="new"):
    page.protect.enabled.setChecked(True)
    page.protect.password.setText(password)
    page.protect.confirm.setText(password)


@pytest.mark.parametrize("target", [0, 0.1])
@pytest.mark.parametrize("keep", [True, False])
def test_merge_page_protects_a_compressed_result(tmp_path, monkeypatch, target, keep):
    monkeypatch.setattr(prompts, "ask_keep", lambda *args: keep)
    source = scan_pdf(tmp_path / "a.pdf", 6)
    out = tmp_path / "pass0.pdf"
    page = MergePage()
    protect(page)
    page.settings.compression.level.setCurrentText("Strong")
    page.settings.compression.target.setValue(target)
    add_and_wait(page, [source])
    dialog = page.merge_dialog(out, page.settings.compression.settings())
    run_dialog(dialog)
    assert len(opens_only_with(out, "new").pages) == 6
    compressed = not target or keep
    assert (out.stat().st_size < source.stat().st_size / 2) is compressed
    assert not list(tmp_path.glob("*.part"))


def test_compress_page_protects_pdfs_and_names_unprotected_images(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 1)
    picture = tmp_path / "photo.jpg"
    photo((2000, 1500)).save(picture, quality=95)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    protect(page)
    add_and_wait(page, [source, picture])
    dialog = page.compress_dialog(out)
    run_dialog(dialog)
    opens_only_with(out / "a_compressed.pdf", "new")
    assert "photo.jpg: saved without a password" in dialog.details.toPlainText()
    assert "a.pdf: saved without a password" not in dialog.details.toPlainText()


@pytest.mark.parametrize("fields", [None, [NumberObject(1)]])
def test_malformed_form_data_does_not_stop_a_merge(tmp_path, fields):
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.root_object[NameObject("/AcroForm")] = NullObject() if fields is None else DictionaryObject(
        {NameObject("/Fields"): ArrayObject(fields)})
    writer.write(tmp_path / "a.pdf")
    assert engine.merge([engine.Source(tmp_path / "a.pdf")], tmp_path / "out.pdf").pages == 1


def test_removing_the_last_busy_row_still_asks_for_passwords(tmp_path):
    make_pdf(tmp_path / "plain.pdf", 1)
    source = lock(tmp_path / "a.pdf", tmp_path / "plain.pdf", "secret")
    other = scan_pdf(tmp_path / "slow.pdf", 1)
    files = FileList()
    files.ask_passwords, asked = answering(None)
    files.add_files([str(source)])
    wait_until(lambda: asked)
    row(files, 0).setData(NAME, ASKED, False)
    asked.clear()
    files.add_files([str(other)])
    row(files, 1).setSelected(True)
    files.remove_selected()
    wait_until(lambda: asked)
    assert asked == [["a.pdf"]]
