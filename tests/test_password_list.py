import re
import zipfile

import pytest

from doculoom import engine
from doculoom.engine import password_list as lists

STYLES = (f'<styleSheet {lists.SHEET}><numFmts count="3"><numFmt numFmtId="164" formatCode="dd\\-mm\\-yyyy"/>'
          '<numFmt numFmtId="165" formatCode="[Red]0&quot;days&quot;"/><numFmt numFmtId="166" formatCode="[h]:mm"/></numFmts>'
          '<cellXfs count="5"><xf/><xf numFmtId="14"/><xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="166"/></cellXfs>'
          '</styleSheet>')


def excel(path, *cells, shared=()):
    """Write a list whose password cells are given as XML, for the files a, b, c, and so on."""
    rows = "".join(f'<row r="{number}"><c r="A{number}" t="inlineStr"><is><t>{chr(96 + number)}</t></is></c>'
                   f'{cell.replace("<c", f"""<c r="B{number}" """, 1)}</row>' for number, cell in enumerate(cells, 1))
    parts = {**lists.LIST_PARTS, "xl/styles.xml": STYLES,
             "xl/worksheets/sheet1.xml": f"<worksheet {lists.SHEET}><sheetData>{rows}</sheetData></worksheet>",
             "xl/sharedStrings.xml": f"<sst {lists.SHEET}>{''.join(shared)}</sst>"}
    with zipfile.ZipFile(path, "w") as archive:
        for name, part in parts.items():
            archive.writestr(name, part)
    return path


def read(path):
    return [(entry.name, entry.password, entry.note, entry.usable) for entry in engine.read_list(path)]


def csv_file(tmp_path, content, encoding="utf-8-sig"):
    path = tmp_path / "list.csv"
    path.write_bytes(content.encode(encoding))
    return path


def test_a_made_list_has_the_names_once_and_empty_text_cells(tmp_path):
    path = tmp_path / "list.xlsx"
    engine.write_list(path, ["a & b <1>.pdf", "पर्ची.pdf", "a & b <1>.pdf"])
    assert read(path) == [("a & b <1>.pdf", "", lists.EMPTY, False), ("पर्ची.pdf", "", lists.EMPTY, False)]
    with zipfile.ZipFile(path) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
    assert set(re.findall(r'<c r="[AB]\d" s="(\d)"', sheet)) == {"1"} and sheet.count("<c ") == 6


def test_excel_cells_stored_as_text_are_taken_as_they_are(tmp_path):
    path = excel(tmp_path / "list.xlsx", '<c t="s"><v>0</v></c>', '<c t="s"><v>1</v></c>', '<c t="str"><f>A1</f><v>made@1</v></c>',
                 shared=["<si><t>00123</t></si>", "<si><r><t>two </t></r><r><t>parts</t></r><rPh><t>x</t></rPh></si>"])
    assert read(path) == [("a", "00123", "", True), ("b", "two parts", "", True), ("c", "made@1", "", True)]


@pytest.mark.parametrize("cell, password, note, usable", [
    ("<c><v>9876543210</v></c>", "9876543210", lists.NUMBER, True),
    ('<c s="3"><v>12</v></c>', "12", lists.NUMBER, True),
    ("<c><v>1.23456789012345E+15</v></c>", "1234567890123450", lists.LONG_NUMBER, True),
    ("<c><v>12.5</v></c>", "12.5", lists.CHANGED, True),
    ('<c t="b"><v>1</v></c>', "TRUE", lists.CHANGED, True),
    ('<c s="1"><v>33100</v></c>', "", lists.STORED_DATE, False),
    ('<c s="2"><v>33100</v></c>', "", lists.STORED_DATE, False),
    ('<c s="4"><v>0.5</v></c>', "", lists.STORED_DATE, False),
    ('<c t="e"><v>#NAME?</v></c>', "", lists.ERROR, False),
    ("<c/>", "", lists.EMPTY, False),
    ('<c t="inlineStr"><is><t xml:space="preserve">secret </t></is></c>', "secret ", lists.SPACES, True),
])
def test_excel_cells_that_are_not_plain_text_are_marked(tmp_path, cell, password, note, usable):
    assert read(excel(tmp_path / "list.xlsx", cell)) == [("a", password, note, usable)]


@pytest.mark.parametrize("password, note", [
    ("Ravi@2024", ""), ("00123", ""), ("123", lists.NUMBER), ("0", lists.NUMBER), ("1.23457E+15", lists.CHANGED),
    ("#NAME?", lists.CHANGED), ("15-08-1990", lists.DATE), ("15/8/90", lists.DATE), ("15-Aug-90", lists.DATE),
    ("15-08/1990", ""), ("पासवर्ड", ""), ("=abc12", ""), (" x", lists.SPACES),
])
def test_csv_passwords_that_excel_may_have_changed_are_marked(tmp_path, password, note):
    assert read(csv_file(tmp_path, f"File name,Password\r\na.pdf,{password}\r\n")) == [("a.pdf", password, note, True)]


@pytest.mark.parametrize("content, encoding", [
    ("a.pdf;x,y\r\nb.pdf;z\r\n", "utf-8"), ("a.pdf\tx,y\r\nb.pdf\tz\r\n", "utf-16"), ('\r\na.pdf,"x,y"\r\nb.pdf,z', "utf-8-sig"),
])
def test_csv_separators_and_encodings(tmp_path, content, encoding):
    assert read(csv_file(tmp_path, content, encoding)) == [("a.pdf", "x,y", "", True), ("b.pdf", "z", "", True)]


def test_a_comma_in_a_csv_password_is_noticed(tmp_path):
    assert read(csv_file(tmp_path, "FILE NAME, password\na.pdf,x,y\n"))[0][2:] == (lists.COMMA, True)
    wide = csv_file(tmp_path, "File name,Password,Team\na.pdf,x,Sales\n")
    assert read(wide) == [("a.pdf", "x", "", True)]


@pytest.mark.parametrize("name, data", [
    ("list.xlsx", b"no zip"), ("list.xls", b"\xd0\xcf\x11\xe0"), ("list.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)), ("list.txt", b"a,b"),
])
def test_other_files_are_refused_with_advice(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(engine.ConversionError, match="Save it in Excel as .xlsx without a password"):
        engine.read_list(tmp_path / name)


def test_a_list_that_declares_its_own_entities_is_refused(tmp_path):
    path = excel(tmp_path / "list.xlsx", "<c/>")
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    parts["xl/sharedStrings.xml"] = b'<!DOCTYPE x [<!ENTITY a "aaaa">]><sst><si><t>&a;</t></si></sst>'
    with zipfile.ZipFile(path, "w") as archive:
        for name, part in parts.items():
            archive.writestr(name, part)
    with pytest.raises(engine.ConversionError):
        engine.read_list(path)


def test_lines_find_their_files_by_exact_name(tmp_path):
    names = ["Slip_1042.pdf", "slip_104.PDF", "\u0958लम.pdf", "same.pdf", "Same.pdf", "twice.pdf", "unlisted.pdf"]
    path = csv_file(tmp_path, "slip_1042,p1\nSLIP_104.pdf,p2\n\u0915\u093cलम,p3\nsame,p4\ntwice,p5\ntwice.pdf,p5\n1042,p6\n,p7\n")
    entries = engine.read_list(path)
    assert engine.match_list(entries, names) == 1
    assert [(entry.row, entry.note) for entry in entries] == [
        (0, ""), (1, ""), (2, ""), (-1, lists.SAME_NAME), (-1, lists.TWICE), (-1, lists.TWICE), (-1, lists.NOT_LISTED),
        (-1, lists.NO_NAME)]
    assert [entry.usable for entry in entries] == [True] * 3 + [False] * 5


def test_passwords_are_not_shown_when_a_line_is_printed():
    assert "secret" not in repr(lists.Entry("a.pdf", "secret"))


def test_a_number_too_large_for_excel_is_refused(tmp_path):
    with pytest.raises(engine.ConversionError):
        engine.read_list(excel(tmp_path / "list.xlsx", "<c><v>1E+99999999</v></c>"))
