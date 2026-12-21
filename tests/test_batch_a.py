"""Regression tests for the data safety, privacy, and interface findings of the break-it pass."""
import ctypes
import socket
import subprocess
import threading
import time
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject

from doculoom import engine
from doculoom.engine import ghostscript, kinds, office, protect
from doculoom.ui import prompts, workers
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.convert_page import ConvertPage
from doculoom.ui.file_list import LEVEL, NAME, PAGES_COLUMN, STATUS, FileList
from doculoom.ui.main_window import MainWindow
from doculoom.ui.merge_page import MergePage
from doculoom.ui.progress_dialog import RESULT_PAGE, ProgressDialog
from test_compress import scan_pdf
from test_gui import add_and_wait, make_docx, make_pdf, row, run_dialog, wait_until
from test_password import protect as set_output_password


def nested_form_pdf(path, depth=20000):
    """A PDF whose page draws form XObjects nested deeper than Python can copy."""
    writer = PdfWriter()
    page = writer.add_blank_page(100, 100)
    inner = None
    for _ in range(depth):
        form = StreamObject()
        form.set_data(b"0 0 1 rg 1 1 5 5 re f" + (b" /F0 Do" if inner is not None else b""))
        form.update({
            NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(100), NumberObject(100)]),
            NameObject("/Resources"): DictionaryObject(
                {NameObject("/XObject"): DictionaryObject({NameObject("/F0"): inner})} if inner is not None else {}),
        })
        inner = writer._add_object(form)
    content = StreamObject()
    content.set_data(b"/F0 Do")
    page[NameObject("/Contents")] = writer._add_object(content)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/F0"): inner})})
    writer.write(path)


# 1 and A-low-1: names typed in the save dialog


def test_save_name_without_pdf_keeps_the_typed_name_and_asks_before_replacing(tmp_path, monkeypatch):
    (tmp_path / "Q1.pdf").write_bytes(b"other file")
    (tmp_path / "Q1.final.pdf").write_bytes(b"older result")
    asked = []
    monkeypatch.setattr(prompts, "ask_replace", lambda parent, path, reason: (asked.append(path), False)[1])
    page = MergePage()
    assert page.output_path(str(tmp_path / "Q1.final")) is None
    assert asked == [tmp_path / "Q1.final.pdf"]
    assert (tmp_path / "Q1.pdf").read_bytes() == b"other file"
    monkeypatch.setattr(prompts, "ask_replace", lambda *args: True)
    assert page.output_path(str(tmp_path / "Q1.final")) == tmp_path / "Q1.final.pdf"
    assert page.output_path(str(tmp_path / "fresh")) == tmp_path / "fresh.pdf"
    assert page.output_path("") is None


def test_save_name_that_is_a_pdf_is_left_to_the_save_dialog(tmp_path, monkeypatch):
    (tmp_path / "x.pdf").write_bytes(b"x")
    monkeypatch.setattr(prompts, "ask_replace", lambda *args: pytest.fail("asked twice"))
    assert MergePage().output_path(str(tmp_path / "x.pdf")) == tmp_path / "x.pdf"


def test_merging_into_one_of_the_inputs_names_it(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 1)
    make_pdf(tmp_path / "b.pdf", 1)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf", tmp_path / "b.pdf"])
    reasons = []
    monkeypatch.setattr(prompts, "ask_replace", lambda parent, path, reason: (reasons.append(reason), False)[1])
    assert page.output_path(str(tmp_path / "b.pdf")) is None
    assert "b.pdf" in reasons[0] and "being merged" in reasons[0]
    assert page.output_path(str(tmp_path / "c.pdf")) == tmp_path / "c.pdf"


# 2: failed and cancelled jobs clean up


def run_to_end(dialog):
    dialog.start()
    wait_until(lambda: dialog.pages.currentIndex() == RESULT_PAGE or not dialog.running)


def test_failed_protected_merge_leaves_no_unprotected_copy(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 4)
    page = MergePage()
    page.settings.compression.level.setCurrentText("Strong")
    set_output_password(page)
    add_and_wait(page, [source])
    out = tmp_path / "missing folder" / "out.pdf"
    dialog = page.merge_dialog(out, page.settings.compression.settings())
    staging = Path(dialog.worker.staging.name)
    run_dialog(dialog)
    assert dialog.title.text() == "Merge failed"
    assert "Output folder not found" in dialog.message.text()
    assert not staging.exists()


def test_cancelled_protected_merge_removes_its_staging_folder(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 4)
    page = MergePage()
    page.settings.compression.level.setCurrentText("Strong")
    set_output_password(page)
    add_and_wait(page, [source])
    dialog = page.merge_dialog(tmp_path / "out.pdf", page.settings.compression.settings())
    staging = Path(dialog.worker.staging.name)
    dialog.worker.request_cancel()
    dialog.start()
    wait_until(lambda: not dialog.running)
    assert not staging.exists()
    assert not (tmp_path / "out.pdf").exists()


def test_failed_compress_names_the_output_folder_and_cleans_up(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 2)
    page = CompressPage()
    add_and_wait(page, [source])
    dialog = page.compress_dialog(tmp_path / "nowhere")
    staging = Path(dialog.worker.staging.name)
    run_dialog(dialog)
    assert "Output folder not found" in dialog.details.toPlainText()
    assert dialog.title.text() == "Nothing was saved"
    assert not staging.exists()


def test_finished_progress_dialog_is_deleted(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    dialog = page.merge_dialog(tmp_path / "out.pdf", None)
    QTimer.singleShot(30, lambda: poll())
    done = []

    def poll():
        if dialog.pages.currentIndex() == RESULT_PAGE:
            dialog.close_button.click()
        else:
            QTimer.singleShot(30, poll)

    destroyed = []
    dialog.destroyed.connect(lambda: destroyed.append(True))
    dialog.exec()
    done.append(True)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert destroyed


# 3: vanished or locked files


def test_missing_file_is_not_left_checking(tmp_path):
    result = workers.check_file(tmp_path / "gone.pdf", read_through=False)
    assert (result.level, result.message) == ("error", "File not found")
    result = workers.check_file(tmp_path / "gone.png")
    assert result.message == "File not found"


def hold_open(path):
    """Open a file with no sharing so other programs cannot read it, and return a closer."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    return lambda: kernel.CloseHandle(ctypes.c_void_p(handle))


def test_locked_file_says_so(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    release = hold_open(tmp_path / "a.pdf")
    try:
        assert workers.check_file(tmp_path / "a.pdf").message == "File is locked or access is denied"
    finally:
        release()


def test_check_that_raises_still_ends_the_row(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 1)

    def broken(*args, **kwargs):
        raise OSError("disk went away")

    monkeypatch.setattr(workers, "check_file", broken)
    files = FileList()
    files.add_files([str(tmp_path / "a.pdf")])
    wait_until(lambda: files.pending() == 0)
    assert row(files, 0).text(STATUS) != "Checking…"
    assert row(files, 0).data(NAME, LEVEL) == "error"


def test_file_deleted_while_the_password_is_asked(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 1, password="pw")
    files = FileList()
    files.ask_passwords = lambda parent, entries: (Path(entries[0][1]).unlink(), ["pw"])[1]
    files.add_files([str(tmp_path / "a.pdf")])
    wait_until(lambda: files.pending() == 0 and row(files, 0).text(STATUS) != "Password needed")
    wait_until(lambda: row(files, 0).text(STATUS) not in ("Checking…", "Password needed"))
    assert row(files, 0).text(STATUS) == "File not found"


# 4: repair cancel and Ghostscript scratch folder


def test_cancelled_repair_deletes_the_partial_copy(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 3)
    out = tmp_path / "repaired.pdf"
    monkeypatch.setattr(ghostscript, "has_ink", lambda *args: (_ for _ in ()).throw(engine.Cancelled()))
    with pytest.raises(engine.Cancelled):
        ghostscript.repair_pdf(tmp_path / "a.pdf", out)
    assert not out.exists()


def test_repair_that_fails_deletes_the_partial_copy(tmp_path):
    (tmp_path / "junk.pdf").write_bytes(b"%PDF-1.4 junk")
    out = tmp_path / "repaired.pdf"
    out.write_bytes(b"partial")
    with pytest.raises(engine.ConversionError):
        ghostscript.repair_pdf(tmp_path / "junk.pdf", out)
    assert not out.exists()


def test_ghostscript_gets_its_own_temp_folder_and_removes_it(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 1)
    seen = []
    real = subprocess.Popen

    def spy(command, **kwargs):
        seen.append(Path(kwargs["env"]["TEMP"]))
        assert kwargs["env"]["TMP"] == kwargs["env"]["TEMP"]
        return real(command, **kwargs)

    monkeypatch.setattr(ghostscript.subprocess, "Popen", spy)
    ghostscript.run(["-sDEVICE=nullpage"], tmp_path / "a.pdf")
    assert len(seen) == 1 and seen[0].name and not seen[0].exists()


def test_killed_ghostscript_leaves_no_scratch_folder(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 30)
    seen = []
    real = subprocess.Popen
    monkeypatch.setattr(ghostscript.subprocess, "Popen",
                        lambda command, **kwargs: (seen.append(Path(kwargs["env"]["TEMP"])), real(command, **kwargs))[1])
    with pytest.raises(engine.Cancelled):
        ghostscript.run(["-sDEVICE=pdfwrite", f"-sOutputFile={tmp_path / 'o.pdf'}"], tmp_path / "a.pdf",
                        cancelled=lambda: True)
    assert seen and not seen[0].exists()


# 13: no network from Office files


def listener():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(50)
    hits = []

    def serve():
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            client.settimeout(0.5)
            try:
                hits.append(client.recv(300).split(b"\r\n")[0])
            except OSError:
                hits.append(b"")
            client.close()

    threading.Thread(target=serve, daemon=True).start()
    return server, hits


RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def linked_docx(path, base):
    document = (
        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        f'xmlns:r="{RELS}" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body><w:p><w:r><w:t>hello</w:t></w:r></w:p>'
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="x"/><a:graphic>'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:nvPicPr>'
        '<pic:cNvPr id="0" name="x"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:link="rIdImg"/><a:stretch>'
        '<a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/>'
        '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
        '</wp:inline></w:drawing></w:r></w:p><w:p><w:hyperlink r:id="rIdLink"><w:r><w:t>link</w:t></w:r></w:hyperlink>'
        '</w:p></w:body></w:document>'
    )
    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/></Types>')
        z.writestr("_rels/.rels", f'<?xml version="1.0"?><Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{RELS}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", document)
        z.writestr("word/settings.xml", f'<?xml version="1.0"?><w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="{RELS}"><w:attachedTemplate r:id="rIdTpl"/></w:settings>')
        z.writestr("word/_rels/settings.xml.rels", f'<?xml version="1.0"?><Relationships xmlns="{rel}"><Relationship Id="rIdTpl" Type="{RELS}/attachedTemplate" Target="{base}/template.dotm" TargetMode="External"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", f'<?xml version="1.0"?><Relationships xmlns="{rel}"><Relationship Id="rIdImg" Type="{RELS}/image" Target="{base}/linked-image.png" TargetMode="External"/><Relationship Id="rIdLink" Type="{RELS}/hyperlink" Target="{base}/hyperlink" TargetMode="External"/></Relationships>')


def linked_xlsx(path, base):
    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", f'<?xml version="1.0"?><Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{RELS}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="{RELS}"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets><calcPr fullCalcOnLoad="1"/></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", f'<?xml version="1.0"?><Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{RELS}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="str"><f>WEBSERVICE("{base}/webservice")</f><v>cached</v></c></row></sheetData></worksheet>')


def test_neutralised_copy_has_no_external_targets_but_keeps_hyperlinks(tmp_path):
    linked_docx(tmp_path / "a.docx", "http://127.0.0.1:9")
    copy = office.neutralise(tmp_path / "a.docx", tmp_path)
    assert copy != tmp_path / "a.docx"
    with zipfile.ZipFile(copy) as z:
        text = b"".join(z.read(name) for name in z.namelist() if name.endswith(".rels"))
        assert b"linked-image" not in text and b"template.dotm" not in text
        assert b"hyperlink" in text
        assert z.read("word/document.xml") == zipfile.ZipFile(tmp_path / "a.docx").read("word/document.xml")
    plain = tmp_path / "plain.docx"
    with zipfile.ZipFile(plain, "w") as z:
        z.writestr("word/document.xml", "<x/>")
    assert office.neutralise(plain, tmp_path) == plain
    (tmp_path / "bad.docx").write_bytes(b"not a zip")
    assert office.neutralise(tmp_path / "bad.docx", tmp_path) == tmp_path / "bad.docx"


def test_web_formula_is_replaced_by_its_cached_value(tmp_path):
    linked_xlsx(tmp_path / "a.xlsx", "http://127.0.0.1:9")
    with zipfile.ZipFile(office.neutralise(tmp_path / "a.xlsx", tmp_path)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml")
        assert b"WEBSERVICE" not in sheet and b"cached" in sheet
        assert b"fullCalcOnLoad" not in z.read("xl/workbook.xml")


@pytest.mark.parametrize("name, make, target", [
    ("a.docx", linked_docx, "pdf"), ("a.docx", linked_docx, "docx"), ("a.xlsx", linked_xlsx, "pdf"),
    ("a.xlsx", linked_xlsx, "csv"),
])
def test_converting_linked_office_files_makes_no_network_request(tmp_path, name, make, target):
    server, hits = listener()
    try:
        make(tmp_path / name, f"http://127.0.0.1:{server.getsockname()[1]}")
        work = tmp_path / "work"
        work.mkdir()
        try:
            saved = office.convert_office(tmp_path / name, work, target)
        except engine.ConversionError as exc:
            if "Needs Microsoft Office or LibreOffice" in str(exc) and "not installed" in str(exc):
                pytest.skip("no Office converter")
            raise
        assert saved and all(path.exists() for path, _ in saved)
        time.sleep(0.5)
        assert hits == []
    finally:
        server.close()


# 15: closing with checks queued


def test_closing_with_queued_checks_ends_quickly(tmp_path):
    paths = []
    for number in range(150):
        path = tmp_path / f"f{number}.pdf"
        make_pdf(path, 1)
        paths.append(str(path))
    files = FileList()
    files.add_files(paths)
    started = time.monotonic()
    files.shutdown()
    assert time.monotonic() - started < 5
    assert files.inspector.wait(100)


def test_main_window_close_stops_the_checks(tmp_path, monkeypatch):
    window = MainWindow()
    stopped = []
    monkeypatch.setattr(FileList, "shutdown", lambda self: stopped.append(self.mode))
    window.close()
    assert sorted(stopped) == ["compress", "convert", "merge", "pages"]


# 16: Up and Down at the edges


def names(files):
    return [row(files, i).text(NAME) for i in range(files.count())]


def listed(tmp_path, count=4):
    paths = []
    for letter in "abcdefgh"[:count]:
        make_pdf(tmp_path / f"{letter}.pdf", 1)
        paths.append(str(tmp_path / f"{letter}.pdf"))
    files = FileList()
    files.add_files(paths)
    return files


def test_up_with_the_top_two_rows_selected_changes_nothing(tmp_path):
    files = listed(tmp_path)
    row(files, 0).setSelected(True)
    row(files, 1).setSelected(True)
    files.move_selected(-1)
    assert names(files) == ["a.pdf", "b.pdf", "c.pdf", "d.pdf"]
    files.move_selected(1)
    assert names(files) == ["c.pdf", "a.pdf", "b.pdf", "d.pdf"]


def test_down_with_the_bottom_two_rows_selected_changes_nothing(tmp_path):
    files = listed(tmp_path)
    row(files, 2).setSelected(True)
    row(files, 3).setSelected(True)
    files.move_selected(1)
    assert names(files) == ["a.pdf", "b.pdf", "c.pdf", "d.pdf"]
    files.move_selected(-1)
    assert names(files) == ["a.pdf", "c.pdf", "d.pdf", "b.pdf"]


def test_a_gap_selection_moves_only_the_rows_that_can(tmp_path):
    files = listed(tmp_path, 5)
    row(files, 0).setSelected(True)
    row(files, 3).setSelected(True)
    files.move_selected(-1)
    assert names(files) == ["a.pdf", "b.pdf", "d.pdf", "c.pdf", "e.pdf"]
    assert [row(files, i).isSelected() for i in range(5)] == [True, False, True, False, False]


# 17: invalid page ranges are not ready


def test_invalid_range_is_not_counted_ready_and_the_note_refreshes(tmp_path):
    make_pdf(tmp_path / "a.pdf", 3)
    make_pdf(tmp_path / "b.pdf", 3)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf", tmp_path / "b.pdf"])
    wait_until(lambda: "2 of 2" in page.note.text())
    page.files._commit_range(row(page.files, 0), "9")
    assert "1 of 2" in page.note.text()
    assert page.action_button.isEnabled()
    assert [name for name, _ in page.files.unusable()] == ["a.pdf"]
    page.files._commit_range(row(page.files, 1), "9")
    assert "0 of 2" in page.note.text()
    assert not page.action_button.isEnabled()
    page.files._commit_range(row(page.files, 1), "1-2")
    assert "1 of 2" in page.note.text()


def test_merge_names_the_file_with_a_bad_range(tmp_path):
    make_pdf(tmp_path / "a.pdf", 3)
    make_pdf(tmp_path / "b.pdf", 3)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf", tmp_path / "b.pdf"])
    page.files._commit_range(row(page.files, 0), "9")
    dialog = page.merge_dialog(tmp_path / "out.pdf", None)
    run_dialog(dialog)
    assert "a.pdf: Page range '9' is outside 1-3" in dialog.details.toPlainText()
    assert len(PdfReader(tmp_path / "out.pdf").pages) == 3


# 18 and 19: merging with files that cannot be copied


def test_one_uncopyable_file_is_skipped_and_the_rest_merged(tmp_path):
    make_pdf(tmp_path / "a.pdf", 2)
    nested_form_pdf(tmp_path / "poison.pdf")
    make_pdf(tmp_path / "c.pdf", 3)
    result = engine.merge([engine.Source(tmp_path / n) for n in ("a.pdf", "poison.pdf", "c.pdf")],
                          tmp_path / "out.pdf")
    assert result.pages == 5
    assert [name for name, _ in result.skipped] == ["poison.pdf"]
    assert len(PdfReader(tmp_path / "out.pdf").pages) == 5
    assert (tmp_path / "out.pdf").stat().st_size < 60_000


def test_all_files_failing_lists_every_reason(tmp_path):
    nested_form_pdf(tmp_path / "poison.pdf")
    (tmp_path / "bad.pdf").write_bytes(b"junk")
    make_pdf(tmp_path / "ranged.pdf", 1)
    with pytest.raises(engine.ConversionError) as caught:
        engine.merge([engine.Source(tmp_path / "poison.pdf"), engine.Source(tmp_path / "bad.pdf"),
                      engine.Source(tmp_path / "ranged.pdf", "5")], tmp_path / "out.pdf")
    lines = str(caught.value).split("\n")
    assert lines[0] == "No pages to merge"
    assert {line.split(":")[0] for line in lines[1:]} == {"poison.pdf", "bad.pdf", "ranged.pdf"}
    assert not (tmp_path / "out.pdf").exists()


def test_failure_dialog_shows_each_reason(tmp_path):
    (tmp_path / "bad.pdf").write_bytes(b"junk")
    (tmp_path / "note.zip").write_bytes(b"x")
    page = MergePage()
    add_and_wait(page, [tmp_path / "bad.pdf", tmp_path / "note.zip"])
    dialog = page.merge_dialog(tmp_path / "out.pdf", None)
    run_dialog(dialog)
    assert dialog.message.text() == "No pages to merge"
    assert "note.zip" in dialog.details.toPlainText()


# 20: cancel during LibreOffice


def test_cancel_stops_libreoffice_quickly(tmp_path, monkeypatch):
    slow = tmp_path / "soffice.bat"
    slow.write_text("@echo off\nping -n 40 127.0.0.1 > nul\n")
    monkeypatch.setattr(office, "_find_soffice", lambda: str(slow))
    monkeypatch.setattr(office, "_office_com", lambda *args: (_ for _ in ()).throw(RuntimeError("no office")))
    doc = make_docx(tmp_path / "a.docx")
    started = time.monotonic()
    with pytest.raises(engine.Cancelled):
        office.convert_office(doc, tmp_path, "pdf", lambda: time.monotonic() - started > 1)
    assert time.monotonic() - started < 8


def test_cancel_after_office_finishes_discards_the_result(tmp_path, monkeypatch):
    def fake(src, workdir, target, *rest):
        (workdir / "a.pdf").write_bytes(b"x")
        return [(workdir / "a.pdf", None)]

    monkeypatch.setattr(office, "_office_com", fake)
    make_docx(tmp_path / "a.docx")
    with pytest.raises(engine.Cancelled):
        office.convert_office(tmp_path / "a.docx", tmp_path, "pdf", lambda: True)


# 21: saving


def test_six_jobs_writing_one_name_each_keep_their_own_file(tmp_path):
    staged = []
    for number in range(6):
        path = tmp_path / f"in{number}.bin"
        path.write_bytes(bytes([number]) * 1000)
        staged.append(path)
    saved, errors = [], []

    def save(path):
        try:
            data = path.read_bytes()
            saved.append((protect.save_new(path, tmp_path / "out" / "pic.pdf"), data))
        except Exception as exc:
            errors.append(exc)

    (tmp_path / "out").mkdir()
    threads = [threading.Thread(target=save, args=(path,)) for path in staged]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert len({destination for destination, _ in saved}) == 6
    for destination, data in saved:
        assert destination.read_bytes() == data
    assert not list((tmp_path / "out").glob("*.part"))


def test_a_user_file_named_like_the_part_file_survives(tmp_path):
    (tmp_path / "m.pdf.part").write_bytes(b"user data")
    make_pdf(tmp_path / "a.pdf", 1)
    engine.merge([engine.Source(tmp_path / "a.pdf")], tmp_path / "m.pdf")
    assert (tmp_path / "m.pdf.part").read_bytes() == b"user data"
    staged = tmp_path / "s.pdf"
    make_pdf(staged, 1)
    protect.save_output(staged, tmp_path / "m.pdf")
    assert (tmp_path / "m.pdf.part").read_bytes() == b"user data"
    assert sorted(path.name for path in tmp_path.iterdir() if path.name.startswith(".doculoom")) == []


def test_failed_save_leaves_no_reserved_name(tmp_path):
    with pytest.raises(FileNotFoundError):
        protect.save_new(tmp_path / "missing.pdf", tmp_path / "pic.pdf")
    assert not (tmp_path / "pic.pdf").exists()
    assert not list(tmp_path.glob("*.part"))


# 29: error text


def test_error_texts(tmp_path):
    folder = tmp_path / "out"
    describe = kinds.describe_error
    assert describe(FileNotFoundError(2, "x", str(folder / ".doculoom-ab.part")), folder) == f"Output folder not found: {folder}"
    folder.mkdir()
    assert describe(PermissionError(13, "x", str(folder / ".doculoom-ab.part")), folder) == "Cannot write to the output folder out"
    assert describe(PermissionError(13, "x", str(tmp_path / "src.pdf")), folder) == "File is locked or access is denied"
    assert describe(FileNotFoundError(2, "x", str(tmp_path / "src.pdf")), folder) == "File not found"
    assert describe(OSError(28, "No space left on device"), folder) == "The disk is full"
    long_name = OSError(22, "x")
    long_name.winerror = 123
    assert describe(long_name) == "The file name or folder path is too long or not allowed"
    assert describe(MemoryError()) == "Not enough memory for this file"
    assert describe(RuntimeError("boom")) == "Unreadable file"
    assert describe(RuntimeError("boom"), default="Could not be copied") == "Could not be copied"
    assert describe(engine.ConversionError("Nope")) == "Nope"


def test_read_only_output_folder_message_in_compress(tmp_path, monkeypatch):
    source = scan_pdf(tmp_path / "a.pdf", 2)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    add_and_wait(page, [source])
    real = protect.part_file

    def deny(destination):
        raise PermissionError(13, "Access is denied", str(Path(destination).parent / ".doculoom-xy.part"))

    monkeypatch.setattr(protect, "part_file", deny)
    dialog = page.compress_dialog(out)
    run_dialog(dialog)
    assert "Cannot write to the output folder out" in dialog.details.toPlainText()
    assert real  # the real helper is untouched


# 30: repair and password dialogs


def test_repair_offer_can_be_reopened_from_the_row(tmp_path):
    make_pdf(tmp_path / "good.pdf", 2)
    damaged = tmp_path / "damaged.pdf"
    damaged.write_bytes((tmp_path / "good.pdf").read_bytes()[:-60])
    asked = []
    files = FileList()
    files.ask_repair = lambda parent, entries: (asked.append(list(entries)), [False] * len(entries))[1]
    files.add_files([str(damaged)])
    wait_until(lambda: files.pending() == 0 and asked)
    assert row(files, 0).text(STATUS) in ("Needs repair", "Damaged")
    files._item_clicked(row(files, 0), 3)
    assert len(asked) == 2


def make_dialog(tmp_path, passwords):
    files = []
    for number, password in enumerate(passwords):
        path = tmp_path / f"f{number}.pdf"
        make_pdf(path, 1, password=password)
        files.append((path.name, str(path)))
    return prompts.PasswordDialog(None, files)


def test_unlock_with_empty_boxes_says_so(tmp_path):
    dialog = make_dialog(tmp_path, ["a", "b"])
    dialog._unlock()
    assert [label.text() for label in dialog.errors] == ["Enter a password", "Enter a password"]


def test_use_for_all_names_the_files_it_did_not_fit(tmp_path):
    dialog = make_dialog(tmp_path, ["same", "same", "other"])
    dialog.use_all.setChecked(True)
    dialog.fields[0].setText("same")
    dialog._unlock()
    wait_until(lambda: dialog._waiting == 0 and dialog.errors[2].text())
    assert dialog.passwords == ["same", "same", None]
    assert "does not open this file" in dialog.errors[2].text()


def test_long_password_gets_a_note_in_both_places(tmp_path):
    dialog = make_dialog(tmp_path, ["a"])
    dialog.fields[0].setText("x" * 128)
    assert "127" in dialog.errors[0].text()
    dialog.fields[0].setText("x" * 127)
    assert dialog.errors[0].text() == ""
    page = MergePage()
    page.protect.enabled.setChecked(True)
    page.protect.password.setText("é" * 64)
    assert not page.protect.hint.isHidden()
    assert "127" in page.protect.hint.text()
    page.protect.password.setText("short")
    assert page.protect.hint.isHidden()


def test_whitespace_only_output_password_is_refused():
    page = MergePage()
    page.protect.enabled.setChecked(True)
    page.protect.password.setText("   ")
    page.protect.confirm.setText("   ")
    assert page.protect.problem() == "Enter a password for the output."


# 31: hover


def test_removing_or_clearing_the_hovered_row_closes_the_popup(tmp_path):
    files = listed(tmp_path, 2)
    wait_until(lambda: files.pending() == 0)
    for action in (files.remove_selected, files.clear):
        files.popup.show_pixmap(files.popup.grab())
        files.tree._set_hover(row(files, 0))
        row(files, 0).setSelected(True)
        action()
        assert files.tree.hover_item is None
        assert not files.popup.isVisible()
        files._show_preview()
        files._preview_ready(str(tmp_path / "a.pdf"), files.popup.grab().toImage())
        if action == files.remove_selected:
            files.add_files([str(tmp_path / "a.pdf")])


# keyboard, tab order, names


def test_enter_presses_the_main_button(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    page = MergePage()
    started = []
    page.start = lambda: started.append(True)
    page.action_button.clicked.disconnect()
    page.action_button.clicked.connect(lambda: started.append(True))
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    page.keyPressEvent(key)
    assert started == []
    add_and_wait(page, [tmp_path / "a.pdf"])
    page.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert started == [True]


def test_tab_order_starts_with_the_toolbar_and_the_list():
    page = MergePage()
    first = page.findChildren(QPushButton)[0]
    chain, widget = [], first
    for _ in range(12):
        chain.append(widget)
        widget = widget.nextInFocusChain()
    labels = [w.text() for w in chain if isinstance(w, QPushButton)]
    assert labels[:6] == ["Add files", "Remove", "Clear", "Pages…", "Up", "Down"]
    assert page.files.tree in chain[:8]
    assert page.files.tree.accessibleName() == "Files to process"
    assert isinstance(page.action_button, QWidget)


def test_rows_carry_full_name_tooltips(tmp_path):
    files = listed(tmp_path, 1)
    wait_until(lambda: files.pending() == 0)
    assert row(files, 0).toolTip(NAME) == str(tmp_path / "a.pdf")
    assert row(files, 0).toolTip(STATUS) == row(files, 0).text(STATUS)


# A-low-3: many rows


def test_a_thousand_results_refresh_quickly(tmp_path):
    files = MergePage().files
    for number in range(1000):
        files.tree.addTopLevelItem(files._new_item(_write(tmp_path, number)))
    jobs = list(files._jobs)
    files.inspector.cancel_all()
    started = time.monotonic()
    for job in jobs:
        files._check_done(job, workers.CheckResult(1, "ok", "Ready", usable=True))
    QApplication.processEvents()
    assert time.monotonic() - started < 3
    assert files.pending() == 0


def _write(tmp_path, number):
    path = tmp_path / f"p{number}.pdf"
    path.write_bytes(b"%PDF-1.4")
    return path


# A-low-4: texts


def test_sizes_and_time_limits_read_correctly():
    assert prompts.format_size(0) == "0 bytes"
    assert prompts.format_size(120) == "120 bytes"
    assert prompts.format_size(499) == "499 bytes"
    assert prompts.format_size(500) == "1 KB"
    assert prompts.format_size(1500) == "2 KB"
    assert prompts.format_size(2_500_000) == "2.50 MB"
    assert ghostscript._duration(30) == "30 seconds"
    assert ghostscript._duration(60) == "1 minute"
    assert ghostscript._duration(600) == "10 minutes"


def test_cancelled_compress_says_how_many_files_were_not_processed(tmp_path):
    sources = [scan_pdf(tmp_path / f"s{n}.pdf", 1) for n in range(3)]
    page = CompressPage()
    add_and_wait(page, sources)
    out = tmp_path / "out"
    out.mkdir()
    dialog = page.compress_dialog(out)
    dialog.worker.request_cancel()
    run_to_end(dialog)
    wait_until(lambda: not dialog.running)
    summary = dialog.summarize(workers.CompressOutcome(cancelled=True, total=3), dialog)
    assert summary.title == "Compression cancelled"
    assert "3 file(s) were not processed" in summary.message


def test_nothing_saved_is_not_called_complete(tmp_path):
    page = ConvertPage()
    dialog = page.convert_dialog(tmp_path)
    summary = dialog.summarize(workers.CompressOutcome(items=[(0, "a.docx", [], "", "File not found")], total=1), dialog)
    assert summary.title == "Nothing was converted"


# A-low-6: names Ghostscript would read as devices


def test_file_named_like_a_ghostscript_device_is_checked_through_a_copy(tmp_path):
    odd = tmp_path / "%pipe%cmd.pdf"
    make_pdf(odd, 1)
    assert not ghostscript.looks_damaged(odd)
    ghostscript.render_first_page(odd, tmp_path / "p.png", 50, 50)
    assert (tmp_path / "p.png").exists()


# A-low-8: preview cache follows the file


def test_preview_cache_key_changes_when_the_file_is_replaced(tmp_path):
    path = tmp_path / "a.pdf"
    make_pdf(path, 1)
    before = FileList._stamp(str(path))
    time.sleep(0.02)
    make_pdf(path, 3)
    assert FileList._stamp(str(path)) != before
