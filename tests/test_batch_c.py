"""Tests of input files and conversion."""
import importlib
import locale
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject

from doculoom import engine
from doculoom.engine import ghostscript, images, office, text
from doculoom.ui import workers
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.file_list import NAME, STATUS, WORK, FileList
from doculoom.ui.merge_page import MergePage
from test_batch_a import hold_open  # noqa: F401
from test_convert import convert, words_pdf
from test_convert_office import application, engine_used  # noqa: F401
from test_gui import add_and_wait, make_docx, make_pdf, row, wait_until

SAMPLE = "Привет мир"
merge_module = importlib.import_module("doculoom.engine.merge")


# Text encodings


@pytest.mark.parametrize("name, data, expected, guessed", [
    ("utf-8", "Grüße 你好".encode("utf-8"), "Grüße 你好", False),
    ("utf-8 mark", b"\xef\xbb\xbf" + "Grüße".encode("utf-8"), "Grüße", False),
    ("utf-16 le mark", "Grüße 你好".encode("utf-16"), "Grüße 你好", False),
    ("utf-16 be mark", b"\xfe\xff" + "Grüße 你好".encode("utf-16-be"), "Grüße 你好", False),
    ("utf-32 mark", "Grüße 你好".encode("utf-32"), "Grüße 你好", False),
    ("utf-16 le no mark", "Hello there, plain words".encode("utf-16-le"), "Hello there, plain words", True),
    ("utf-16 be no mark", "Hello there, plain words".encode("utf-16-be"), "Hello there, plain words", True),
    ("utf-32 le no mark", "Hello there, plain words".encode("utf-32-le"), "Hello there, plain words", True),
])
def test_text_encodings_are_read_correctly(tmp_path, name, data, expected, guessed):
    path = tmp_path / "t.txt"
    path.write_bytes(data)
    got, _, was_guessed = text.read_text(path)
    assert got == expected and was_guessed is guessed


@pytest.mark.parametrize("code_page, label", [("cp1251", "Windows-1251"), ("cp932", "Windows-932")])
def test_other_text_falls_back_to_the_code_page_of_the_computer(tmp_path, monkeypatch, code_page, label):
    sample = SAMPLE if code_page == "cp1251" else "こんにちは世界"
    path = tmp_path / "t.txt"
    path.write_bytes(sample.encode(code_page))
    monkeypatch.setattr(locale, "getencoding", lambda: code_page)
    got, name, guessed = text.read_text(path)
    assert (got, name, guessed) == (sample, label, True)
    assert workers.check_file(path).message == f"Text read as {label}"


def test_plain_text_is_not_called_a_guess(tmp_path):
    (tmp_path / "t.txt").write_text("plain words", encoding="utf-8")
    assert workers.check_file(tmp_path / "t.txt").message == "Converted on merge"


# Large text files


def test_text_file_over_the_limit_is_refused_with_a_message(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "MAX_TEXT_BYTES", 1000)
    (tmp_path / "big.txt").write_text("x" * 5000)
    assert workers.check_file(tmp_path / "big.txt").message == "Text file is too large (over 0 MB)"
    make_pdf(tmp_path / "a.pdf", 1)
    result = engine.merge([engine.Source(tmp_path / "big.txt"), engine.Source(tmp_path / "a.pdf")],
                          tmp_path / "out.pdf")
    assert result.skipped and result.skipped[0][0] == "big.txt" and "too large" in result.skipped[0][1]


# Files that are not what their extension says


@pytest.fixture
def office_must_not_run(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Office or LibreOffice was started")

    monkeypatch.setattr(office, "_office_com", forbidden)
    monkeypatch.setattr(office, "_office_libreoffice", forbidden)


@pytest.mark.parametrize("name, data, message", [
    ("zero.docx", b"", "Empty file"), ("zero.xls", b"", "Empty file"), ("zero.rtf", b"", "Empty file"),
    ("random.docx", os.urandom(4000), "Not a Word file"), ("random.xlsx", os.urandom(4000), "Not an Excel file"),
    ("random.pptx", os.urandom(4000), "Not a PowerPoint file"),
    ("garbage.doc", b"\x00" * 100 + os.urandom(3000), "Not a Word file"),
    ("text.docx", b"plain text", "Not a Word file"),
    ("locked.docx", office.OLE_SIGNATURE + b"\0" * 600 + "EncryptedPackage".encode("utf-16-le"),
     "Password protected file"),
])
def test_empty_and_fake_office_files_are_refused_before_office_sees_them(tmp_path, office_must_not_run, name, data,
                                                                        message):
    path = tmp_path / name
    path.write_bytes(data)
    assert workers.check_file(path).message == message
    with pytest.raises(engine.ConversionError, match=message):
        office.convert_office(path, tmp_path, "pdf")


def test_a_package_of_the_wrong_kind_is_refused(tmp_path, office_must_not_run):
    with zipfile.ZipFile(tmp_path / "book.xlsx", "w") as archive:
        archive.writestr("word/document.xml", "<x/>")
    assert workers.check_file(tmp_path / "book.xlsx").message == "Not an Excel file"
    (tmp_path / "cut.docx").write_bytes(b"PK\x03\x04" + b"\0" * 40)
    assert workers.check_file(tmp_path / "cut.docx").message == "The file is damaged"


def test_real_looking_files_pass_the_check(tmp_path):
    make_docx(tmp_path / "a.docx")
    assert office.check(tmp_path / "a.docx") is None
    (tmp_path / "html.xls").write_text("<table><tr><td>1</td></tr></table>")
    assert office.check(tmp_path / "html.xls") is None
    (tmp_path / "a.rtf").write_text("{\\rtf1 hello}")
    assert office.check(tmp_path / "a.rtf") is None
    (tmp_path / "old.doc").write_bytes(office.OLE_SIGNATURE + b"\0" * 600)
    assert office.check(tmp_path / "old.doc") is None
    (tmp_path / "plain.rtf").write_text("plain words")
    (tmp_path / "wide.xls").write_bytes("<table><tr><td>1</td></tr></table>".encode("utf-16"))
    (tmp_path / "nul.xls").write_bytes(b"a,b\n1,2\0\n")
    (tmp_path / "wide.rtf").write_bytes("{\\rtf1 hello}".encode("utf-16"))
    (tmp_path / "doc_as.rtf").write_bytes(office.OLE_SIGNATURE + b"\0" * 600)
    (tmp_path / "renamed.docx").write_bytes(office.OLE_SIGNATURE + b"\0" * 600)
    for name in ("plain.rtf", "wide.xls", "nul.xls", "wide.rtf", "doc_as.rtf", "renamed.docx"):
        assert office.check(tmp_path / name) is None, name
    with zipfile.ZipFile(tmp_path / "caps.docx", "w") as archive:
        archive.writestr("WORD/DOCUMENT.XML", "<x/>")
    assert office.check(tmp_path / "caps.docx") is None


# Corrupt Office files


def test_damaged_file_message_is_not_the_missing_software_message(tmp_path, monkeypatch):
    make_docx(tmp_path / "a.docx")

    def raw(*args, **kwargs):
        raise RuntimeError("(-2147352567, 'Exception occurred.', (0, 'Microsoft Word', 'The file appears to be corrupted.'")

    monkeypatch.setattr(office, "_office_com", raw)
    monkeypatch.setattr(office, "_find_soffice", lambda: "soffice")
    monkeypatch.setattr(office, "_run_libreoffice", lambda *args: (_ for _ in ()).throw(
        engine.ConversionError("LibreOffice could not convert this file")))
    with pytest.raises(engine.ConversionError) as caught:
        office.convert_office(tmp_path / "a.docx", tmp_path, "pdf")
    assert str(caught.value) == "The file is damaged or cannot be opened"


def test_missing_software_message_needs_both_to_be_missing(tmp_path, monkeypatch):
    make_docx(tmp_path / "a.docx")
    monkeypatch.setattr(office, "_office_com", lambda *args: (_ for _ in ()).throw(office.NoOffice()))
    monkeypatch.setattr(office, "_find_soffice", lambda: None)
    with pytest.raises(engine.ConversionError, match="Needs Microsoft Office or LibreOffice"):
        office.convert_office(tmp_path / "a.docx", tmp_path, "pdf")
    monkeypatch.setattr(office, "_find_soffice", lambda: "soffice")
    monkeypatch.setattr(office, "_run_libreoffice", lambda *args: (_ for _ in ()).throw(
        engine.ConversionError("failed")))
    with pytest.raises(engine.ConversionError, match="damaged"):
        office.convert_office(tmp_path / "a.docx", tmp_path, "pdf")


def test_garbage_inside_a_valid_package_reports_damage_with_the_real_programs(tmp_path):
    with zipfile.ZipFile(tmp_path / "bad.docx", "w") as archive:
        archive.writestr("[Content_Types].xml", "<<<not xml")
        archive.writestr("word/document.xml", "<<<not xml")
    try:
        office.convert_office(tmp_path / "bad.docx", tmp_path, "pdf")
    except engine.ConversionError as exc:
        if "Needs Microsoft Office or LibreOffice" in str(exc):
            pytest.skip("no Office converter")
        assert str(exc) == "The file is damaged or cannot be opened"
    else:
        pytest.skip("Office accepted the file")


# Excel to CSV


def excel_book(path, hidden=True):
    excel = application("Excel.Application")
    try:
        book = excel.Workbooks.Add()
        sheet = book.Worksheets(1)
        sheet.Name = "Numbers"
        sheet.Range("A1").Value = 123456789012
        sheet.Range("A2").Value = 1234567890123456789
        sheet.Range("A3").Value = 0.123456789012345
        sheet.Range("A4").Value = "text, with comma"
        sheet.Range("B1").Formula = "=DATE(2026,1,5)"
        sheet.Range("B1").NumberFormat = "dd-mmm-yy"
        sheet.Range("B2").Value = True
        sheet.Range("A1048576").Value = "stray"
        sheet.Range("A1048576").ClearContents()
        second = book.Worksheets.Add(None, sheet)
        second.Name = "Secret"
        second.Range("A1").Value = "hidden data"
        if hidden:
            second.Visible = 0
        book.SaveAs(str(path), 51)
        book.Close(False)
    finally:
        excel.Quit()
    return path


def test_excel_csv_holds_stored_values_in_full_whichever_program_converts(tmp_path, engine_used):
    excel_book(tmp_path / "n.xlsx")
    paths, note = convert(tmp_path / "n.xlsx", tmp_path, "csv")
    assert [path.name for path in paths] == ["n_Numbers.csv"]
    rows = paths[0].read_text(encoding="utf-8-sig").splitlines()
    assert rows[0].split(",")[0] == "123456789012"
    assert rows[2].split(",")[0] == "0.123456789012345"
    assert rows[3].startswith('"text, with comma"')
    assert "Hidden sheets were not exported: Secret" in note
    assert len(rows) == 4


def test_excel_csv_through_office_writes_dates_and_booleans_plainly(tmp_path):
    excel_book(tmp_path / "n.xlsx")
    saved = office._office_com(tmp_path / "n.xlsx", tmp_path, "csv", [])
    rows = saved[0][0].read_text(encoding="utf-8-sig").splitlines()
    assert rows[0] == "123456789012,2026-01-05"
    assert rows[1].endswith(",TRUE")
    assert rows[1].split(",")[0] in ("1.2345678901234568e+18", "1234567890123456768")


# Multi-page TIFF


def peak_megabytes(script):
    code = (
        "import sys, ctypes\n"
        "from ctypes import wintypes\n"
        f"sys.path.insert(0, r'{Path(engine.__file__).parents[2]}')\n"
        + script +
        "class C(ctypes.Structure):\n"
        "    _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD), ('Peak', ctypes.c_size_t)] + "
        "[(n, ctypes.c_size_t) for n in ('WS','QPP','QP','QNPP','QNP','PF','PeakPF')]\n"
        "c = C(); c.cb = ctypes.sizeof(c)\n"
        "ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)\n"
        "print(c.Peak // 2**20)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return int(done.stdout.split()[-1])


def tiff_with_frames(path, count):
    frames = [Image.new("RGB", (30, 20), (index % 255, 0, 0)) for index in range(count)]
    frames[0].save(path, save_all=True, append_images=frames[1:])


def test_long_tiff_merges_page_by_page_with_flat_memory(tmp_path):
    tiff_with_frames(tmp_path / "scan.tif", 500)
    script = (
        "from doculoom import engine\n"
        "from pathlib import Path\n"
        f"r = engine.merge([engine.Source(Path(r'{tmp_path / 'scan.tif'}'))], r'{tmp_path / 'out.pdf'}')\n"
        "assert r.pages == 500\n"
    )
    started = time.monotonic()
    peak = peak_megabytes(script)
    assert peak < 700
    assert time.monotonic() - started < 240
    assert len(PdfReader(tmp_path / "out.pdf").pages) == 500


def test_tiff_pages_keep_their_content_and_order(tmp_path):
    tiff_with_frames(tmp_path / "scan.tif", 3)
    engine.merge([engine.Source(tmp_path / "scan.tif")], tmp_path / "out.pdf")
    assert len(PdfReader(tmp_path / "out.pdf").pages) == 3


def test_cancel_stops_a_long_tiff(tmp_path):
    tiff_with_frames(tmp_path / "scan.tif", 40)
    with pytest.raises(engine.Cancelled):
        images.image_to_pdf(tmp_path / "scan.tif", tmp_path / "o.pdf", engine.Options(), lambda: True)


# What a merge keeps


def rich_pdf(path):
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.add_blank_page(200, 200)
    writer.add_named_destination("chap2", 1)
    link = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
        NameObject("/Rect"): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(50), FloatObject(50)]),
        NameObject("/A"): DictionaryObject({NameObject("/S"): NameObject("/GoTo"),
                                            NameObject("/D"): TextStringObject("chap2")})})
    writer.pages[0][NameObject("/Annots")] = ArrayObject([writer._add_object(link)])
    writer.add_attachment("invoice.xml", b"<invoice/>")
    writer.set_page_label(0, 0, style="/r")
    writer.set_page_label(1, 1, style="/D", start=7)
    writer.root_object[NameObject("/OpenAction")] = ArrayObject([writer.pages[1].indirect_reference, NameObject("/Fit")])
    writer.write(path)
    return path


def test_merge_keeps_destinations_apart_and_keeps_attachments_labels_and_the_open_action(tmp_path):
    rich_pdf(tmp_path / "a.pdf")
    make_pdf(tmp_path / "plain.pdf", 1)
    engine.merge([engine.Source(tmp_path / "a.pdf"), engine.Source(tmp_path / "plain.pdf"),
                  engine.Source(tmp_path / "a.pdf")], tmp_path / "m.pdf")
    merged = PdfReader(tmp_path / "m.pdf")
    destinations = {name: merged.get_destination_page_number(dest) for name, dest in merged.named_destinations.items()}
    assert destinations == {"f0-chap2": 1, "f2-chap2": 4}
    targets = []
    for number, page in enumerate(merged.pages):
        for annotation in page.get("/Annots", []):
            targets.append((number, str(annotation.get_object()["/A"]["/D"])))
    assert targets == [(0, "f0-chap2"), (3, "f2-chap2")]
    assert merged.page_labels == ["i", "7", "1", "i", "7"]
    assert sorted(merged.attachments) == ["invoice (2).xml", "invoice.xml"]
    assert merged.attachments["invoice.xml"] == [b"<invoice/>"]
    assert merged.get_page_number(merged.trailer["/Root"]["/OpenAction"][0].get_object()) == 1


def test_merge_without_labels_adds_none(tmp_path):
    make_pdf(tmp_path / "a.pdf", 2)
    engine.merge([engine.Source(tmp_path / "a.pdf")], tmp_path / "m.pdf")
    assert "/PageLabels" not in PdfReader(tmp_path / "m.pdf").trailer["/Root"]


def test_merge_with_a_page_range_keeps_the_right_labels_and_destinations(tmp_path):
    rich_pdf(tmp_path / "a.pdf")
    engine.merge([engine.Source(tmp_path / "a.pdf", "2")], tmp_path / "m.pdf")
    merged = PdfReader(tmp_path / "m.pdf")
    assert merged.page_labels == ["7"]
    assert merged.get_destination_page_number(merged.named_destinations["f0-chap2"]) == 0


# Out of memory


def test_out_of_memory_is_named_in_merge_and_convert(tmp_path, monkeypatch):
    Image.new("RGB", (10, 10)).save(tmp_path / "p.png")
    make_pdf(tmp_path / "a.pdf", 1)

    def full(*args, **kwargs):
        raise MemoryError()

    monkeypatch.setattr(merge_module, "image_to_pdf", full)
    result = engine.merge([engine.Source(tmp_path / "p.png"), engine.Source(tmp_path / "a.pdf")], tmp_path / "o.pdf")
    assert result.skipped == [("p.png", "Not enough memory for this file")]
    with pytest.raises(engine.ConversionError) as caught:
        engine.merge([engine.Source(tmp_path / "p.png")], tmp_path / "o2.pdf")
    assert "Not enough memory for this file" in str(caught.value)


def test_convert_worker_reports_out_of_memory(tmp_path, monkeypatch):
    Image.new("RGB", (10, 10)).save(tmp_path / "p.png")
    monkeypatch.setattr(workers.engine, "convert_file", lambda *args, **kwargs: (_ for _ in ()).throw(MemoryError()))
    worker = workers.ConvertWorker([(0, engine.Source(tmp_path / "p.png"))], tmp_path, "pdf", engine.Options())
    outcome = worker.work()
    assert outcome.items[0][4] == "Not enough memory for this file"


# Hostile PDFs


def test_page_too_large_to_draw_is_refused_quickly(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(200000, 200000)
    writer.write(tmp_path / "huge.pdf")
    started = time.monotonic()
    with pytest.raises(engine.ConversionError, match="Page 1 is too large to draw at 150 DPI"):
        convert(tmp_path / "huge.pdf", tmp_path, "png")
    assert time.monotonic() - started < 10


def test_page_size_limit_does_not_stop_normal_pages(tmp_path):
    words_pdf(tmp_path / "a.pdf")
    paths, _ = convert(tmp_path / "a.pdf", tmp_path, "png")
    assert len(paths) == 1


def test_postscript_posing_as_a_pdf_is_not_offered_a_repair(tmp_path, monkeypatch):
    (tmp_path / "evil.pdf").write_bytes(b"%PDF-1.4\n{ } loop\n")
    monkeypatch.setattr(ghostscript, "run", lambda *args, **kwargs: pytest.fail("Ghostscript ran"))
    result = workers.check_file(tmp_path / "evil.pdf")
    assert (result.message, result.repairable) == ("Unreadable file", False)


def test_a_cut_off_real_pdf_is_still_offered_a_repair(tmp_path):
    make_pdf(tmp_path / "good.pdf", 3)
    (tmp_path / "cut.pdf").write_bytes((tmp_path / "good.pdf").read_bytes()[:-120])
    result = workers.check_file(tmp_path / "cut.pdf")
    assert result.repairable


def test_a_read_through_that_times_out_is_not_called_ready(tmp_path, monkeypatch):
    make_pdf(tmp_path / "a.pdf", 1)

    def slow(*args, **kwargs):
        raise ghostscript.TimedOut("Timed out after 1 minute")

    monkeypatch.setattr(ghostscript, "run", slow)
    result = workers.check_file(tmp_path / "a.pdf")
    assert (result.level, result.message, result.usable) == ("warn", "Could not be checked", True)


# Complex scripts in text from PDF


def test_pdf_to_text_keeps_hindi_arabic_and_hebrew_from_an_excel_pdf(tmp_path):
    excel = application("Excel.Application")
    try:
        book = excel.Workbooks.Add()
        for cell, value in (("A1", "बिक्री"), ("A2", "नमस्ते दुनिया"), ("A3", "مرحبا"), ("A4", "שלום עולם")):
            book.Worksheets(1).Range(cell).Value = value
        book.SaveAs(str(tmp_path / "h.xlsx"), 51)
        book.Close(False)
    finally:
        excel.Quit()
    pdf = tmp_path / "h.pdf"
    (tmp_path / "w").mkdir()
    pdf.write_bytes(office.convert_office(tmp_path / "h.xlsx", tmp_path / "w", "pdf")[0][0].read_bytes())
    paths, _ = convert(pdf, tmp_path, "txt")
    got = paths[0].read_text(encoding="utf-8")
    for word in ("बिक्री", "नमस्ते दुनिया", "مرحبا", "שלום עולם"):
        assert word in got


def test_pdf_to_text_of_plain_text_still_uses_ghostscript(tmp_path):
    words_pdf(tmp_path / "a.pdf")
    paths, _ = convert(tmp_path / "a.pdf", tmp_path, "txt")
    assert "Sales grew" in paths[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("spec", ["+2", "1_0", "２", "٣", "1,,2", "1,", "--"])
def test_page_ranges_with_odd_digits_or_signs_are_refused(spec):
    with pytest.raises(ValueError, match="Invalid page range|incomplete"):
        engine.parse_pages(spec, 10)


def test_open_ended_ranges_mean_what_the_help_says():
    assert engine.parse_pages("-", 4) == [0, 1, 2, 3]
    assert engine.parse_pages("-3", 5) == [0, 1, 2]
    assert engine.parse_pages("3-", 5) == [2, 3, 4]


def test_the_page_editor_explains_open_ended_ranges(tmp_path):
    make_pdf(tmp_path / "a.pdf", 2)
    files = FileList()
    files.add_files([str(tmp_path / "a.pdf")])
    editor = files.tree.itemDelegate().createEditor(files.tree, None, files.tree.model().index(0, files.column("pages")))
    assert "-3" in editor.toolTip() and "every page" in editor.toolTip()


def test_animated_pictures_say_first_frame_only(tmp_path):
    frames = [Image.new("RGB", (20, 20), color) for color in ("red", "green", "blue")]
    frames[0].save(tmp_path / "anim.gif", save_all=True, append_images=frames[1:], duration=50, loop=0)
    frames[0].save(tmp_path / "anim.png", save_all=True, append_images=frames[1:], duration=50, loop=0)
    Image.new("RGB", (20, 20)).save(tmp_path / "still.png")
    assert workers.check_file(tmp_path / "anim.gif").message == "First frame only"
    assert workers.check_file(tmp_path / "anim.png").message == "First frame only"
    assert workers.check_file(tmp_path / "still.png").message == "Ready"
    page = CompressPage()
    add_and_wait(page, [tmp_path / "anim.gif"])
    assert row(page.files, 0).text(page.files.column("status")) == "Ready"
    merge_page = MergePage()
    add_and_wait(merge_page, [tmp_path / "anim.gif"])
    assert row(merge_page.files, 0).text(STATUS) == "First frame only"


def test_thirty_two_bit_pictures_scale_into_the_range(tmp_path):
    wide = Image.new("I", (20, 10), 0)
    wide.paste(70000, (10, 0, 20, 10))
    wide.save(tmp_path / "w.tif")
    for target in ("jpg", "bmp", "png"):
        paths, _ = convert(tmp_path / "w.tif", tmp_path, target)
        with Image.open(paths[0]) as out:
            grey = out.convert("L")
            assert grey.getpixel((2, 5)) < 20 and grey.getpixel((17, 5)) > 235
    sixteen = Image.frombytes("I;16", (20, 10), b"".join(
        (60000 if column >= 10 else 0).to_bytes(2, "little") for _ in range(10) for column in range(20)))
    sixteen.save(tmp_path / "s.png")
    paths, _ = convert(tmp_path / "s.png", tmp_path, "jpg")
    with Image.open(paths[0]) as out:
        assert out.convert("L").getpixel((17, 5)) > 225


def test_split_names_are_padded_to_the_number_of_pages(tmp_path):
    tiff_with_frames(tmp_path / "scan.tif", 120)
    paths, _ = convert(tmp_path / "scan.tif", tmp_path, "png")
    assert paths[0].name == "scan_001.png" and paths[-1].name == "scan_120.png"
    tiff_with_frames(tmp_path / "few.tif", 3)
    paths, _ = convert(tmp_path / "few.tif", tmp_path, "png")
    assert paths[0].name == "few_01.png"


def test_folders_with_semicolons_and_percent_signs_work_for_libreoffice_and_ghostscript(tmp_path, monkeypatch):
    if office._find_soffice() is None:
        pytest.skip("LibreOffice is not installed")
    monkeypatch.setattr(office, "_office_com", lambda *args: (_ for _ in ()).throw(office.NoOffice()))
    odd = tmp_path / "a;b%c"
    odd.mkdir()
    make_docx(tmp_path / "plain.docx")
    with zipfile.ZipFile(tmp_path / "real.docx", "w") as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>hello</w:t></w:r></w:p></w:body></w:document>')
    saved = office.convert_office(tmp_path / "real.docx", odd, "pdf")
    assert saved[0][0].parent == odd and saved[0][0].exists()
    words_pdf(tmp_path / "a.pdf")
    out, work = tmp_path / "out", tmp_path / "x%y"
    out.mkdir()
    work.mkdir()
    paths, _ = engine.convert_file(engine.Source(tmp_path / "a.pdf"), out, "png", work)
    assert paths[0].exists()


def test_text_files_have_page_numbers_only_when_asked(tmp_path):
    (tmp_path / "t.txt").write_text("Hello\n")
    script = (
        "import os\n"
        "os.environ['QT_QPA_PLATFORM'] = 'windows'\n"
        "from doculoom import engine\n"
        "from pypdf import PdfReader\n"
        f"for flag in (False, True):\n"
        f"    out = r'{tmp_path}' + '/o%d.pdf' % flag\n"
        "    from pathlib import Path\n"
        f"    engine.merge([engine.Source(Path(r'{tmp_path / 't.txt'}'))], out, engine.Options(text_page_numbers=flag))\n"
        "    print(repr(PdfReader(out).pages[0].extract_text().strip()))\n"
    )
    done = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, r'{Path(engine.__file__).parents[2]}')\n" + script],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.strip().splitlines()
    assert lines[0] == "'Hello'" and lines[1] in ("'Hello\\n1'", "'Hello 1'")


def test_deleted_repaired_copy_is_noticed(tmp_path):
    words_pdf(tmp_path / "good.pdf")
    damaged = tmp_path / "damaged.pdf"
    damaged.write_bytes((tmp_path / "good.pdf").read_bytes()[:-60])
    page = MergePage()
    page.files.ask_repair = lambda parent, names: [True] * len(names)
    page.files.add_files([str(damaged)])
    wait_until(lambda: page.files.pending() == 0 and row(page.files, 0).data(NAME, WORK))
    item = row(page.files, 0)
    work = Path(item.data(NAME, WORK))
    assert page.files.entries()
    work.unlink()
    assert page.files.entries() == []
    assert row(page.files, 0).text(STATUS) == "Repaired copy is gone"
    assert [name for name, _ in page.files.unusable()] == ["damaged.pdf"]

