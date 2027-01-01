"""Make and read lists of file names with their passwords."""
import csv
import io
import re
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from posixpath import join, normpath
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from doculoom.engine import text
from doculoom.engine.kinds import ConversionError

HEADING = ("File name", "Password")
MAX_PART_BYTES = 50_000_000
EXCEL_DIGITS = 15
MAX_EXPONENT = 308
SEPARATORS = ",;\t"
DATE_FORMATS = {*range(14, 23), *range(27, 37), *range(45, 48), *range(50, 59)}
NOT_A_LIST = "This is not a list DocuLoom can read. Save it in Excel as .xlsx without a password, or as .csv"

NUMBER = "A number: zeros at the front may be missing"
LONG_NUMBER = f"A number: Excel keeps only {EXCEL_DIGITS} digits"
CHANGED = "Excel may have changed this"
DATE = "Looks like a date: Excel may have changed it"
STORED_DATE = "Stored as a date: type it again in a Text cell"
ERROR = "The cell holds an error"
EMPTY = "No password"
SPACES = "Has a space at an end or a hidden character"
COMMA = "There may be a comma in the password"
NO_NAME = "No file name"
NOT_LISTED = "Not in the list in DocuLoom"
SAME_NAME = "Several files have this name"
TWICE = "Listed more than once"

SHEET = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
LIST_PARTS = {
    "[Content_Types].xml":
        f'<Types xmlns="{PACKAGE}/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{TYPE}.sheet.main+xml"/>'
        f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{TYPE}.worksheet+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{TYPE}.styles+xml"/></Types>',
    "_rels/.rels":
        f'<Relationships xmlns="{PACKAGE}/relationships">'
        f'<Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    "xl/workbook.xml":
        f'<workbook {SHEET} xmlns:r="{OFFICE}"><sheets><sheet name="Passwords" sheetId="1" r:id="rId1"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels":
        f'<Relationships xmlns="{PACKAGE}/relationships">'
        f'<Relationship Id="rId1" Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{OFFICE}/styles" Target="styles.xml"/></Relationships>',
    "xl/styles.xml":
        f'<styleSheet {SHEET}><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="2"><xf/><xf numFmtId="49" applyNumberFormat="1"/></cellXfs></styleSheet>',
}


@dataclass
class Entry:
    """A line of a list. The row is the position of its file, and a doubtful line has a note."""
    name: str
    password: str = field(default="", repr=False)
    note: str = ""
    usable: bool = True
    row: int = -1


def write_list(path, names):
    """Save an Excel list with these file names and an empty password column, both with text cells."""
    def cell(column, number, value):
        content = f'<is><t xml:space="preserve">{escape(value)}</t></is>' if value else ""
        return f'<c r="{column}{number}" s="1" t="inlineStr">{content}</c>' if value else f'<c r="{column}{number}" s="1"/>'

    rows = [HEADING, *((name, "") for name in dict.fromkeys(names))]
    body = "".join(f'<row r="{number}">{cell("A", number, name)}{cell("B", number, password)}</row>'
                   for number, (name, password) in enumerate(rows, 1))
    sheet = (f'<worksheet {SHEET}><cols><col min="1" max="2" width="36" style="1" customWidth="1"/></cols>'
             f'<sheetData>{body}</sheetData></worksheet>')
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, part in {**LIST_PARTS, "xl/worksheets/sheet1.xml": sheet}.items():
            archive.writestr(name, f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>{part}')
    Path(path).write_bytes(packed.getvalue())


def _tag(element):
    return element.tag.rpartition("}")[2]


def _children(element, tag):
    return [child for child in element if _tag(child) == tag]


def _part(archive, name):
    """Return the root element of an XML part, or None when the file has no such part."""
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    data = archive.read(info) if info.file_size <= MAX_PART_BYTES else b"<!DOCTYPE"
    if b"<!DOCTYPE" in data:
        raise ConversionError(NOT_A_LIST)
    return ElementTree.fromstring(data)


def _words(element):
    """Return the text of a cell or shared string, without the reading aids for Japanese."""
    if _tag(element) == "t":
        return element.text or ""
    return "".join(_words(child) for child in element if _tag(child) != "rPh")


def _date_styles(styles):
    """Return the numbers of the cell styles that show a date or a time."""
    if styles is None:
        return set()
    custom = {}
    for group in _children(styles, "numFmts"):
        for entry in group:
            code = re.sub(r'"[^"]*"|\\.|_.|\*.|\[(?![hms]+\])[^\]]*\]', "", entry.get("formatCode", ""), flags=re.I)
            custom[int(entry.get("numFmtId"))] = bool(re.search("[ymdhs]", code, re.I))
    formats = [int(entry.get("numFmtId", 0)) for group in _children(styles, "cellXfs") for entry in group]
    return {number for number, used in enumerate(formats) if custom.get(used, used in DATE_FORMATS)}


def _first_sheet(archive):
    """Return the root element of the first sheet."""
    workbook, links = _part(archive, "xl/workbook.xml"), _part(archive, "xl/_rels/workbook.xml.rels")
    if workbook is None or links is None:
        raise ConversionError(NOT_A_LIST)
    targets = {link.get("Id"): link.get("Target", "") for link in links}
    for sheets in _children(workbook, "sheets"):
        for sheet in sheets:
            link = next((value for key, value in sheet.attrib.items() if key.endswith("}id")), "")
            root = _part(archive, normpath(join("/xl", targets.get(link, ""))).lstrip("/"))
            if root is not None:
                return root
    raise ConversionError(NOT_A_LIST)


def _cell(cell, shared, dates):
    """Return (text, note, usable) for a cell of an Excel sheet."""
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return _words(cell), "", True
    value = next((child.text or "" for child in _children(cell, "v")), "")
    if kind == "s":
        return shared[int(value)], "", True
    if kind == "e":
        return "", ERROR, False
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE", CHANGED, True
    if kind != "n" or not value:
        return value, "", True
    if int(cell.get("s", 0)) in dates:
        return "", STORED_DATE, False
    number = Decimal(value)
    if number.adjusted() > MAX_EXPONENT:
        raise ValueError(value)
    if number != number.to_integral_value():
        return format(number, "f"), CHANGED, True
    digits = format(number.to_integral_value(), "f")
    return digits, LONG_NUMBER if len(digits.lstrip("-")) > EXCEL_DIGITS else NUMBER, True


def _read_excel(path):
    """Yield the first two cells of every row in the first sheet, each as (text, note, usable)."""
    with zipfile.ZipFile(path) as archive:
        sheet = _first_sheet(archive)
        strings = _part(archive, "xl/sharedStrings.xml")
        shared = [_words(entry) for entry in strings] if strings is not None else []
        dates = _date_styles(_part(archive, "xl/styles.xml"))
        for data in _children(sheet, "sheetData"):
            for row in data:
                found = {re.sub(r"\d", "", cell.get("r", "")) or "AB"[place:place + 1]: cell
                         for place, cell in enumerate(row)}
                yield [_cell(found[column], shared, dates) if column in found else ("", "", True) for column in "AB"]


def _plain(value):
    """Return why Excel may have changed this text of a CSV file, or an empty string."""
    if re.fullmatch(r"[1-9]\d*|0", value):
        return NUMBER
    if re.fullmatch(r"-?\d(\.\d+)?E[+-]\d+|TRUE|FALSE|#[A-Z/0!?]+", value):
        return CHANGED
    if re.fullmatch(r"\d{1,4}([-/.])\d{1,2}\1\d{1,4}|\d{1,2}-[A-Za-z]{3}(-\d{2,4})?", value):
        return DATE
    return ""


def _read_csv(path):
    """Yield the first two values of every line of a CSV file, each as (text, note, usable)."""
    text.check(path)
    content, _, _ = text.read_text(path)
    first = next((line for line in content.splitlines() if line.strip()), "")
    separator = next((letter for letter in first if letter in SEPARATORS), ",")
    columns = None
    for line in csv.reader(io.StringIO(content, newline=""), delimiter=separator):
        columns = len(line) if columns is None else columns
        name, password, *_ = [*line, "", ""]
        extra = any(line[max(columns, 2):])
        yield (name, "", True), (password, COMMA if extra else _plain(password), True)


def read_list(path):
    """Return the lines of an .xlsx or .csv list: the file name in the first column and the password in the second."""
    read = {".xlsx": _read_excel, ".csv": _read_csv}.get(Path(path).suffix.lower())
    if read is None:
        raise ConversionError(NOT_A_LIST)
    entries = []
    try:
        for (name, _, _), (password, note, usable) in read(path):
            name = name.strip()
            if usable and not password:
                note, usable = EMPTY, False
            elif usable and (password != password.strip() or not password.isprintable()):
                note = SPACES
            heading = not entries and (name.casefold(), password.strip().casefold()) == tuple(map(str.casefold, HEADING))
            if (name or password or note != EMPTY) and not heading:
                entries.append(Entry(name, password, note, usable))
    except (zipfile.BadZipFile, ElementTree.ParseError, csv.Error, ValueError, ArithmeticError, IndexError) as exc:
        raise ConversionError(NOT_A_LIST) from exc
    return entries


def _key(name):
    """Return a file name without .pdf, the same for capital and small letters."""
    name = unicodedata.normalize("NFC", name).casefold()
    return name[:-4] if name.endswith(".pdf") else name


def match_list(entries, names):
    """Give each line the position of its file, or the reason why it has none, and return how many files have no line."""
    places = {}
    for row, name in enumerate(names):
        places.setdefault(_key(name), []).append(row)
    listed = Counter(_key(entry.name) for entry in entries)
    for entry in entries:
        rows = places.get(_key(entry.name), [])
        reason = (NO_NAME if not entry.name else NOT_LISTED if not rows else SAME_NAME if len(rows) > 1
                  else TWICE if listed[_key(entry.name)] > 1 else "")
        if reason:
            entry.note, entry.usable = reason, False
        else:
            entry.row = rows[0]
    return sum(len(rows) for key, rows in places.items() if key not in listed)
