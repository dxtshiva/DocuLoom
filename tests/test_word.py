import io
import zipfile

import pytest
from docx import Document
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject, TextStringObject,
)

from doculoom import engine
from test_convert import convert

RED_PICTURE = "q 100 0 0 60 72 {y} cm BI /W 2 /H 2 /CS /RGB /BPC 8 /F /AHx ID FF0000FF0000FF0000FF0000> EI Q\n"


def build(path, *pages, size=(595, 842)):
    """Write a PDF from content streams that use /F1 (plain) and /F2 (bold)."""
    writer = PdfWriter()
    fonts = DictionaryObject()
    for key, base in (("/F1", "/Helvetica"), ("/F2", "/Helvetica-Bold")):
        fonts[NameObject(key)] = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(base),
        }))
    for content in pages:
        page = writer.add_blank_page(*size)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = StreamObject()
        stream._data = content.encode("latin-1")
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    return path


def text(x, y, words, size=11, font="F1"):
    return f"BT /{font} {size} Tf {x} {y} Td ({words}) Tj ET\n"


def word(tmp_path, *pages):
    paths, note = convert(build(tmp_path / "a.pdf", *pages), tmp_path, "docx")
    return Document(paths[0]), note


def lines(document):
    return [paragraph.text for paragraph in document.paragraphs if paragraph.text]


def test_wrapped_lines_join_and_short_lines_stay_apart(tmp_path):
    page = (text(72, 700, "The quarterly figures were collected from every regional office and then")
            + text(72, 687, "checked twice before they were added to this report for the board.")
            + text(72, 640, "Asha Rao") + text(72, 627, "Accounts office") + text(72, 614, "Second floor"))
    document, note = word(tmp_path, page)
    assert lines(document) == [
        "The quarterly figures were collected from every regional office and then "
        "checked twice before they were added to this report for the board.",
        "Asha Rao", "Accounts office", "Second floor",
    ]
    assert note == "Layout is simplified, so check the result"


def test_large_text_becomes_a_heading_and_bold_is_kept(tmp_path):
    page = (text(72, 750, "Annual Report", 24, "F2") + text(72, 700, "Sales grew by twelve percent over the year.")
            + text(72, 660, "Costs fell in the same period, which helped the margin.")
            + text(72, 620, "Important", 11, "F2"))
    document, _ = word(tmp_path, page)
    styles = {paragraph.text: paragraph.style.name for paragraph in document.paragraphs if paragraph.text}
    assert styles["Annual Report"] == "Heading 1"
    assert styles["Sales grew by twelve percent over the year."] == "Normal"
    bold = [run.text for paragraph in document.paragraphs for run in paragraph.runs if run.bold]
    assert "Important" in bold


def test_a_ruled_table_becomes_a_word_table_in_its_place(tmp_path):
    grid = "".join(f"72 {y} m 372 {y} l S\n" for y in (600, 580, 560, 540))
    grid += "".join(f"{x} 540 m {x} 600 l S\n" for x in (72, 222, 372))
    cells = [("Region", "Total"), ("North", "40"), ("South", "55")]
    body = "".join(text(80, 586 - 20 * r, a) + text(230, 586 - 20 * r, b) for r, (a, b) in enumerate(cells))
    page = text(72, 650, "Sales by region") + grid + body + text(72, 500, "Figures are in lakhs.")
    document, _ = word(tmp_path, page)
    assert [[cell.text for cell in row.cells] for row in document.tables[0].rows] == [list(row) for row in cells]
    assert lines(document) == ["Sales by region", "Figures are in lakhs."]
    blocks = [child.tag.split("}")[1] for child in document.element.body]
    assert blocks.index("tbl") > blocks.index("p")


def test_two_columns_are_read_one_after_the_other(tmp_path):
    left = ["alpha line one of the left column", "alpha line two of the left column",
            "alpha line three of the left side"]
    right = ["beta line one of the right column", "beta line two of the right column",
             "beta line three of the right side"]
    page = "".join(text(60, 700 - 13 * i, a) + text(340, 700 - 13 * i, b) for i, (a, b) in enumerate(zip(left, right)))
    document, _ = word(tmp_path, page)
    joined = " ".join(lines(document))
    assert joined.index("alpha line three") < joined.index("beta line one")


def test_pictures_and_page_breaks_are_kept(tmp_path):
    first = text(72, 750, "Page one") + RED_PICTURE.format(y=600)
    document, _ = word(tmp_path, first, text(72, 750, "Page two"))
    assert len(document.inline_shapes) == 1
    assert round(document.inline_shapes[0].width.pt) == 100
    second = next(paragraph for paragraph in document.paragraphs if paragraph.text == "Page two")
    assert second.paragraph_format.page_break_before


def test_pictures_without_text_are_noted(tmp_path):
    document, note = word(tmp_path, RED_PICTURE.format(y=600))
    assert len(document.inline_shapes) == 1 and note == "This PDF has no text, only pictures"


def test_empty_pdf_makes_no_word_document(tmp_path):
    with pytest.raises(engine.ConversionError, match="No text found in this PDF"):
        word(tmp_path, "")


def test_page_range_applies(tmp_path):
    build(tmp_path / "a.pdf", text(72, 750, "first page"), text(72, 750, "second page"))
    paths, _ = convert(engine.Source(tmp_path / "a.pdf", "2"), tmp_path, "docx")
    assert lines(Document(paths[0])) == ["second page"]


def filled_form(path):
    build(path, text(72, 750, "Name of applicant"))
    writer = PdfWriter(clone_from=path)
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    look = StreamObject()
    look._data = b"BT /F1 12 Tf 2 6 Td (Asha Rao) Tj ET"
    look.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject([FloatObject(v) for v in (0, 0, 200, 20)]),
        NameObject("/Resources"): DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}),
    })
    field = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject("name"),
        NameObject("/V"): TextStringObject("Asha Rao"), NameObject("/F"): NumberObject(4),
        NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (72, 700, 272, 720)]),
        NameObject("/AP"): DictionaryObject({NameObject("/N"): writer._add_object(look)}),
    }))
    writer.pages[0][NameObject("/Annots")] = ArrayObject([field])
    writer.root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject([field])})
    writer.write(path)
    return path


def test_filled_form_values_are_in_the_document(tmp_path):
    paths, _ = convert(filled_form(tmp_path / "a.pdf"), tmp_path, "docx")
    assert lines(Document(paths[0])) == ["Name of applicant", "Asha Rao"]


def test_annotations_held_in_a_separate_object_are_read(tmp_path):
    filled_form(tmp_path / "a.pdf")
    writer = PdfWriter(clone_from=tmp_path / "a.pdf")
    page = writer.pages[0]
    page[NameObject("/Annots")] = writer._add_object(page["/Annots"])
    writer.write(tmp_path / "b.pdf")
    paths, _ = convert(tmp_path / "b.pdf", tmp_path, "docx")
    assert lines(Document(paths[0])) == ["Name of applicant", "Asha Rao"]


@pytest.mark.parametrize("cm", ["100 0 0 60 2000 2000", "100 0 0 60 -95 100"])
def test_a_picture_outside_the_page_does_not_stop_the_conversion(tmp_path, cm):
    picture = RED_PICTURE.replace("100 0 0 60 72 {y}", cm)
    document, _ = word(tmp_path, text(72, 750, "Still here") + picture)
    assert lines(document) == ["Still here"]


def test_page_whose_origin_is_not_zero(tmp_path):
    path = build(tmp_path / "a.pdf", text(172, 850, "Heading row") + RED_PICTURE.replace("72 {y}", "172 700"))
    writer = PdfWriter(clone_from=path)
    writer.pages[0].mediabox.lower_left = (100, 100)
    writer.pages[0].mediabox.upper_right = (695, 942)
    writer.write(path)
    paths, _ = convert(path, tmp_path, "docx")
    document = Document(paths[0])
    assert lines(document) == ["Heading row"] and len(document.inline_shapes) == 1
    with zipfile.ZipFile(paths[0]) as archive:
        name = next(name for name in archive.namelist() if "/media/" in name)
        with Image.open(io.BytesIO(archive.read(name))) as image:
            red, green, blue = image.convert("RGB").getpixel((image.width // 2, image.height // 2))
            assert red > 200 and green < 60 and blue < 60


def test_very_narrow_page(tmp_path):
    path = build(tmp_path / "a.pdf", text(95, 100, "Hi") + RED_PICTURE.replace("100 0 0 60 72 {y}", "40 0 0 40 90 20"),
                 size=(150, 150))
    paths, _ = convert(path, tmp_path, "docx")
    assert Document(paths[0]).inline_shapes[0].width > 0


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_picture_on_a_turned_page(tmp_path, turn):
    path = build(tmp_path / "a.pdf", text(72, 750, "Turned page") + RED_PICTURE.format(y=600))
    writer = PdfWriter(clone_from=path)
    writer.pages[0].rotate(turn)
    writer.write(path)
    paths, _ = convert(path, tmp_path, "docx")
    with zipfile.ZipFile(paths[0]) as archive:
        name = next(name for name in archive.namelist() if "/media/" in name)
        with Image.open(io.BytesIO(archive.read(name))) as image:
            red, green, blue = image.convert("RGB").getpixel((image.width // 2, image.height // 2))
            assert red > 200 and green < 60 and blue < 60


def test_table_on_a_page_whose_origin_is_not_zero(tmp_path):
    grid = "".join(f"172 {y} m 372 {y} l S\n" for y in (700, 680, 660))
    grid += "".join(f"{x} 660 m {x} 700 l S\n" for x in (172, 272, 372))
    body = "".join(text(180, y, word) for y, word in ((686, "a"), (666, "c"))) + text(280, 686, "b") + text(280, 666, "d")
    path = build(tmp_path / "a.pdf", grid + body)
    writer = PdfWriter(clone_from=path)
    writer.pages[0].mediabox.lower_left = (100, 100)
    writer.pages[0].mediabox.upper_right = (695, 942)
    writer.write(path)
    paths, _ = convert(path, tmp_path, "docx")
    document = Document(paths[0])
    assert [[cell.text for cell in row.cells] for row in document.tables[0].rows] == [["a", "b"], ["c", "d"]]
    assert lines(document) == []
