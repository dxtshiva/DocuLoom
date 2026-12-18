"""Regression tests for the findings of the second pass on inputs and security."""
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject

from doculoom import engine
from doculoom.engine import ghostscript, office, protect, text
from doculoom.engine.mergeparts import prefix_destinations
from test_batch_a import RELS, linked_docx, listener
from test_convert import convert
from test_convert_office import application
from test_gui import make_docx, make_pdf, row, wait_until


def parts(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def rebuilt(source, target, changes):
    contents = parts(source)
    contents.update(changes)
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in contents.items():
            archive.writestr(name, data)
    return target


def external_targets(path):
    found = []
    for name, data in parts(path).items():
        if name.lower().endswith(".rels"):
            found += [chunk for chunk in data.split(b"Target=")[1:] if chunk[1:5] in (b"http", b"file", b"\\\\\\\\")]
    return found


@pytest.mark.parametrize("name, data", [
    ("customXml/_rels/junk.xml.rels", b"not xml at all"),
    ("word/_rels/other.xml.rels", b"<Relationships xmlns='x'>" + b"<Relationship Id='a' Target='http://127.0.0.1:9/p.png' "
     b"TargetMode='external' Type='x/image'/></Relationships>"),
    ("word/_rels/document.xml.RELS", b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
     b'<Relationship Id="z" Type="x/image" Target="http://127.0.0.1:9/q.png" TargetMode="External"/></Relationships>'),
])
def test_odd_relationship_parts_do_not_switch_off_neutralising(tmp_path, name, data):
    linked_docx(tmp_path / "a.docx", "http://127.0.0.1:9")
    rebuilt(tmp_path / "a.docx", tmp_path / "b.docx", {name: data})
    copy = office.neutralise(tmp_path / "b.docx", tmp_path)
    assert copy != tmp_path / "b.docx"
    for key, data in parts(copy).items():
        if key.lower().endswith(".rels"):
            assert not any(word in data for word in (b"linked-image", b"p.png", b"q.png", b"template.dotm")), key


def test_a_very_large_relationships_part_is_emptied(tmp_path, monkeypatch):
    linked_docx(tmp_path / "a.docx", "http://127.0.0.1:9")
    monkeypatch.setattr(office, "MAX_PART_BYTES", 200)
    copy = office.neutralise(tmp_path / "a.docx", tmp_path)
    assert b"127.0.0.1" not in parts(copy)["word/_rels/document.xml.rels"]


def test_a_hyperlink_relationship_used_as_a_picture_is_neutralised(tmp_path):
    linked_docx(tmp_path / "a.docx", "http://127.0.0.1:9")
    contents = parts(tmp_path / "a.docx")
    contents["word/_rels/document.xml.rels"] = contents["word/_rels/document.xml.rels"].replace(
        b"/image\"", b"/hyperlink\"")
    rebuilt(tmp_path / "a.docx", tmp_path / "b.docx", {"word/_rels/document.xml.rels": contents["word/_rels/document.xml.rels"]})
    after = parts(office.neutralise(tmp_path / "b.docx", tmp_path))["word/_rels/document.xml.rels"]
    assert b"linked-image" not in after and b"/hyperlink" in after and b"127.0.0.1:9/hyperlink" in after


def test_html_parts_lose_their_remote_addresses(tmp_path):
    linked_docx(tmp_path / "a.docx", "http://127.0.0.1:9")
    rebuilt(tmp_path / "a.docx", tmp_path / "b.docx", {
        "word/afchunk.htm": b'<html><img src="http://127.0.0.1:9/x.png"><link href="//127.0.0.1:9/s.css"></html>'})
    page = parts(office.neutralise(tmp_path / "b.docx", tmp_path))["word/afchunk.htm"]
    assert b"127.0.0.1:9/x.png" not in page


@pytest.mark.parametrize("formula", [
    b'<c r="A1" t="str"><f>_xlfn.WEBSERVICE("http://x")</f><v>kept</v></c>',
    b'<c r="A1" t="str"><f>WEB&#83;ERVICE("http://x")</f><v>kept</v></c>',
    b'<x:c r="A1" t="str"><x:f>WEBSERVICE("http://x")</x:f><x:v>kept</x:v></x:c>',
    b'<c r="A1" t="str"><f><![CDATA[WEBSERVICE("http://x")]]></f><v>kept</v></c>',
])
def test_web_formulas_in_every_spelling_are_removed(tmp_path, formula):
    sheet = b'<worksheet><sheetData><row r="1">' + formula + b'</row></sheetData></worksheet>'
    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as archive:
        archive.writestr("xl/workbook.xml", b"<workbook/>")
        archive.writestr("xl/sheets/other.xml", sheet)
        archive.writestr("xl/_rels/workbook.xml.rels", EMPTY := office.EMPTY_RELATIONSHIPS)
    page = parts(office.neutralise(tmp_path / "a.xlsx", tmp_path))["xl/sheets/other.xml"]
    assert b"webservice" not in page.lower() and b"kept" in page


def test_web_function_in_defined_names_and_conditional_formats_is_disabled(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as archive:
        archive.writestr("xl/workbook.xml", b'<workbook><definedName name="n">WEBSERVICE("http://x")</definedName></workbook>')
        archive.writestr("xl/worksheets/sheet1.xml", b'<worksheet><cfRule><formula>LEN(webservice("http://x"))&gt;1</formula></cfRule></worksheet>')
    copy = parts(office.neutralise(tmp_path / "a.xlsx", tmp_path))
    assert all(b"webservice" not in data.lower() for data in copy.values())


def test_rtf_templates_links_and_fields_are_disabled(tmp_path):
    (tmp_path / "a.rtf").write_bytes(
        b"{\\rtf1{\\*\\template http://127.0.0.1:9/t.dot}hello {\\field{\\*\\fldinst INCLUDEPICTURE \"http://127.0.0.1:9/p.png\"}}"
        b"{\\object\\objlink{\\*\\objclass Word}}}")
    copy = office.neutralise(tmp_path / "a.rtf", tmp_path)
    data = copy.read_bytes()
    assert b"template" not in data and b"INCLUDEPICTURE " not in data and b"\\objlink" not in data and b"hello" in data


def test_word_makes_no_request_for_junk_parts_or_html_chunks(tmp_path):
    server, hits = listener()
    try:
        base = f"http://127.0.0.1:{server.getsockname()[1]}"
        linked_docx(tmp_path / "a.docx", base)
        rebuilt(tmp_path / "a.docx", tmp_path / "b.docx", {
            "customXml/_rels/junk.xml.rels": b"junk",
            "word/afchunk.htm": f'<html><img src="{base}/chunk.png"></html>'.encode()})
        (tmp_path / "w").mkdir()
        try:
            office.convert_office(tmp_path / "b.docx", tmp_path / "w", "pdf")
        except engine.ConversionError as exc:
            if "Needs Microsoft" in str(exc):
                pytest.skip("no Office converter")
            raise
        import time
        time.sleep(0.5)
        assert hits == []
    finally:
        server.close()


def test_a_staged_file_that_cannot_be_removed_does_not_lose_the_output(tmp_path, monkeypatch):
    make_pdf(tmp_path / "s.pdf", 1)
    real = Path.unlink

    def stubborn(self, missing_ok=False):
        if self.name == "s.pdf":
            raise PermissionError(13, "in use", str(self))
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", stubborn)
    protect.save_output(tmp_path / "s.pdf", tmp_path / "out.pdf")
    monkeypatch.undo()
    assert len(PdfReader(tmp_path / "out.pdf").pages) == 1


def test_a_repair_that_finishes_after_its_row_is_gone_leaves_nothing(tmp_path):
    from doculoom.ui import workers
    copy = tmp_path / "repaired.pdf"
    copy.write_bytes(b"x")
    import threading
    gate, started = threading.Event(), threading.Event()
    inspector = workers.Inspector()

    def work(job):
        def finish():
            started.set()
            gate.wait(5)
            return workers.CheckResult(1, "ok", "Ready", usable=True, repaired=copy)
        return finish

    job = inspector._start(work)
    assert started.wait(5)
    inspector.cancel(job)
    gate.set()
    inspector._pool.waitForDone(5000)
    assert not copy.exists()


def test_percent_signs_in_output_paths_work_for_repair_preview_and_text(tmp_path):
    odd = tmp_path / "a%b"
    odd.mkdir()
    make_pdf(tmp_path / "a.pdf", 1)
    ghostscript.repair_pdf(tmp_path / "a.pdf", odd / "r.pdf")
    assert (odd / "r.pdf").exists()
    ghostscript.render_first_page(tmp_path / "a.pdf", odd / "p.png", 40, 40)
    assert (odd / "p.png").exists()


def test_a_name_tree_that_lists_a_node_twice_does_not_hang_the_merge(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    leaf = writer._add_object(DictionaryObject({
        NameObject("/Names"): ArrayObject([TextStringObject("a"), writer.pages[0].indirect_reference])}))
    root = DictionaryObject({NameObject("/Kids"): ArrayObject([leaf, leaf])})
    for _ in range(40):
        root = DictionaryObject({NameObject("/Kids"): ArrayObject([writer._add_object(root), writer._add_object(root)])})
    writer.root_object[NameObject("/Names")] = DictionaryObject({NameObject("/Dests"): writer._add_object(root)})
    writer.write(tmp_path / "a.pdf")
    result = engine.merge([engine.Source(tmp_path / "a.pdf")], tmp_path / "o.pdf")
    assert result.pages == 1


def test_odd_names_and_annotations_do_not_stop_a_merge(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.root_object[NameObject("/Names")] = TextStringObject("wrong")
    writer.write(tmp_path / "a.pdf")
    assert engine.merge([engine.Source(tmp_path / "a.pdf")], tmp_path / "o.pdf").pages == 1


@pytest.mark.parametrize("mode", ["I;16B", "F"])
def test_big_endian_and_float_pictures_are_not_white_or_black(tmp_path, mode):
    if mode == "F":
        picture = Image.new("F", (20, 10), 0.0)
        picture.paste(1.0, (10, 0, 20, 10))
    else:
        picture = Image.frombytes("I;16B", (20, 10), b"".join(
            (50000 if column >= 10 else 0).to_bytes(2, "big") for _ in range(10) for column in range(20)))
    picture.save(tmp_path / "w.tif")
    paths, _ = convert(tmp_path / "w.tif", tmp_path, "jpg")
    with Image.open(paths[0]) as out:
        grey = out.convert("L")
        assert grey.getpixel((2, 5)) < 30 and grey.getpixel((17, 5)) > 150


def test_twelve_bit_data_in_sixteen_bits_is_stretched(tmp_path):
    picture = Image.frombytes("I;16", (20, 10), b"".join(
        (4000 if column >= 10 else 0).to_bytes(2, "little") for _ in range(10) for column in range(20)))
    picture.save(tmp_path / "w.tif")
    paths, _ = convert(tmp_path / "w.tif", tmp_path, "jpg")
    with Image.open(paths[0]) as out:
        assert out.convert("L").getpixel((17, 5)) > 225


def test_a_bom_text_that_does_not_decode_still_opens(tmp_path):
    (tmp_path / "t.txt").write_bytes(b"\xef\xbb\xbfcaf\xe9")
    got, _, guessed = text.read_text(tmp_path / "t.txt")
    assert "caf" in got and guessed
    (tmp_path / "u.txt").write_bytes("hello".encode("utf-16") + b"\x00")
    assert "hello" in text.read_text(tmp_path / "u.txt")[0]


def test_text_pages_are_black_on_white_with_the_right_margins_even_in_dark_mode(tmp_path):
    (tmp_path / "t.txt").write_text("Hello world\n" * 30)
    script = (
        "import os, sys\n"
        "os.environ['QT_QPA_PLATFORM'] = 'windows'\n"
        f"sys.path.insert(0, r'{Path(engine.__file__).parents[2]}')\n"
        "from PySide6.QtGui import QGuiApplication\n"
        "from PySide6.QtCore import Qt\n"
        "app = QGuiApplication([]); app.styleHints().setColorScheme(Qt.ColorScheme.Dark)\n"
        "from pathlib import Path\n"
        "from doculoom import engine\n"
        f"engine.merge([engine.Source(Path(r'{tmp_path / 't.txt'}'))], r'{tmp_path / 'o.pdf'}', "
        "engine.Options(text_page_numbers=True))\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    ghostscript.run(["-sDEVICE=png16m", "-r50", ghostscript.output_arg(tmp_path / "p.png")], tmp_path / "o.pdf")
    with Image.open(tmp_path / "p.png") as page:
        grey = page.convert("L")
        dark = grey.point(lambda value: 255 if value < 128 else 0).getbbox()
        assert dark is not None
        left_mm, top_mm = dark[0] / 50 * 25.4, dark[1] / 50 * 25.4
        assert 10 <= left_mm <= 20 and 10 <= top_mm <= 20
        assert dark[3] / 50 * 25.4 <= 297 - 5


def test_text_that_would_not_fit_in_a_pdf_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "MAX_TEXT_PAGES", 2)
    (tmp_path / "t.txt").write_text("line of text\n" * 400)
    make_pdf(tmp_path / "a.pdf", 1)
    result = engine.merge([engine.Source(tmp_path / "t.txt"), engine.Source(tmp_path / "a.pdf")], tmp_path / "o.pdf")
    assert "too long for one PDF" in result.skipped[0][1]


def test_excel_with_a_filter_and_hidden_columns_exports_every_row_and_column(tmp_path):
    excel = application("Excel.Application")
    try:
        book = excel.Workbooks.Add()
        sheet = book.Worksheets(1)
        for number in range(1, 7):
            sheet.Cells(number, 1).Value = number
            sheet.Cells(number, 2).Value = f"v{number}"
        sheet.Range("A1:B6").AutoFilter(1, ">3")
        sheet.Columns(2).Hidden = True
        book.SaveAs(str(tmp_path / "f.xlsx"), 51)
        book.Close(False)
    finally:
        excel.Quit()
    saved = office._office_com(tmp_path / "f.xlsx", tmp_path, "csv", [])
    rows = saved[0][0].read_text(encoding="utf-8-sig").splitlines()
    assert rows == [f"{number},v{number}" for number in range(1, 7)]


def test_libreoffice_csv_keeps_sheets_written_as_visible(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as archive:
        archive.writestr("xl/workbook.xml", '<workbook xmlns="x"><sheets><sheet name="One" state="visible"/>'
                         '<sheet name="Two" state="hidden"/></sheets></workbook>')
    assert office._hidden_sheets(tmp_path / "a.xlsx") == {"Two"}
