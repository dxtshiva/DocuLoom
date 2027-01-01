import types
import threading

import pytest
from test_gui import make_docx
import win32com.client
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

from doculoom.engine import office
from doculoom.engine.kinds import MAX_TIFF_PAGES
from doculoom.engine import Cancelled, ConversionError, Options, PasswordError, Source, classify, inspect, merge, parse_pages, pdf_features


def merge_skipped(*args, **kwargs):
    return merge(*args, **kwargs).skipped


def make_pdf(path, pages, password=None):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(100, 100)
    if password:
        writer.encrypt(password)
    writer.write(path)
    return path


def titles(reader):
    return [item.title for item in reader.outline]


def test_parse_pages():
    assert parse_pages("", 3) == [0, 1, 2]
    assert parse_pages("1-2,4", 5) == [0, 1, 3]
    assert parse_pages("3-", 5) == [2, 3, 4]
    assert parse_pages("-2", 5) == [0, 1]
    for bad in ("0", "6", "3-1", "a", "1,,2"):
        with pytest.raises(ValueError):
            parse_pages(bad, 5)


def test_classify():
    assert classify("a.PDF") == "pdf"
    assert classify("a.jpeg") == "image"
    assert classify("a.docx") == "office"
    assert classify("a.md") == "text"
    assert classify("a.zip") is None


def test_merge_pdfs_with_ranges_and_bookmarks(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3)
    b = make_pdf(tmp_path / "b.pdf", 2)
    out = tmp_path / "out.pdf"
    skipped = merge_skipped([Source(a), Source(b, "2")], out)
    reader = PdfReader(out)
    assert skipped == []
    assert len(reader.pages) == 4
    assert titles(reader) == ["a", "b"]


def test_bookmarks_can_be_disabled(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 1)
    out = tmp_path / "out.pdf"
    merge([Source(a)], out, Options(bookmarks=False))
    assert titles(PdfReader(out)) == []


def test_images(tmp_path):
    rgba = tmp_path / "a.png"
    Image.new("RGBA", (400, 200), (255, 0, 0, 128)).save(rgba)
    jpg = tmp_path / "b.jpg"
    Image.new("RGB", (200, 400), "blue").save(jpg)
    tiff = tmp_path / "c.tif"
    frames = [Image.new("RGB", (50, 50), c) for c in ("red", "green")]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])
    gif = tmp_path / "d.gif"
    frames = [Image.new("P", (20, 20), i) for i in range(3)]
    frames[0].save(gif, save_all=True, append_images=frames[1:])

    out = tmp_path / "out.pdf"
    skipped = merge_skipped([Source(p) for p in (rgba, jpg, tiff, gif)], out)
    reader = PdfReader(out)
    assert skipped == []
    assert len(reader.pages) == 1 + 1 + 2 + 1
    landscape, portrait = reader.pages[0].mediabox, reader.pages[1].mediabox
    assert round(landscape.width) == 842 and round(landscape.height) == 595
    assert round(portrait.width) == 595 and round(portrait.height) == 842


def test_original_image_size(tmp_path):
    img = tmp_path / "a.png"
    Image.new("RGB", (300, 150), "white").save(img)
    out = tmp_path / "out.pdf"
    merge([Source(img)], out, Options(image_size="original"))
    box = PdfReader(out).pages[0].mediabox
    assert round(box.width) == 144 and round(box.height) == 72


def test_text_formats(tmp_path):
    files = {
        "a.txt": "plain text\nline two",
        "b.md": "# Title\n\n* one\n* two",
        "c.html": "<h1>Hi</h1><p>body</p>",
        "d.csv": "x,y\n1,2\n3,<b>",
    }
    sources = []
    for name, body in files.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        sources.append(Source(path))
    out = tmp_path / "out.pdf"
    skipped = merge_skipped(sources, out)
    assert skipped == []
    assert len(PdfReader(out).pages) == 4


def test_bad_files_are_skipped(tmp_path):
    good = make_pdf(tmp_path / "good.pdf", 2)
    locked = make_pdf(tmp_path / "locked.pdf", 1, password="secret")
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"not a pdf")
    unsupported = tmp_path / "x.zip"
    unsupported.write_bytes(b"zip")
    out = tmp_path / "out.pdf"
    skipped = merge_skipped([Source(p) for p in (corrupt, locked, unsupported, good)], out)
    assert [name for name, _ in skipped] == ["corrupt.pdf", "locked.pdf", "x.zip"]
    assert len(PdfReader(out).pages) == 2


def test_invalid_range_skips_file(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 1)
    b = make_pdf(tmp_path / "b.pdf", 2)
    out = tmp_path / "out.pdf"
    skipped = merge_skipped([Source(a, "5"), Source(b)], out)
    assert [name for name, _ in skipped] == ["a.pdf"]
    assert len(PdfReader(out).pages) == 2


def test_nothing_to_merge(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"nope")
    with pytest.raises(ConversionError):
        merge([Source(bad)], tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


def test_cancel(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 1)
    with pytest.raises(Cancelled):
        merge([Source(a)], tmp_path / "out.pdf", cancelled=lambda: True)


def test_office_document(tmp_path):
    doc = tmp_path / "a.rtf"
    doc.write_text(r"{\rtf1\ansi Hello from RTF\par}")
    out = tmp_path / "out.pdf"
    result = {}

    def run():
        try:
            result["skipped"] = merge_skipped([Source(doc)], out)
        except ConversionError as exc:
            result["error"] = exc

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    if "error" in result:
        pytest.skip(str(result["error"]))
    assert result["skipped"] == []
    assert len(PdfReader(out).pages) == 1


def test_result_counts_pages_and_reports_progress(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3)
    img = tmp_path / "b.png"
    Image.new("RGB", (40, 40), "red").save(img)
    events = []
    result = merge([Source(a, "1-2"), Source(img)], tmp_path / "out.pdf", progress=lambda *args: events.append(args))
    assert result.pages == 3
    assert result.skipped == []
    stages = [event[0] for event in events]
    assert stages[:2] == ["read", "convert"] and stages[-1] == "write"
    copies = [event for event in events if event[0] == "copy"]
    assert [event[1] for event in copies] == [1, 2, 3]
    assert all(event[2] == 3 for event in copies)


def test_inspect(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", 4)
    png = tmp_path / "b.png"
    Image.new("RGB", (10, 10)).save(png)
    tiff = tmp_path / "c.tif"
    frames = [Image.new("RGB", (10, 10), c) for c in ("red", "green", "blue")]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])
    doc = make_docx(tmp_path / "d.docx")
    assert inspect(pdf) == 4
    assert inspect(png) == 1
    assert inspect(tiff) == 3
    assert inspect(doc) is None
    with pytest.raises(ConversionError):
        inspect(tmp_path / "e.zip")
    locked = make_pdf(tmp_path / "locked.pdf", 1, password="secret")
    with pytest.raises(PasswordError):
        inspect(locked)


def test_tiff_over_the_page_cap_is_rejected(tmp_path):
    tiff = tmp_path / "big.tif"
    frames = [Image.new("1", (1, 1)) for _ in range(MAX_TIFF_PAGES + 1)]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])
    with pytest.raises(ConversionError, match="more than"):
        inspect(tiff)
    ok = make_pdf(tmp_path / "ok.pdf", 1)
    skipped = merge_skipped([Source(tiff), Source(ok)], tmp_path / "out.pdf")
    assert [name for name, _ in skipped] == ["big.tif"]


def test_stuck_office_conversion_times_out(monkeypatch, tmp_path):
    release = threading.Event()

    class Docs:
        def Open(self, *args, **kwargs):
            release.wait(10)
            raise RuntimeError("Office was stopped")

    class App:
        Documents = Docs()
        Options = types.SimpleNamespace()

        def Quit(self):
            pass

    pids = iter([set(), {4242}])
    killed = []
    monkeypatch.setattr(office, "OFFICE_TIMEOUT", 0.2)
    monkeypatch.setattr(office, "_pids", lambda image: next(pids))
    monkeypatch.setattr(office.os, "kill", lambda pid, sig: (killed.append(pid), release.set()))
    monkeypatch.setattr(win32com.client, "DispatchEx", lambda name: App())

    doc = make_docx(tmp_path / "a.docx")
    result = {}

    def run():
        try:
            office.office_to_pdf(doc, tmp_path)
        except ConversionError as exc:
            result["error"] = str(exc)

    worker = threading.Thread(target=run)
    worker.start()
    worker.join(20)
    assert "Timed out" in result["error"]
    assert killed == [4242]


def form_pdf(path, value, pages=1, signed=False):
    writer = PdfWriter()
    fields = ArrayObject()
    for number in range(pages):
        page = writer.add_blank_page(200, 200)
        widget = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/FT"): NameObject("/Sig" if signed else "/Tx"),
            NameObject("/T"): TextStringObject(f"field{number}"),
            NameObject("/V"): DictionaryObject() if signed else TextStringObject(f"{value}{number}"),
            NameObject("/Rect"): ArrayObject([FloatObject(x) for x in (10, 10, 190, 40)]),
        })
        reference = writer._add_object(widget)
        page[NameObject("/Annots")] = ArrayObject([reference])
        fields.append(reference)
    acro = DictionaryObject({NameObject("/Fields"): fields})
    if signed:
        acro[NameObject("/SigFlags")] = NumberObject(3)
    writer.root_object[NameObject("/AcroForm")] = acro
    writer.write(path)
    return path


def filled(path):
    reader = PdfReader(path)
    values = [str(field["/V"]) for field in (reader.get_fields() or {}).values() if "/V" in field]
    return sorted(values), sum(len(page.get("/Annots", [])) for page in reader.pages)


def test_merge_keeps_filled_values_of_copies_of_one_form(tmp_path):
    a = form_pdf(tmp_path / "a.pdf", "first", pages=2)
    b = form_pdf(tmp_path / "b.pdf", "second", pages=2)
    out = tmp_path / "out.pdf"
    merge([Source(a), Source(b, "2")], out)
    assert filled(out) == (["first0", "first1", "second1"], 3)
    assert titles(PdfReader(out)) == ["a", "b"]


def test_merge_keeps_values_on_repeated_pages(tmp_path):
    a = form_pdf(tmp_path / "a.pdf", "kept")
    out = tmp_path / "out.pdf"
    merge([Source(a, "1,1")], out)
    assert filled(out) == (["kept0", "kept0"], 2)


def test_merge_does_not_carry_signatures_over(tmp_path):
    a = form_pdf(tmp_path / "a.pdf", "", signed=True)
    out = tmp_path / "out.pdf"
    merge([Source(a)], out)
    assert pdf_features(out) == set()
    assert len(PdfReader(out).pages[0]["/Annots"]) == 1
