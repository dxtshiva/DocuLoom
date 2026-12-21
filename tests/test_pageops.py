import hashlib
import zlib

import pdfplumber
import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from pypdf.generic import (
    ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject,
)

from doculoom import engine
from doculoom.engine import Cancelled, ConversionError, PageSettings, Source, pages_file, parse_pages, spec_problem
from doculoom.engine.pageops import blank_pages, new_order, parse_insert


def text_stream(writer, text, height, size=30):
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 {size} Tf 20 {height - 60} Td ({text}) Tj ET".encode())
    return writer._add_object(stream)


def marked_pdf(path, labels, sizes=None, rotations=None, form=False, outline=False, link=False, page_labels=False):
    """Write a PDF whose pages carry the given text, optionally with form fields, bookmarks, a link, and labels."""
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")}))
    fields = ArrayObject()
    for number, label in enumerate(labels):
        width, height = (sizes or {}).get(number, (300, 400))
        page = writer.add_blank_page(width, height)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        page[NameObject("/Contents")] = text_stream(writer, label, height)
        if rotations and number in rotations:
            page.rotate(rotations[number])
        if form:
            widget = DictionaryObject({
                NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject(f"field{number}"),
                NameObject("/V"): TextStringObject(f"value-{label}"),
                NameObject("/Rect"): ArrayObject([FloatObject(value) for value in (20, 20, 120, 50)])})
            reference = writer._add_object(widget)
            page[NameObject("/Annots")] = ArrayObject([reference])
            fields.append(reference)
    if form:
        writer.root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): fields})
    if outline:
        for number, label in enumerate(labels):
            writer.add_outline_item(title=f"Mark {label}", page_number=number)
    if link and len(labels) > 3:
        writer.add_annotation(page_number=0, annotation=Link(rect=(200, 20, 280, 60), target_page_index=3))
    if page_labels:
        writer.set_page_label(0, len(labels) - 1, style="/D", prefix="P-")
    writer.add_metadata({"/Title": "The title", "/Author": "The author"})
    writer.write(path)
    return path


def texts(path):
    """Return the text of every page, ignoring the form fields."""
    with pdfplumber.open(path) as pdf:
        return [(page.extract_text() or "").strip() for page in pdf.pages]


def run(path, settings, tmp_path, pages="", password="", out="out", **kwargs):
    folder = tmp_path / out
    folder.mkdir(exist_ok=True)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    written, note = pages_file(Source(path, pages, password=password), folder, work, settings, **kwargs)
    return written, note


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def outline_titles(path):
    reader = PdfReader(path)

    def walk(items):
        for item in items:
            if isinstance(item, list):
                yield from walk(item)
            else:
                yield item.title, reader.get_destination_page_number(item)

    return list(walk(reader.outline))


@pytest.mark.parametrize("spec, total, expected", [
    ("odd", 5, [0, 2, 4]), ("even", 5, [1, 3]), ("last", 5, [4]), ("2-last", 5, [1, 2, 3, 4]),
    ("1,last", 5, [0, 4]), ("ODD", 4, [0, 2]), ("LAST", 3, [2]), ("-last", 3, [0, 1, 2]), ("2-", 4, [1, 2, 3]),
])
def test_page_words(spec, total, expected):
    assert parse_pages(spec, total) == expected


@pytest.mark.parametrize("spec, total", [
    ("even", 1), ("5-1", 5), ("last-2", 5), ("odd-3", 5), ("lastx", 5), ("0", 3), ("1-last-3", 5), ("last", 0),
])
def test_bad_page_words(spec, total):
    with pytest.raises(ValueError):
        parse_pages(spec, total)


def test_extract_keeps_what_belongs_to_the_pages(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [f"P{n}" for n in range(1, 7)], form=True, outline=True, link=True,
                     page_labels=True)
    before = sha(src)
    written, note = run(src, PageSettings("extract"), tmp_path, "2-4")
    assert [path.name for path in written] == ["a_extracted.pdf"]
    out = written[0]
    assert texts(out) == ["P2", "P3", "P4"]
    reader = PdfReader(out)
    assert sorted(str(f["/V"]) for f in reader.get_fields().values()) == ["value-P2", "value-P3", "value-P4"]
    assert outline_titles(out) == [("Mark P2", 0), ("Mark P3", 1), ("Mark P4", 2)]
    assert reader.page_labels == ["P-2", "P-3", "P-4"]
    assert reader.metadata.title == "The title" and reader.metadata.author == "The author"
    assert sha(src) == before


def test_extract_keeps_a_link_whose_target_was_kept(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [f"P{n}" for n in range(1, 7)], link=True)
    written, _ = run(src, PageSettings("extract"), tmp_path, "1,4")
    reader = PdfReader(written[0])
    links = [a.get_object() for a in reader.pages[0]["/Annots"] if a.get_object()["/Subtype"] == "/Link"]
    assert len(links) == 1
    assert reader.get_page_number(links[0]["/Dest"][0].get_object()) == 1
    written, _ = run(src, PageSettings("extract"), tmp_path, "1-2", out="lost")
    assert not [a for a in PdfReader(written[0]).pages[0].get("/Annots", []) if a.get_object()["/Subtype"] == "/Link"
                and "/Dest" in a.get_object() and a.get_object()["/Dest"][0].get_object() in
                [p.get_object() for p in PdfReader(written[0]).pages]]


def test_extract_in_the_order_typed_and_repeats(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D"])
    written, _ = run(src, PageSettings("extract"), tmp_path, "3,1,1")
    assert texts(written[0]) == ["C", "A", "A"]


@pytest.mark.parametrize("operation", ["extract", "delete"])
def test_extract_and_delete_need_pages(tmp_path, operation):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    with pytest.raises(ConversionError, match="Type the pages"):
        run(src, PageSettings(operation), tmp_path)
    assert not list((tmp_path / "out").iterdir())


def test_delete_pages(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D"], form=True, outline=True)
    written, _ = run(src, PageSettings("delete"), tmp_path, "2,4")
    assert written[0].name == "a_trimmed.pdf" and texts(written[0]) == ["A", "C"]
    assert outline_titles(written[0]) == [("Mark A", 0), ("Mark C", 1)]
    assert sorted(str(f["/V"]) for f in PdfReader(written[0]).get_fields().values()) == ["value-A", "value-C"]


def test_delete_refuses_to_remove_every_page(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    with pytest.raises(ConversionError, match="Every page would be deleted"):
        run(src, PageSettings("delete"), tmp_path, "1-2")


def test_split_every_page_and_every_n(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [f"P{n}" for n in range(1, 6)], outline=True)
    written, note = run(src, PageSettings("split", "every"), tmp_path)
    assert [p.name for p in written] == [f"a_part0{n}.pdf" for n in range(1, 6)]
    assert [texts(p) for p in written] == [[f"P{n}"] for n in range(1, 6)]
    assert "5 file(s)" in note
    written, _ = run(src, PageSettings("split", "count", split_every=2), tmp_path, out="two")
    assert [texts(p) for p in written] == [["P1", "P2"], ["P3", "P4"], ["P5"]]
    assert outline_titles(written[1]) == [("Mark P3", 0), ("Mark P4", 1)]


def test_split_only_the_chosen_pages(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [f"P{n}" for n in range(1, 8)])
    written, _ = run(src, PageSettings("split", "count", split_every=2), tmp_path, "2-6")
    assert [texts(p) for p in written] == [["P2", "P3"], ["P4", "P5"], ["P6"]]


def test_split_at_typed_ranges(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [f"P{n}" for n in range(1, 10)])
    written, _ = run(src, PageSettings("split", "ranges", split_ranges="1-3, 4-9"), tmp_path)
    assert [texts(p) for p in written] == [["P1", "P2", "P3"], [f"P{n}" for n in range(4, 10)]]
    with pytest.raises(ConversionError, match="replace the Pages column"):
        run(src, PageSettings("split", "ranges", split_ranges="1-3"), tmp_path, "2")
    with pytest.raises(ValueError, match="outside"):
        run(src, PageSettings("split", "ranges", split_ranges="1-30"), tmp_path)
    with pytest.raises(ConversionError, match="Type the ranges"):
        run(src, PageSettings("split", "ranges", split_ranges=" , "), tmp_path)


def test_split_names_keep_their_width_for_many_parts(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [str(n) for n in range(120)])
    written, _ = run(src, PageSettings("split", "every"), tmp_path)
    assert written[0].name == "a_part001.pdf" and written[-1].name == "a_part120.pdf"


@pytest.mark.parametrize("angle, expected", [(90, 90), (180, 180), (-90, 270)])
def test_rotate_chosen_pages(tmp_path, angle, expected):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"], rotations={2: 90})
    written, _ = run(src, PageSettings("rotate", angle=angle), tmp_path, "2-3")
    assert written[0].name == "a_rotated.pdf"
    rotations = [page.rotation for page in PdfReader(written[0]).pages]
    assert rotations == [0, expected, (expected + 90) % 360]
    written, _ = run(src, PageSettings("rotate", angle=angle), tmp_path, out="all")
    assert [page.rotation for page in PdfReader(written[0]).pages] == [expected, expected, (expected + 90) % 360]


def test_reorder_puts_the_rest_after(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D", "E"], outline=True)
    written, _ = run(src, PageSettings("reorder"), tmp_path, "3,1")
    assert texts(written[0]) == ["C", "A", "B", "D", "E"] and written[0].name == "a_reordered.pdf"
    assert outline_titles(written[0]) == [("Mark A", 1), ("Mark B", 2), ("Mark C", 0), ("Mark D", 3), ("Mark E", 4)]
    written, _ = run(src, PageSettings("reorder"), tmp_path, "4-5,1", out="range")
    assert texts(written[0]) == ["D", "E", "A", "B", "C"]


def test_reorder_refuses_a_repeated_page_and_an_empty_order(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"])
    with pytest.raises(ConversionError, match="Page 2 is listed twice"):
        run(src, PageSettings("reorder"), tmp_path, "2,1,2")
    with pytest.raises(ConversionError, match="Type the new page order"):
        run(src, PageSettings("reorder"), tmp_path)
    with pytest.raises(ConversionError, match="outside 1-3"):
        run(src, PageSettings("reorder"), tmp_path, "9")


def test_reverse_all_or_some_pages(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D", "E"])
    written, _ = run(src, PageSettings("reverse"), tmp_path)
    assert texts(written[0]) == ["E", "D", "C", "B", "A"] and written[0].name == "a_reversed.pdf"
    written, _ = run(src, PageSettings("reverse"), tmp_path, "2-4", out="some")
    assert texts(written[0]) == ["A", "D", "C", "B", "E"]
    written, _ = run(src, PageSettings("reverse"), tmp_path, "1,5", out="two")
    assert texts(written[0]) == ["E", "B", "C", "D", "A"]


def test_insert_blank_pages_after_pages_and_at_the_end(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"], sizes={1: (200, 500)}, rotations={1: 90},
                     form=True, outline=True, page_labels=True)
    written, note = run(src, PageSettings("insert", blanks=2), tmp_path, "2,end")
    out = written[0]
    assert out.name == "a_with-blanks.pdf" and "4 blank" in note
    assert texts(out) == ["A", "B", "", "", "C", "", ""]
    reader = PdfReader(out)
    sizes = [(round(float(p.mediabox.width)), round(float(p.mediabox.height)), p.rotation) for p in reader.pages]
    assert sizes[2] == sizes[3] == (500, 200, 0) and sizes[5] == sizes[6] == (300, 400, 0)
    assert outline_titles(out) == [("Mark A", 0), ("Mark B", 1), ("Mark C", 4)]
    assert reader.page_labels == ["P-1", "P-2", "", "", "P-3", "", ""]
    assert sorted(str(f["/V"]) for f in reader.get_fields().values()) == ["value-A", "value-B", "value-C"]


def test_insert_needs_somewhere_to_insert(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    with pytest.raises(ConversionError, match="insert after"):
        run(src, PageSettings("insert"), tmp_path)
    assert parse_insert("1, end", 3) == [0, 2]


def test_resize_fits_pages_without_stretching_and_keeps_notes(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"], sizes={0: (300, 400), 1: (400, 300), 2: (200, 500)},
                     form=True, outline=True, link=True)
    before = sha(src)
    written, _ = run(src, PageSettings("resize", paper="Letter"), tmp_path, "1-2")
    out = written[0]
    assert out.name == "a_letter.pdf"
    reader = PdfReader(out)
    sizes = [(round(float(p.mediabox.width)), round(float(p.mediabox.height))) for p in reader.pages]
    assert sizes == [(612, 792), (792, 612), (200, 500)]
    with pdfplumber.open(out) as pdf:
        first = pdf.pages[0].extract_words()[0]
    scale = min(612 / 300, 792 / 400)
    assert first["x0"] == pytest.approx(20 * scale + (612 - 300 * scale) / 2, abs=1.5)
    assert first["x1"] - first["x0"] == pytest.approx(30 * 0.667 * scale, rel=0.05)
    widget = reader.pages[0]["/Annots"][0].get_object()
    rect = [float(v) for v in widget["/Rect"]]
    assert rect[0] == pytest.approx(20 * scale + (612 - 300 * scale) / 2, abs=0.01)
    assert rect[2] - rect[0] == pytest.approx(100 * scale, abs=0.01)
    assert sorted(str(f["/V"]) for f in reader.get_fields().values()) == ["value-A", "value-B", "value-C"]
    assert outline_titles(out) == [("Mark A", 0), ("Mark B", 1), ("Mark C", 2)]
    assert sha(src) == before


def test_resize_handles_a_box_that_does_not_start_at_zero_and_a_crop(tmp_path):
    writer = PdfWriter()
    page = writer.add_blank_page(300, 400)
    page.mediabox.lower_left = (100, 50)
    page.mediabox.upper_right = (400, 450)
    page.cropbox.lower_left = (150, 100)
    page.cropbox.upper_right = (350, 300)
    writer.write(tmp_path / "a.pdf")
    written, _ = run(tmp_path / "a.pdf", PageSettings("resize"), tmp_path)
    out = PdfReader(written[0]).pages[0]
    assert (round(float(out.mediabox.left)), round(float(out.mediabox.bottom))) == (0, 0)
    assert (round(float(out.mediabox.width)), round(float(out.mediabox.height))) == (595, 842)
    assert "/CropBox" not in out or out.cropbox == out.mediabox


def test_resize_turned_pages_stay_turned(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A"], sizes={0: (400, 300)}, rotations={0: 90})
    written, _ = run(src, PageSettings("resize"), tmp_path)
    page = PdfReader(written[0]).pages[0]
    assert page.rotation == 90 and (round(float(page.mediabox.width)), round(float(page.mediabox.height))) == (842, 595)


def test_two_pages_per_sheet(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D", "E"], sizes={2: (400, 300)}, outline=True, link=True)
    written, note = run(src, PageSettings("twoup"), tmp_path)
    out = written[0]
    assert out.name == "a_2up.pdf" and "Bookmarks, links, and notes are not kept" in note
    reader = PdfReader(out)
    assert len(reader.pages) == 3 and not reader.outline
    assert all((round(float(p.mediabox.width)), round(float(p.mediabox.height))) == (842, 595) for p in reader.pages)
    with pdfplumber.open(out) as pdf:
        words = [sorted((w["x0"], w["text"]) for w in page.extract_words()) for page in pdf.pages]
    assert [[text for _, text in page] for page in words] == [["A", "B"], ["C", "D"], ["E"]]
    assert words[0][0][0] < 842 / 2 < words[0][1][0]
    assert not any("/Annots" in page for page in reader.pages)


def test_two_pages_per_sheet_keeps_form_values_visible(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"], form=True)
    written, note = run(src, PageSettings("twoup", paper="Letter"), tmp_path)
    assert "form fields became fixed text" in note
    reader = PdfReader(written[0])
    assert (round(float(reader.pages[0].mediabox.width)), round(float(reader.pages[0].mediabox.height))) == (792, 612)


def test_two_pages_per_sheet_for_chosen_pages_only(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C", "D"])
    written, _ = run(src, PageSettings("twoup"), tmp_path, "4,2")
    with pdfplumber.open(written[0]) as pdf:
        assert [w["text"] for w in sorted(pdf.pages[0].extract_words(), key=lambda w: w["x0"])] == ["D", "B"]


def render_dark_share(path, number):
    document = __import__("pypdfium2").PdfDocument(str(path))
    picture = document[number].render(scale=1, grayscale=True).to_pil()
    histogram = picture.histogram()
    return sum(histogram[:128]) / (picture.width * picture.height)


def test_blank_pages_are_found_and_removed(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "", "B", "", ""], outline=True)
    written, note = run(src, PageSettings("blanks"), tmp_path)
    assert written[0].name == "a_no-blanks.pdf" and texts(written[0]) == ["A", "B"]
    assert note == "Removed page(s) 2, 4-5"
    assert [title for title, _ in outline_titles(written[0]) if title in ("Mark A", "Mark B")] == ["Mark A", "Mark B"]


def test_no_file_is_written_when_nothing_is_blank(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    written, note = run(src, PageSettings("blanks"), tmp_path)
    assert written == [] and note == "No blank pages found" and not list((tmp_path / "out").iterdir())


def test_every_page_blank_is_refused(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["", ""])
    with pytest.raises(ConversionError, match="Every page looks blank"):
        run(src, PageSettings("blanks"), tmp_path)


def test_blank_check_only_looks_at_the_chosen_pages(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "", "", "B"])
    written, note = run(src, PageSettings("blanks"), tmp_path, "1-2")
    assert texts(written[0]) == ["A", "", "B"] and note == "Removed page(s) 2"


def test_output_is_protected_when_a_password_is_given(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"])
    written, _ = run(src, PageSettings("split", "every"), tmp_path, output_password="new")
    for path in written:
        reader = PdfReader(path)
        assert reader.is_encrypted and reader.decrypt("new") and not PdfReader(path).decrypt("wrong")


def test_protected_and_restricted_sources(tmp_path):
    plain = marked_pdf(tmp_path / "plain.pdf", ["A", "B", "C"])
    locked = tmp_path / "locked.pdf"
    writer = PdfWriter(clone_from=plain)
    writer.encrypt("secret", algorithm="AES-256")
    writer.write(locked)
    with pytest.raises(engine.PasswordError):
        run(locked, PageSettings("extract"), tmp_path, "1")
    with pytest.raises(engine.PasswordError):
        run(locked, PageSettings("extract"), tmp_path, "1", password="bad")
    written, _ = run(locked, PageSettings("extract"), tmp_path, "2", password="secret")
    reader = PdfReader(written[0])
    assert not reader.is_encrypted and texts(written[0]) == ["B"]
    restricted = tmp_path / "restricted.pdf"
    writer = PdfWriter(clone_from=plain)
    writer.encrypt("", owner_password="owner", permissions_flag=0, algorithm="AES-128")
    writer.write(restricted)
    written, _ = run(restricted, PageSettings("delete"), tmp_path, "1", out="restricted")
    assert texts(written[0]) == ["B", "C"]


def test_existing_files_are_not_overwritten(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    first, _ = run(src, PageSettings("extract"), tmp_path, "1")
    second, _ = run(src, PageSettings("extract"), tmp_path, "2")
    assert second[0].name == "a_extracted (2).pdf" and texts(first[0]) == ["A"] and texts(second[0]) == ["B"]


def test_working_files_are_removed_after_success_failure_and_cancel(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["A", "B", "C"])
    run(src, PageSettings("split", "every"), tmp_path)
    with pytest.raises(ConversionError):
        run(src, PageSettings("extract"), tmp_path, "9")
    with pytest.raises(Cancelled):
        run(src, PageSettings("split", "every"), tmp_path, cancelled=lambda: True)
    assert list((tmp_path / "work").iterdir()) == []
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["a_part01.pdf", "a_part02.pdf", "a_part03.pdf"]


def test_progress_is_reported(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", [str(n) for n in range(6)])
    seen = []
    run(src, PageSettings("extract"), tmp_path, "1-6", on_page=seen.append)
    assert seen and seen[-1] == 6


def test_a_file_without_pages_is_refused(tmp_path):
    writer = PdfWriter()
    writer.write(tmp_path / "empty.pdf")
    with pytest.raises(ConversionError, match="no pages"):
        run(tmp_path / "empty.pdf", PageSettings("extract"), tmp_path, "1")


def test_a_damaged_file_is_refused_with_a_reason(tmp_path):
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf")
    with pytest.raises(Exception):
        run(tmp_path / "bad.pdf", PageSettings("extract"), tmp_path, "1")


def test_spec_problems_are_the_same_the_app_and_the_engine_report():
    total = 5
    assert spec_problem(PageSettings("extract"), "", total) == "Type the pages to keep"
    assert spec_problem(PageSettings("delete"), " ", total) == "Type the pages to remove"
    assert spec_problem(PageSettings("extract"), "2-4", total) == ""
    assert spec_problem(PageSettings("rotate"), "", total) == ""
    assert "outside 1-5" in spec_problem(PageSettings("rotate"), "7", total)
    assert spec_problem(PageSettings("insert"), "", total) != ""
    assert spec_problem(PageSettings("insert"), "2,end", total) == ""
    assert spec_problem(PageSettings("reorder"), "2,2", total) == "Page 2 is listed twice"
    assert spec_problem(PageSettings("reorder"), "", total) == "Type the new page order"
    assert spec_problem(PageSettings("split", "ranges"), "2", total) != ""
    assert spec_problem(PageSettings("split", "ranges"), "", total) == ""
    assert new_order("5", 5) == [4, 0, 1, 2, 3]


def speckled_scan(path, shade=0, dots=300, edge=False):
    """Write a one-page scan of blank paper with random dark dots, and optionally a dark band along the left edge."""
    import io
    import random

    from PIL import Image, ImageDraw

    picture = Image.new("L", (1240, 1754), 240 - shade)
    draw = ImageDraw.Draw(picture)
    rng = random.Random(7)
    for _ in range(dots):
        x, y = rng.randrange(1240), rng.randrange(1754)
        draw.rectangle((x, y, x + 1, y + 1), fill=40)
    if edge:
        draw.rectangle((0, 0, 40, 1754), fill=150)
    picture.save(path, "PDF", resolution=150)
    return path


@pytest.mark.parametrize("sensitivity", ["Normal", "Loose"])
def test_scanner_speckle_and_edge_shading_are_not_content(tmp_path, sensitivity):
    path = speckled_scan(tmp_path / "s.pdf", dots=400, edge=True)
    assert blank_pages(path, "", [0], sensitivity) == [0]


@pytest.mark.parametrize("sensitivity, expected", [("Strict", False), ("Normal", False), ("Loose", True)])
def test_a_page_with_only_a_page_number_is_removed_only_when_loose(tmp_path, sensitivity, expected):
    src = marked_pdf(tmp_path / "n.pdf", ["12"], sizes={0: (595, 842)})
    assert (blank_pages(src, "", [0], sensitivity) == [0]) is expected


def test_a_page_with_a_form_field_or_a_note_is_never_blank(tmp_path):
    form = marked_pdf(tmp_path / "f.pdf", [""], form=True)
    assert blank_pages(form, "", [0], "Loose") == []
    note = marked_pdf(tmp_path / "n.pdf", ["", "", "", ""], link=True)
    assert blank_pages(note, "", [0, 1, 2, 3], "Loose") == [0, 1, 2, 3]


def test_blank_pages_of_a_protected_file(tmp_path):
    plain = marked_pdf(tmp_path / "p.pdf", ["A", ""])
    locked = tmp_path / "l.pdf"
    writer = PdfWriter(clone_from=plain)
    writer.encrypt("pw", algorithm="AES-256")
    writer.write(locked)
    assert blank_pages(locked, "pw", [0, 1], "Normal") == [1]


def render_gray(path, number, scale):
    import pypdfium2

    document = pypdfium2.PdfDocument(str(path))
    try:
        return document[number].render(scale=scale, grayscale=True).to_pil().convert("L")
    finally:
        document.close()


def mean_difference(first, second):
    from PIL import ImageChops, ImageStat

    return ImageStat.Stat(ImageChops.difference(first, second)).mean[0]


def test_resized_and_two_up_pages_look_like_the_original(tmp_path):
    src = marked_pdf(tmp_path / "a.pdf", ["Alpha", "Beta"], sizes={0: (300, 400), 1: (300, 400)})
    resized, _ = run(src, PageSettings("resize", paper="Letter"), tmp_path)
    scale = min(612 / 300, 792 / 400)
    drawn = render_gray(resized[0], 0, 1 / scale)
    left, top = round((612 - 300 * scale) / 2 / scale), round((792 - 400 * scale) / 2 / scale)
    original = render_gray(src, 0, 1)
    assert mean_difference(drawn.crop((left, top, left + 300, top + 400)), original) < 4
    assert drawn.getbbox() is not None and mean_difference(drawn.crop((0, 0, 20, 20)), original.crop((0, 0, 20, 20))) < 4
    sheet, _ = run(src, PageSettings("twoup", paper="A4"), tmp_path, out="sheet")
    cell_scale = min(842 / 2 / 300, 595 / 400)
    drawn = render_gray(sheet[0], 0, 1 / cell_scale)
    left = round((842 / 2 - 300 * cell_scale) / 2 / cell_scale)
    top = round((595 - 400 * cell_scale) / 2 / cell_scale)
    assert mean_difference(drawn.crop((left, top, left + 300, top + 400)), original) < 4
    right = left + round(842 / 2 / cell_scale)
    assert mean_difference(drawn.crop((right, top, right + 300, top + 400)), render_gray(src, 1, 1)) < 4


@pytest.mark.parametrize("algorithm", ["RC4-128", "AES-128", "AES-256"])
def test_every_kind_of_password_protection_is_read(tmp_path, algorithm):
    plain = marked_pdf(tmp_path / "p.pdf", ["A", "B", "C"], form=True, outline=True)
    locked = tmp_path / "l.pdf"
    writer = PdfWriter(clone_from=plain)
    writer.encrypt("pw", algorithm=algorithm)
    writer.write(locked)
    written, _ = run(locked, PageSettings("extract"), tmp_path, "2-3", password="pw")
    assert texts(written[0]) == ["B", "C"] and not PdfReader(written[0]).is_encrypted
    assert outline_titles(written[0]) == [("Mark B", 0), ("Mark C", 1)]


def test_a_signature_is_not_carried_into_the_result(tmp_path):
    from test_engine import form_pdf

    src = form_pdf(tmp_path / "s.pdf", "", pages=2, signed=True)
    written, _ = run(src, PageSettings("extract"), tmp_path, "1")
    assert engine.pdf_features(written[0]) == set()


def test_fields_with_the_same_name_keep_their_values(tmp_path):
    src = marked_pdf(tmp_path / "d.pdf", ["A", "B", "C"], form=True)
    writer = PdfWriter(clone_from=src)
    for page in writer.pages:
        for note in page["/Annots"]:
            note.get_object()[NameObject("/T")] = TextStringObject("same")
    writer.write(tmp_path / "same.pdf")
    written, _ = run(tmp_path / "same.pdf", PageSettings("extract"), tmp_path, "3,1")
    reader = PdfReader(written[0])
    values = sorted(str(note.get_object()["/V"]) for page in reader.pages for note in page["/Annots"])
    assert values == ["value-A", "value-C"]


def test_one_page_files_work_with_every_operation(tmp_path):
    src = marked_pdf(tmp_path / "one.pdf", ["Only"])
    results = {
        "extract": "1", "delete": None, "reorder": "1", "reverse": "", "rotate": "", "resize": "", "twoup": "",
        "insert": "end", "split": "",
    }
    for operation, spec in results.items():
        if spec is None:
            with pytest.raises(ConversionError):
                run(src, PageSettings(operation), tmp_path, "1", out=operation)
            continue
        written, _ = run(src, PageSettings(operation), tmp_path, spec, out=operation)
        assert written and PdfReader(written[0]).pages


def test_a_missing_or_read_only_output_folder_is_reported_by_the_job(tmp_path):
    from doculoom.ui.workers import PagesWorker

    src = marked_pdf(tmp_path / "a.pdf", ["A", "B"])
    worker = PagesWorker([(0, Source(src, "1"))], tmp_path / "nowhere", PageSettings("extract"))
    outcome = worker.work()
    assert outcome.items[0][4] == f"Output folder not found: {tmp_path / 'nowhere'}"
    assert not (tmp_path / "nowhere").exists()
