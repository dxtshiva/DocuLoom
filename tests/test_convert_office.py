import zipfile

import pytest
import pythoncom
import win32com.client

from doculoom import engine
from doculoom.engine import office
from test_convert import convert, words_pdf

OLE = bytes.fromhex("D0CF11E0A1B11AE1")
HINDI = "बिक्री"


def application(name):
    pythoncom.CoInitialize()
    try:
        app = win32com.client.DispatchEx(name)
    except Exception:
        pytest.skip(f"{name} is not installed")
    app.DisplayAlerts = 0 if name != "PowerPoint.Application" else 1
    return app


@pytest.fixture(scope="module")
def documents(tmp_path_factory):
    """A Word, Excel (two sheets), and PowerPoint file made by Office."""
    folder = tmp_path_factory.mktemp("office")
    word, excel, powerpoint = (application(f"{name}.Application") for name in ("Word", "Excel", "PowerPoint"))
    try:
        document = word.Documents.Add()
        document.Content.Text = "Quarterly report"
        document.SaveAs2(str(folder / "note.docx"), 16)
        document.Close(False)
        book = excel.Workbooks.Add()
        first = book.Worksheets(1)
        first.Name = "Sales"
        first.Range("A1").Value = HINDI
        first.Range("B1").Value = 40
        second = book.Worksheets.Add(None, first)
        second.Name = "Costs 2026"
        second.Range("A1").Value = "rent"
        book.SaveAs(str(folder / "book.xlsx"), 51)
        book.Close(False)
        deck = powerpoint.Presentations.Add(False)
        deck.Slides.Add(1, 12)
        deck.SaveAs(str(folder / "deck.pptx"))
        deck.Close()
    finally:
        for app in (word, excel, powerpoint):
            app.Quit()
    return folder


@pytest.fixture(params=["Office", "LibreOffice"])
def engine_used(request, monkeypatch):
    if request.param == "LibreOffice":
        if office._find_soffice() is None:
            pytest.skip("LibreOffice is not installed")

        def unavailable(*args):
            raise office.NoOffice()

        monkeypatch.setattr(office, "_office_com", unavailable)
    return request.param


def looks_like(path, target):
    data = path.read_bytes()
    if target in ("doc", "xls", "ppt"):
        return data.startswith(OLE)
    if target == "rtf":
        return data.startswith(b"{\\rtf")
    part = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}[target]
    with zipfile.ZipFile(path) as archive:
        return part in archive.namelist()


@pytest.mark.parametrize("source,target", [
    ("note.docx", "doc"), ("note.docx", "rtf"), ("book.xlsx", "xls"), ("deck.pptx", "ppt"),
])
def test_office_files_change_format_and_back(documents, engine_used, tmp_path, source, target):
    paths, _ = convert(documents / source, tmp_path, target)
    assert paths[0].name == f"{source.split('.')[0]}.{target}" and looks_like(paths[0], target)
    modern = source.split(".")[1]
    again, _ = convert(paths[0], tmp_path, modern)
    assert looks_like(again[0], modern)


def test_excel_gives_one_csv_per_sheet(documents, engine_used, tmp_path):
    paths, _ = convert(documents / "book.xlsx", tmp_path, "csv")
    assert [path.name for path in paths] == ["book_Sales.csv", "book_Costs 2026.csv"]
    first = paths[0].read_bytes()
    assert first.startswith(b"\xef\xbb\xbf")
    assert first.decode("utf-8-sig").strip() == f"{HINDI},40"
    assert paths[1].read_text(encoding="utf-8-sig").strip() == "rent"


def test_characters_that_a_file_name_cannot_hold_are_replaced(tmp_path):
    excel = application("Excel.Application")
    try:
        book = excel.Workbooks.Add()
        book.Worksheets(1).Name = "In <2026>"
        book.Worksheets(1).Range("A1").Value = "x"
        book.SaveAs(str(tmp_path / "a.xlsx"), 51)
        book.Close(False)
    finally:
        excel.Quit()
    paths, _ = convert(tmp_path / "a.xlsx", tmp_path, "csv")
    assert [path.name for path in paths] == ["a_In _2026_.csv"]


def test_missing_office_software_is_reported(tmp_path, monkeypatch):
    def unavailable(*args):
        raise office.NoOffice()

    monkeypatch.setattr(office, "_office_com", unavailable)
    monkeypatch.setattr(office, "_find_soffice", lambda: None)
    with zipfile.ZipFile(tmp_path / "a.docx", "w") as archive:
        archive.writestr("word/document.xml", "<x/>")
    with pytest.raises(engine.ConversionError, match="Needs Microsoft Office or LibreOffice"):
        convert(tmp_path / "a.docx", tmp_path, "doc")
