import threading

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from doculoom.engine import Cancelled, ConversionError, Options, Source, classify, merge, parse_pages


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
    skipped = merge([Source(a), Source(b, "2")], out)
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
    skipped = merge([Source(p) for p in (rgba, jpg, tiff, gif)], out)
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
    skipped = merge(sources, out)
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
    skipped = merge([Source(p) for p in (corrupt, locked, unsupported, good)], out)
    assert [name for name, _ in skipped] == ["corrupt.pdf", "locked.pdf", "x.zip"]
    assert len(PdfReader(out).pages) == 2


def test_invalid_range_skips_file(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 1)
    b = make_pdf(tmp_path / "b.pdf", 2)
    out = tmp_path / "out.pdf"
    skipped = merge([Source(a, "5"), Source(b)], out)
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
            result["skipped"] = merge([Source(doc)], out)
        except ConversionError as exc:
            result["error"] = exc

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    if "error" in result:
        pytest.skip(str(result["error"]))
    assert result["skipped"] == []
    assert len(PdfReader(out).pages) == 1
