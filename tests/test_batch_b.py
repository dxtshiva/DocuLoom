"""Regression tests for the compression findings of the break-it pass."""
import io
import subprocess
import sys
import time
import zipfile
import zlib
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject, TextStringObject,
)

from doculoom import engine
from doculoom.engine import compress, ghostscript, ooxml, pdfimages
from doculoom.engine.kinds import CompressResult
from test_compress import photo
from test_pdfimages import first_image, jpeg, picture, shrink

LEVELS = (300, 150, 120)
NUMBERS = lambda *values: ArrayObject([FloatObject(value) for value in values])


def stream(data, **entries):
    item = StreamObject()
    item._data = data
    item.update({NameObject(key): value for key, value in entries.items()})
    return item


def resources(**xobjects):
    return DictionaryObject({NameObject("/XObject"): DictionaryObject(
        {NameObject("/" + name): value for name, value in xobjects.items()})})


def form(writer, content, inner=None, name="/F1"):
    """A form XObject that runs content and holds an XObject resource named name when inner is given."""
    entries = {"/Type": NameObject("/XObject"), "/Subtype": NameObject("/Form"), "/BBox": NUMBERS(0, 0, 600, 800)}
    if inner is not None:
        entries["/Resources"] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject(name): inner})})
    return writer._add_object(stream(content, **entries))


def page_with(writer, content, xobjects, **extra):
    page = writer.add_blank_page(612, 792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(
        {NameObject(name): ref for name, ref in xobjects.items()})})
    page[NameObject("/Contents")] = writer._add_object(stream(content))
    for key, value in extra.items():
        page[NameObject(key)] = value
    return page


def written(writer, tmp_path, name="a.pdf"):
    writer.write(tmp_path / name)
    return tmp_path / name


def drawn_size(path):
    item = first_image(path)
    return int(item["/Width"]), int(item["/Height"])


def picture_sizes(path):
    """Return the (width, height) of every picture in the file."""
    reader = PdfReader(path)
    sizes = []
    for number in range(1, len(reader.xref_objStm) + 5000):
        try:
            item = reader.get_object(number)
        except Exception:
            break
        if isinstance(item, DictionaryObject) and item.get("/Subtype") == "/Image":
            sizes.append((int(item["/Width"]), int(item["/Height"])))
    return sizes


# 5: the font pass


ARIAL = Path(r"C:\Windows\Fonts\arial.ttf")


def text_page_pdf(path, rotate=0, extra_root=None):
    """A page of text set in an embedded TrueType font, drawn upright in the unrotated page."""
    if not ARIAL.exists():
        pytest.skip("Arial is not installed")
    data = ARIAL.read_bytes()
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    file = StreamObject()
    file._data = data
    file[NameObject("/Length1")] = NumberObject(len(data))
    descriptor = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/FontDescriptor"), NameObject("/FontName"): NameObject("/ABCDEF+Arial"),
        NameObject("/Flags"): NumberObject(32), NameObject("/FontBBox"): NUMBERS(-665, -325, 2000, 1006),
        NameObject("/ItalicAngle"): NumberObject(0), NameObject("/Ascent"): NumberObject(905),
        NameObject("/Descent"): NumberObject(-212), NameObject("/CapHeight"): NumberObject(716),
        NameObject("/StemV"): NumberObject(80), NameObject("/FontFile2"): writer._add_object(file)}))
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/TrueType"),
        NameObject("/BaseFont"): NameObject("/ABCDEF+Arial"), NameObject("/FirstChar"): NumberObject(32),
        NameObject("/LastChar"): NumberObject(126), NameObject("/Widths"): NUMBERS(*[556] * 95),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"), NameObject("/FontDescriptor"): descriptor}))
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    lines = b" ".join(b"(Line %d of upright text in the unrotated page space) Tj T*" % number for number in range(30))
    page[NameObject("/Contents")] = writer._add_object(stream(b"BT /F1 18 Tf 50 740 Td 20 TL " + lines + b" ET"))
    if rotate:
        page[NameObject("/Rotate")] = NumberObject(rotate)
    for key, value in (extra_root or {}).items():
        writer.root_object[NameObject(key)] = value
    writer.write(path)
    return path


def render(path, tmp_path, name):
    out = tmp_path / f"{name}.png"
    ghostscript.run(["-sDEVICE=png16m", "-r40", f"-sOutputFile={out}"], path)
    return Image.open(out).convert("L")


@pytest.mark.parametrize("rotate", [90, 270])
def test_font_pass_keeps_the_way_a_rotated_page_looks(tmp_path, monkeypatch, rotate):
    source = text_page_pdf(tmp_path / "a.pdf", rotate)
    before = render(source, tmp_path, "before")
    monkeypatch.setattr(pdfimages, "font_bytes", lambda path: 10**9)
    work = tmp_path / "work"
    work.mkdir()
    changed = tmp_path / "b.pdf"
    changed.write_bytes(source.read_bytes())
    compress._subset_fonts(changed, work, lambda: False)
    after = render(changed, tmp_path, "after")
    assert after.size == before.size
    assert sum(ImageChops.difference(before, after).histogram()[64:]) < 0.01 * before.width * before.height
    assert not list(work.iterdir())


@pytest.mark.parametrize("key, value", [
    ("/Lang", TextStringObject("en-US")),
    ("/MarkInfo", DictionaryObject({NameObject("/Marked"): NameObject("/true")})),
    ("/ViewerPreferences", DictionaryObject({NameObject("/DisplayDocTitle"): NameObject("/true")})),
])
def test_font_pass_leaves_tagged_and_viewer_setting_files_alone(tmp_path, monkeypatch, key, value):
    source = text_page_pdf(tmp_path / "a.pdf", extra_root={key: value})
    monkeypatch.setattr(pdfimages, "font_bytes", lambda path: 10**9)
    monkeypatch.setattr(ghostscript, "run", lambda *args, **kwargs: pytest.fail("Ghostscript ran"))
    before = source.read_bytes()
    compress._subset_fonts(source, tmp_path, lambda: False)
    assert source.read_bytes() == before


# 6: pictures that are long or wide


@pytest.mark.parametrize("dpi", LEVELS)
@pytest.mark.parametrize("size", [(1080, 9000), (12000, 1000)])
def test_long_and_wide_pictures_keep_their_short_side(tmp_path, dpi, size):
    source = tmp_path / "long.png"
    image = Image.new("RGB", size, "white")
    for y in range(0, size[1], 40):
        image.paste((20, 20, 20), (10, y, min(size[0], 400), y + 8))
    image.save(source)
    _, frames, _ = compress._load_frames(source, dpi)
    short = min(frames[0].size)
    assert short >= min(size) * 0.9 or short >= round(compress.A4_SHORT_INCHES * dpi) - 1
    assert short > 900


@pytest.mark.parametrize("dpi", LEVELS)
def test_long_picture_inside_an_office_file_keeps_its_short_side(dpi):
    out = io.BytesIO()
    Image.new("RGB", (1080, 9000), "white").save(out, "PNG")
    shrunk = ooxml._shrink(out.getvalue() + b"", dpi, 65)
    with Image.open(io.BytesIO(shrunk)) as image:
        assert min(image.size) > 900


def test_ordinary_photo_still_shrinks_to_a_page():
    assert compress.fit_scale((6000, 4000), 150) == pytest.approx(1754 / 6000, rel=1e-3)
    assert compress.fit_scale((800, 600), 150) == 1.0


# 7: pictures used where the scan cannot follow


def big_jpeg(writer):
    return picture(writer, jpeg(photo((1600, 1200))), (1600, 1200))


def test_picture_also_used_in_a_pattern_is_left_alone(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    pattern = writer._add_object(stream(
        b"q 400 0 0 300 0 0 cm /Im0 Do Q", **{
            "/PatternType": NumberObject(1), "/PaintType": NumberObject(1), "/TilingType": NumberObject(1),
            "/BBox": NUMBERS(0, 0, 400, 300), "/XStep": NumberObject(400), "/YStep": NumberObject(300),
            "/Resources": resources(Im0=image)}))
    page = page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q /Pattern cs /P0 scn 0 0 100 100 re f", {"/Im0": image})
    page["/Resources"][NameObject("/Pattern")] = DictionaryObject({NameObject("/P0"): pattern})
    assert drawn_size(shrink(written(writer, tmp_path), tmp_path)) == (1600, 1200)


def test_picture_also_used_in_a_type3_glyph_is_left_alone(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    glyph = writer._add_object(stream(b"1000 0 d0 q 400 0 0 300 0 0 cm /Im0 Do Q"))
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type3"),
        NameObject("/FontBBox"): NUMBERS(0, 0, 1000, 1000), NameObject("/FontMatrix"): NUMBERS(0.001, 0, 0, 0.001, 0, 0),
        NameObject("/CharProcs"): DictionaryObject({NameObject("/a"): glyph}),
        NameObject("/Encoding"): DictionaryObject({NameObject("/Type"): NameObject("/Encoding"),
                                                   NameObject("/Differences"): ArrayObject([NumberObject(97), NameObject("/a")])}),
        NameObject("/FirstChar"): NumberObject(97), NameObject("/LastChar"): NumberObject(97),
        NameObject("/Widths"): NUMBERS(1000), NameObject("/Resources"): resources(Im0=image)}))
    page = page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q BT /F1 1 Tf (a) Tj ET", {"/Im0": image})
    page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
    assert drawn_size(shrink(written(writer, tmp_path), tmp_path)) == (1600, 1200)


def test_picture_also_used_in_an_annotation_is_left_alone(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    appearance = writer._add_object(stream(
        b"q 400 0 0 300 0 0 cm /Im0 Do Q", **{
            "/Type": NameObject("/XObject"), "/Subtype": NameObject("/Form"), "/BBox": NUMBERS(0, 0, 400, 300),
            "/Resources": resources(Im0=image)}))
    stamp = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Stamp"),
        NameObject("/Rect"): NUMBERS(0, 0, 400, 300),
        NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance})}))
    page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q", {"/Im0": image}, **{"/Annots": ArrayObject([stamp])})
    assert drawn_size(shrink(written(writer, tmp_path), tmp_path)) == (1600, 1200)


def nested(writer, image, depth):
    """A chain of forms that ends in the one drawing the picture 400 points wide."""
    inner = form(writer, b"q 400 0 0 300 0 0 cm /Im0 Do Q", image, "/Im0")
    for _ in range(depth - 1):
        inner = form(writer, b"/F1 Do", inner)
    return inner


def test_picture_in_a_form_five_deep_is_sized_for_its_largest_drawing(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q /F1 Do", {"/Im0": image, "/F1": nested(writer, image, 5)})
    width, _ = drawn_size(shrink(written(writer, tmp_path), tmp_path, dpi=150, quality=60))
    assert 800 <= width <= 840


def test_picture_in_a_form_nested_past_the_limit_is_left_alone(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q /F1 Do",
              {"/Im0": image, "/F1": nested(writer, image, pdfimages.MAX_FORM_DEPTH + 3)})
    assert drawn_size(shrink(written(writer, tmp_path), tmp_path)) == (1600, 1200)


def test_picture_drawn_only_on_the_page_still_shrinks(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"q 144 0 0 108 0 0 cm /Im0 Do Q", {"/Im0": image})
    assert drawn_size(shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60))[0] < 300


# 8: forms that draw themselves


def test_form_that_draws_itself_many_times_finishes_at_once(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    loop = writer._add_object(stream(
        b"q 400 0 0 300 0 0 cm /Im0 Do Q " + b"/F1 Do " * 60, **{
            "/Type": NameObject("/XObject"), "/Subtype": NameObject("/Form"), "/BBox": NUMBERS(0, 0, 600, 800)}))
    loop.get_object()[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(
        {NameObject("/Im0"): image, NameObject("/F1"): loop})})
    page_with(writer, b"/F1 Do", {"/F1": loop})
    source = written(writer, tmp_path)
    started = time.monotonic()
    shrink(source, tmp_path)
    assert time.monotonic() - started < 5


def test_chain_of_forms_each_drawing_the_next_sixty_times_finishes_at_once(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    inner = form(writer, b"q 400 0 0 300 0 0 cm /Im0 Do Q", image, "/Im0")
    for _ in range(5):
        inner = form(writer, b"/F1 Do " * 60, inner)
    page_with(writer, b"/F1 Do", {"/F1": inner})
    started = time.monotonic()
    shrink(written(writer, tmp_path), tmp_path)
    assert time.monotonic() - started < 5


def varied_forms(writer, image, levels=6, calls=30):
    """Forms that each draw the next one many times with a different scale, so no drawing repeats."""
    inner = form(writer, b"q 400 0 0 300 0 0 cm /Im0 Do Q", image, "/Im0")
    for _ in range(levels):
        body = b"".join(b"q %.4f 0 0 1 0 0 cm /F1 Do Q " % (1 + 0.0137 * step) for step in range(calls))
        inner = form(writer, body, inner)
    return inner


def test_forms_with_changing_matrices_hit_the_work_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfimages, "SCAN_BUDGET", 20_000)
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"/F1 Do", {"/F1": varied_forms(writer, image)})
    source = written(writer, tmp_path)
    started = time.monotonic()
    out = shrink(source, tmp_path, dpi=100, quality=60)
    assert time.monotonic() - started < 10
    assert (1600, 1200) in picture_sizes(out)


def test_cancel_during_the_scan_reacts_within_a_second(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfimages, "SCAN_BUDGET", 10**9)
    monkeypatch.setattr(pdfimages, "CANCEL_CHECK", 16)
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"/F1 Do", {"/F1": varied_forms(writer, image)})
    source = written(writer, tmp_path)
    started = time.monotonic()
    with pytest.raises(engine.Cancelled):
        pdfimages.shrink_pictures(source, tmp_path / "o.pdf", 100, 60,
                                  cancelled=lambda: time.monotonic() - started > 0.5)
    assert time.monotonic() - started < 3


# 24: pictures whose dictionary is wrong


def broken_cases(writer):
    good = big_jpeg(writer)
    cases = {
        "no width": {"/Width": None},
        "name width": {"/Width": NameObject("/Foo")},
        "icc no stream": {"/ColorSpace": ArrayObject([NameObject("/ICCBased")])},
        "icc dangling": {"/ColorSpace": ArrayObject([NameObject("/ICCBased"), NumberObject(0)])},
        "name bits": {"/BitsPerComponent": NameObject("/Eight")},
        "no colour space": {"/ColorSpace": None},
        "name height": {"/Height": NameObject("/Tall")},
        "icc bad n": {"/ColorSpace": ArrayObject([NameObject("/ICCBased"),
                                                  writer._add_object(stream(b"", **{"/N": NameObject("/x")}))])},
        "string smask": {"/SMask": TextStringObject("none")},
    }
    return good, cases


@pytest.mark.parametrize("case", ["no width", "name width", "icc no stream", "icc dangling", "name bits",
                                  "no colour space", "name height", "icc bad n", "string smask"])
def test_one_malformed_picture_does_not_fail_the_file(tmp_path, case):
    writer = PdfWriter()
    good, cases = broken_cases(writer)
    bad = picture(writer, jpeg(photo((1600, 1200))), (1600, 1200))
    for key, value in cases[case].items():
        if value is None:
            bad.get_object().pop(key, None)
        else:
            bad.get_object()[NameObject(key)] = value
    page = writer.add_blank_page(612, 792)
    page[NameObject("/Resources")] = resources(Im0=good, Im1=bad)
    page[NameObject("/Contents")] = writer._add_object(stream(b"q 144 0 0 108 0 0 cm /Im0 Do Q q 144 0 0 108 200 0 cm /Im1 Do Q"))
    out = shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60)
    images = PdfReader(out).pages[0]["/Resources"]["/XObject"]
    assert int(images["/Im0"]["/Width"]) < 300


# 25: large streams


def test_a_file_with_an_80_mb_stream_is_still_compressed(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"q 144 0 0 108 0 0 cm /Im0 Do Q", {"/Im0": image})
    writer.root_object[NameObject("/Extra")] = writer._add_object(stream(b"\0" * 80_000_000))
    source = written(writer, tmp_path)
    out = shrink(source, tmp_path, dpi=100, quality=60)
    assert drawn_size(out)[0] < 300


def test_flate_picture_over_75_mb_is_shrunk(tmp_path):
    width, height = 4000, 6500
    raw = bytes((x * 7) % 256 for x in range(width * 3)) * height
    writer = PdfWriter()
    image = picture(writer, zlib.compress(raw, 1), (width, height), kind="/FlateDecode")
    page_with(writer, b"q 595 0 0 800 0 0 cm /Im0 Do Q", {"/Im0": image})
    out = shrink(written(writer, tmp_path), tmp_path, dpi=150, quality=65)
    assert drawn_size(out)[0] < 1400


def test_picture_beyond_the_decode_limit_is_left_alone_and_noted(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfimages, "MAX_PICTURE_BYTES", 1_000_000)
    width, height = 1000, 1000
    writer = PdfWriter()
    image = picture(writer, zlib.compress(b"\x10" * (width * height * 3)), (width, height), kind="/FlateDecode")
    page_with(writer, b"q 100 0 0 100 0 0 cm /Im0 Do Q", {"/Im0": image})
    notes = []
    out = tmp_path / "o.pdf"
    pdfimages.shrink_pictures(written(writer, tmp_path), out, 72, 60, notes=notes)
    assert drawn_size(out) == (1000, 1000)
    assert notes and "left as they are" in notes[0]


def test_compress_page_shows_the_notes(tmp_path, monkeypatch):
    from test_gui import add_and_wait, run_dialog
    from doculoom.ui.compress_page import CompressPage
    monkeypatch.setattr(pdfimages, "MAX_PICTURE_BYTES", 1_000_000)
    writer = PdfWriter()
    image = picture(writer, zlib.compress(b"\x10" * 3_000_000), (1000, 1000), kind="/FlateDecode")
    page_with(writer, b"q 100 0 0 100 0 0 cm /Im0 Do Q", {"/Im0": image})
    source = written(writer, tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    add_and_wait(page, [source])
    dialog = page.compress_dialog(out)
    run_dialog(dialog)
    assert "left as they are" in dialog.details.toPlainText()


# 26: JPEG with no colour transform


def test_jpeg_that_says_no_colour_transform_is_left_alone(tmp_path):
    data = jpeg(photo((1600, 1200)))
    writer = PdfWriter()
    image = picture(writer, data, (1600, 1200), extra={NameObject("/DecodeParms"): DictionaryObject(
        {NameObject("/ColorTransform"): NumberObject(0)})})
    page_with(writer, b"q 144 0 0 108 0 0 cm /Im0 Do Q", {"/Im0": image})
    out = shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60)
    assert first_image(out)._data == data


# 27: TIFF and PNG kinds


def test_mixed_colour_multi_page_tiff_is_compressed_frame_by_frame(tmp_path):
    first = photo((1800, 1200))
    second = Image.new("1", (1800, 1200), 1)
    for x in range(0, 1800, 30):
        second.paste(0, (x, 0, x + 6, 1200))
    source = tmp_path / "mixed.tif"
    first.save(source, save_all=True, append_images=[second], compression="tiff_lzw")
    result = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(150, 75), tmp_path)
    assert result.status == "saved"
    with Image.open(result.destination) as out:
        assert out.n_frames == 2
        out.seek(1)
        assert out.size[0] > 100


def test_animated_png_is_left_alone(tmp_path):
    frames = [photo((600, 400)).copy() for _ in range(3)]
    source = tmp_path / "anim.png"
    frames[0].save(source, save_all=True, append_images=frames[1:], duration=100, loop=0)
    result = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(72, 40), tmp_path)
    assert result.status == "unchanged"
    assert not list(tmp_path.glob("*_compressed*"))


# 28: images made into PDF


def one_bit_tiff(path):
    image = Image.new("1", (2000, 2800), 1)
    for y in range(0, 2800, 60):
        image.paste(0, (100, y, 1900, y + 6))
    image.save(path, compression="group4")


def test_image_to_pdf_result_is_never_larger_than_the_source(tmp_path):
    one_bit_tiff(tmp_path / "bits.tif")
    Image.new("1", (300, 200), 1).save(tmp_path / "bits.png")
    Image.new("I;16", (400, 300), 1000).save(tmp_path / "grey16.png")
    Image.new("RGB", (300, 200), "white").save(tmp_path / "small.png")
    Image.new("RGB", (1200, 1600), "white").save(tmp_path / "flat.png", optimize=True)
    for name in ("bits.tif", "bits.png", "grey16.png", "small.png", "flat.png"):
        result = engine.compress_file(
            engine.Source(tmp_path / name), tmp_path / "out", engine.Compression(150, 75, image_output="pdf"), tmp_path)
        if result.status == "saved":
            assert result.size <= (tmp_path / name).stat().st_size
        else:
            assert result.status in ("unchanged", "missed")


def test_one_bit_page_stays_one_bit_in_the_pdf(tmp_path):
    one_bit_tiff(tmp_path / "bits.tif")
    settings = engine.Compression(150, 75, image_output="pdf")
    best = compress.compress_image(tmp_path / "bits.tif", tmp_path, settings, True)
    reader = PdfReader(best)
    item = next(iter(reader.pages[0]["/Resources"]["/XObject"].values())).get_object()
    assert int(item.get("/BitsPerComponent", 8)) == 1
    assert best.stat().st_size < 100_000


def test_protected_image_to_pdf_is_saved_even_when_larger(tmp_path):
    Image.new("RGB", (300, 200), "white").save(tmp_path / "small.png")
    (tmp_path / "out").mkdir()
    result = engine.compress_file(
        engine.Source(tmp_path / "small.png"), tmp_path / "out", engine.Compression(150, 75, image_output="pdf"),
        tmp_path, output_password="secret")
    assert result.status == "saved"
    assert PdfReader(result.destination).is_encrypted


# 33: Office files and TIFF memory


def docx_with(path, entries, comment=b""):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.comment = comment
        for name, data in entries.items():
            z.writestr(name, data)


def test_large_zip_entry_is_copied_in_pieces(tmp_path, monkeypatch):
    import tracemalloc
    monkeypatch.setattr(ooxml, "MAX_PICTURE_BYTES", 10_000_000)
    docx_with(tmp_path / "a.docx", {"word/document.xml": b"<x/>", "word/media/blob.png": b"\0" * 80_000_000})
    tracemalloc.start()
    ooxml.rewrite(tmp_path / "a.docx", tmp_path / "b.docx", 150, 65)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 20_000_000
    with zipfile.ZipFile(tmp_path / "b.docx") as z:
        assert len(z.read("word/media/blob.png")) == 80_000_000


def test_entry_over_the_size_limit_is_refused_with_a_message(tmp_path, monkeypatch):
    monkeypatch.setattr(ooxml, "MAX_ENTRY_BYTES", 1000)
    docx_with(tmp_path / "a.docx", {"word/media/big.bin": b"\0" * 5000})
    with pytest.raises(engine.ConversionError, match="too large to compress"):
        ooxml.rewrite(tmp_path / "a.docx", tmp_path / "b.docx", 150, 65)


# B-low items


def test_zip_comment_upper_case_media_and_exif_are_kept(tmp_path):
    out = io.BytesIO()
    Image.new("RGB", (3000, 2000), "red").save(out, "JPEG", quality=95)
    docx_with(tmp_path / "a.docx", {"WORD/MEDIA/photo.jpeg": out.getvalue(), "word/document.xml": b"<x/>"}, b"keep me")
    ooxml.rewrite(tmp_path / "a.docx", tmp_path / "b.docx", 100, 50)
    with zipfile.ZipFile(tmp_path / "b.docx") as z:
        assert z.comment == b"keep me"
        assert len(z.read("WORD/MEDIA/photo.jpeg")) < len(out.getvalue())


def test_encrypted_entry_says_password_protected(tmp_path):
    docx_with(tmp_path / "a.docx", {"word/document.xml": b"<x/>"})
    data = bytearray((tmp_path / "a.docx").read_bytes())
    for marker in (b"PK\x03\x04", b"PK\x01\x02"):
        offset = data.find(marker)
        flag = offset + (6 if marker == b"PK\x03\x04" else 8)
        data[flag] |= 1
    (tmp_path / "a.docx").write_bytes(bytes(data))
    with pytest.raises(engine.ConversionError, match="Password protected"):
        ooxml.rewrite(tmp_path / "a.docx", tmp_path / "b.docx", 150, 65)


def test_kept_jpeg_keeps_its_exif_data(tmp_path):
    image = photo((3000, 2000))
    exif = Image.Exif()
    exif[0x010F] = "DocuLoom Camera Co"
    image.save(tmp_path / "p.jpg", quality=95, exif=exif)
    result = engine.compress_file(engine.Source(tmp_path / "p.jpg"), tmp_path, engine.Compression(100, 60), tmp_path)
    with Image.open(result.destination) as out:
        assert out.getexif().get(0x010F) == "DocuLoom Camera Co"


def test_a_gain_under_one_percent_is_not_called_saved(tmp_path):
    staged = tmp_path / "pass0.pdf"
    staged.write_bytes(b"x" * 995)
    result = CompressResult(name="a.pdf", original_size=1000)
    compress._finish(result, staged, tmp_path / "a.pdf", tmp_path, engine.Compression(150, 75), tmp_path, None, "", "")
    assert result.status == "unchanged"
    big = tmp_path / "pass1.pdf"
    big.write_bytes(b"x" * 900)
    result = CompressResult(name="a.pdf", original_size=1000)
    compress._finish(result, big, tmp_path / "a.pdf", tmp_path, engine.Compression(150, 75), tmp_path, None, "", "")
    assert result.status == "saved"


def test_picture_on_a_user_unit_page_is_measured_in_real_units(tmp_path):
    for unit, narrower in ((1, True), (10, False)):
        writer = PdfWriter()
        image = big_jpeg(writer)
        page_with(writer, b"q 400 0 0 300 0 0 cm /Im0 Do Q", {"/Im0": image}, **{"/UserUnit": NumberObject(unit)})
        out = shrink(written(writer, tmp_path, f"u{unit}.pdf"), tmp_path, dpi=100, quality=60)
        assert (drawn_size(out)[0] < 1600) is narrower


def test_target_search_keeps_one_file_and_cancel_leaves_no_partial_pass(tmp_path):
    from test_compress import scan_pdf
    source = scan_pdf(tmp_path / "a.pdf", 3)
    work = tmp_path / "work"
    work.mkdir()
    settings = engine.Compression(300, 90, target_bytes=1000)
    best = compress.compress_pdf(source, work, settings)
    assert sorted(path.name for path in work.iterdir()) == [best.name]
    cancel_work = tmp_path / "cancel"
    cancel_work.mkdir()
    pages = []

    def on_page(number):
        pages.append(number)
        if len(pages) > 4:
            raise engine.Cancelled()

    with pytest.raises(engine.Cancelled):
        compress.compress_pdf(source, cancel_work, settings, on_page)
    assert len(list(cancel_work.glob("*.pdf"))) <= 1
    assert not list(cancel_work.glob("subset*"))


def test_tiff_with_many_frames_loads_with_bounded_memory(tmp_path):
    frames = [photo((2480, 3508)) for _ in range(1)] * 14
    frames[0].save(tmp_path / "long.tif", save_all=True, append_images=frames[1:], compression="tiff_lzw")
    script = (
        "import sys, ctypes\n"
        "from ctypes import wintypes\n"
        f"sys.path.insert(0, r'{Path(compress.__file__).parents[2]}')\n"
        "from doculoom.engine import compress\n"
        f"compress._load_frames(r'{tmp_path / 'long.tif'}', 150)\n"
        "class C(ctypes.Structure):\n"
        "    _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD), ('Peak', ctypes.c_size_t)] + "
        "[(n, ctypes.c_size_t) for n in ('WS','QPP','QP','QNPP','QNP','PF','PeakPF')]\n"
        "c = C(); c.cb = ctypes.sizeof(c)\n"
        "ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)\n"
        "print(c.Peak // 2**20)\n"
    )
    peak = int(subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True).stdout)
    assert peak < 450


# Second pass findings


def shared_dictionary_pdf(tmp_path, user):
    """A page and another user of the picture share one /Resources dictionary."""
    writer = PdfWriter()
    image = big_jpeg(writer)
    shared = writer._add_object(resources(Im0=image))
    if user == "pattern":
        other = writer._add_object(stream(b"q 400 0 0 300 0 0 cm /Im0 Do Q", **{
            "/PatternType": NumberObject(1), "/PaintType": NumberObject(1), "/TilingType": NumberObject(1),
            "/BBox": NUMBERS(0, 0, 400, 300), "/XStep": NumberObject(400), "/YStep": NumberObject(300),
            "/Resources": shared}))
    elif user == "type3":
        glyph = writer._add_object(stream(b"1000 0 d0 q 400 0 0 300 0 0 cm /Im0 Do Q"))
        other = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type3"),
            NameObject("/FontBBox"): NUMBERS(0, 0, 1000, 1000),
            NameObject("/FontMatrix"): NUMBERS(0.001, 0, 0, 0.001, 0, 0),
            NameObject("/CharProcs"): DictionaryObject({NameObject("/a"): glyph}),
            NameObject("/Encoding"): DictionaryObject({NameObject("/Type"): NameObject("/Encoding"),
                                                       NameObject("/Differences"): ArrayObject([NumberObject(97), NameObject("/a")])}),
            NameObject("/FirstChar"): NumberObject(97), NameObject("/LastChar"): NumberObject(97),
            NameObject("/Widths"): NUMBERS(1000), NameObject("/Resources"): shared}))
    else:
        other = writer._add_object(stream(b"q 400 0 0 300 0 0 cm /Im0 Do Q", **{
            "/Type": NameObject("/XObject"), "/Subtype": NameObject("/Form"), "/BBox": NUMBERS(0, 0, 400, 300),
            "/Resources": shared}))
    page = writer.add_blank_page(612, 792)
    page[NameObject("/Resources")] = shared
    page[NameObject("/Contents")] = writer._add_object(stream(b"q 50 0 0 37 0 0 cm /Im0 Do Q"))
    if user == "pattern":
        shared.get_object()[NameObject("/Pattern")] = DictionaryObject({NameObject("/P0"): other})
    elif user == "type3":
        shared.get_object()[NameObject("/Font")] = DictionaryObject({NameObject("/F1"): other})
    else:
        page[NameObject("/Annots")] = ArrayObject([writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Stamp"),
            NameObject("/Rect"): NUMBERS(0, 0, 400, 300),
            NameObject("/AP"): DictionaryObject({NameObject("/N"): other})}))])
    return written(writer, tmp_path)


@pytest.mark.parametrize("user", ["pattern", "type3", "annotation"])
def test_picture_in_a_dictionary_shared_with_another_user_is_left_alone(tmp_path, user):
    assert drawn_size(shrink(shared_dictionary_pdf(tmp_path, user), tmp_path)) == (1600, 1200)


def test_a_form_drawn_on_the_page_and_used_as_an_annotation_keeps_its_picture(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    appearance = form(writer, b"q 400 0 0 300 0 0 cm /Im0 Do Q", image, "/Im0")
    page = page_with(writer, b"q 0.1 0 0 0.1 0 0 cm /F1 Do Q", {"/F1": appearance})
    page[NameObject("/Annots")] = ArrayObject([writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Stamp"),
        NameObject("/Rect"): NUMBERS(0, 0, 400, 300), NameObject("/AP"): DictionaryObject({NameObject("/N"): appearance})}))])
    assert (1600, 1200) in picture_sizes(shrink(written(writer, tmp_path), tmp_path))


def test_a_picture_that_is_also_a_soft_mask_is_not_shrunk_through_the_mask(tmp_path):
    writer = PdfWriter()
    mask = picture(writer, zlib.compress(b"\x80" * (1600 * 1200)), (1600, 1200), kind="/FlateDecode", space="/DeviceGray")
    covered = picture(writer, jpeg(photo((1600, 1200))), (1600, 1200), extra={NameObject("/SMask"): mask})
    page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q q 400 0 0 300 0 400 cm /Im1 Do Q", {"/Im0": covered, "/Im1": mask})
    sizes = picture_sizes(shrink(written(writer, tmp_path), tmp_path))
    assert sizes.count((1600, 1200)) == 1  # the picture drawn large keeps its size; the small one has its own mask


def test_a_mask_shared_with_a_protected_picture_is_not_shrunk(tmp_path):
    writer = PdfWriter()
    mask = picture(writer, zlib.compress(bytes(range(256)) * 4688 + b"\0" * 1088), (1600, 1200), kind="/FlateDecode",
                   space="/DeviceGray")
    small = picture(writer, jpeg(photo((1600, 1200))), (1600, 1200), extra={NameObject("/SMask"): mask})
    guarded = picture(writer, jpeg(photo((1600, 1200))), (1600, 1200), extra={NameObject("/SMask"): mask})
    page = page_with(writer, b"q 50 0 0 37 0 0 cm /Im0 Do Q", {"/Im0": small})
    pattern = writer._add_object(stream(b"q 400 0 0 300 0 0 cm /Im1 Do Q", **{
        "/PatternType": NumberObject(1), "/PaintType": NumberObject(1), "/TilingType": NumberObject(1),
        "/BBox": NUMBERS(0, 0, 400, 300), "/XStep": NumberObject(400), "/YStep": NumberObject(300),
        "/Resources": resources(Im1=guarded)}))
    page["/Resources"][NameObject("/Pattern")] = DictionaryObject({NameObject("/P0"): pattern})
    sizes = picture_sizes(shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60))
    assert sizes.count((1600, 1200)) == 3  # the shared mask and the protected picture and its use keep their size


def test_resources_on_the_pages_node_do_not_switch_off_compression(tmp_path):
    writer = PdfWriter()
    images = {f"Im{number}": big_jpeg(writer) for number in range(6)}
    for number in range(6):
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Contents")] = writer._add_object(stream(b"q 144 0 0 108 0 0 cm /Im%d Do Q" % number))
    writer.root_object["/Pages"][NameObject("/Resources")] = resources(**images)
    for page in writer.pages:
        page.pop("/Resources", None)
    out = shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60)
    assert all(width < 400 for width, _ in picture_sizes(out))


def test_one_unreadable_page_costs_only_its_own_pictures(tmp_path):
    writer = PdfWriter()
    for number in range(3):
        image = big_jpeg(writer)
        content = b"q 144 0 0 108 0 0 cm /Im0 Do Q" if number != 1 else b"q q q [ [ ( 1 0 0 Tj <<< >> /Im0 Do"
        page_with(writer, content, {"/Im0": image})
    sizes = picture_sizes(shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60))
    assert sorted(width < 400 for width, _ in sizes) == [False, True, True]


def test_the_scan_budget_is_per_page(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfimages, "SCAN_BUDGET", 3000)
    writer = PdfWriter()
    for number in range(8):
        image = big_jpeg(writer)
        wrapper = form(writer, b"0 g " * 2000 + b"q 400 0 0 300 0 0 cm /Im0 Do Q", image, "/Im0")
        page_with(writer, b"/F1 Do", {"/F1": wrapper})
    sizes = picture_sizes(shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60))
    assert len(sizes) == 8 and all(width < 1600 for width, _ in sizes)


def test_a_page_over_its_budget_leaves_only_its_own_pictures(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfimages, "SCAN_BUDGET", 1000)
    writer = PdfWriter()
    for number in range(3):
        image = big_jpeg(writer)
        filler = b"0 g " * (5000 if number == 1 else 10)
        wrapper = form(writer, filler + b"q 400 0 0 300 0 0 cm /Im0 Do Q", image, "/Im0")
        page_with(writer, b"/F1 Do", {"/F1": wrapper})
    sizes = picture_sizes(shrink(written(writer, tmp_path), tmp_path, dpi=100, quality=60))
    assert sorted(width == 1600 for width, _ in sizes) == [False, False, True]


def test_decoded_pictures_are_not_kept_in_memory(tmp_path):
    raw = bytes((x * 7) % 256 for x in range(600 * 3)) * 800
    writer = PdfWriter()
    image = picture(writer, zlib.compress(raw), (600, 800), kind="/FlateDecode")
    page_with(writer, b"q 100 0 0 133 0 0 cm /Im0 Do Q", {"/Im0": image})
    source = written(writer, tmp_path)
    clone = PdfWriter(clone_from=PdfReader(source))
    item = next(iter(clone.pages[0]["/Resources"]["/XObject"].values())).get_object()
    pdfimages._shrink(item, (100, 133), 100, 60, {}, clone)
    assert getattr(item, "decoded_self", None) is None


def test_malformed_user_unit_does_not_fail_the_file(tmp_path):
    for number, value in enumerate((NameObject("/Foo"), ArrayObject([NumberObject(1)]), FloatObject(1e-30))):
        writer = PdfWriter()
        image = big_jpeg(writer)
        page_with(writer, b"q 144 0 0 108 0 0 cm /Im0 Do Q", {"/Im0": image}, **{"/UserUnit": value})
        out = shrink(written(writer, tmp_path, f"u{number}.pdf"), tmp_path)
        assert PdfReader(out).pages


def test_each_frame_of_a_tiff_is_fitted_on_its_own(tmp_path):
    first, second = photo((6000, 4000)), photo((1600, 1200))
    first.save(tmp_path / "m.tif", save_all=True, append_images=[second], compression="tiff_lzw")
    _, frames, _ = compress._load_frames(tmp_path / "m.tif", 150)
    assert frames[0].size == (1754, 1169) and frames[1].size == (1600, 1200)


def test_one_bit_pictures_keep_their_thin_lines_when_shrunk(tmp_path):
    page = Image.new("1", (4960, 7016), 1)
    for top in range(100, 7000, 60):
        page.paste(0, (200, top, 4700, top + 3))
    page.save(tmp_path / "scan.tif", compression="group4")
    _, frames, _ = compress._load_frames(tmp_path / "scan.tif", 150)
    shrunk = frames[0]
    assert shrunk.mode == "1" and shrunk.size == (1240, 1754)
    column = [shrunk.getpixel((600, y)) for y in range(shrunk.height)]
    lines = sum(1 for before, now in zip([255] + column, column) if before and not now)
    assert lines >= 0.9 * len(range(100, 7000, 60))


def test_a_pdf_with_a_big_stream_can_get_an_output_password(tmp_path):
    writer = PdfWriter()
    image = big_jpeg(writer)
    page_with(writer, b"q 144 0 0 108 0 0 cm /Im0 Do Q", {"/Im0": image})
    writer.root_object[NameObject("/Extra")] = writer._add_object(stream(b"\0" * 80_000_000))
    source = written(writer, tmp_path)
    (tmp_path / "out").mkdir()
    result = engine.compress_file(engine.Source(source), tmp_path / "out", engine.Compression(100, 60), tmp_path,
                                  output_password="secret")
    assert result.status == "saved"
    reader = PdfReader(result.destination)
    assert reader.is_encrypted and reader.decrypt("secret")


def test_text_and_other_converted_results_are_saved_even_when_bigger(tmp_path):
    (tmp_path / "note.txt").write_text("a few words\n" * 20)
    (tmp_path / "out").mkdir()
    result = engine.compress_file(engine.Source(tmp_path / "note.txt"), tmp_path / "out", engine.Compression(150, 75),
                                  tmp_path)
    assert result.status == "saved" and result.destination.suffix == ".pdf"
    Image.new("RGB", (60, 40), "white").save(tmp_path / "tiny.png")
    result = engine.compress_file(engine.Source(tmp_path / "tiny.png"), tmp_path / "out",
                                  engine.Compression(150, 75, image_output="pdf"), tmp_path)
    assert result.status == "unchanged"


def test_a_failing_font_pass_keeps_the_picture_pass(tmp_path, monkeypatch):
    from test_compress import scan_pdf
    source = scan_pdf(tmp_path / "a.pdf", 2)
    monkeypatch.setattr(pdfimages, "font_bytes", lambda path: 10**9)

    def broken(*args, **kwargs):
        raise engine.ConversionError("Ghostscript could not process this file")

    monkeypatch.setattr(ghostscript, "run", broken)
    work = tmp_path / "w"
    work.mkdir()
    best = compress.compress_pdf(source, work, engine.Compression(100, 60))
    assert best.exists() and best.stat().st_size < source.stat().st_size / 2
    assert [path.name for path in work.iterdir()] == [best.name]


def test_merge_then_compress_does_not_report_a_tiny_gain_as_saved(tmp_path, monkeypatch):
    make_pdf = __import__("test_gui").make_pdf
    make_pdf(tmp_path / "m.pdf", 3)
    size = (tmp_path / "m.pdf").stat().st_size
    smaller = tmp_path / "pass0.pdf"
    smaller.write_bytes(b"x" * (size - 1))
    monkeypatch.setattr(compress, "compress_pdf", lambda *args, **kwargs: smaller)
    result = compress.compress_output(tmp_path / "m.pdf", engine.Compression(150, 75), tmp_path)
    assert result.status == "unchanged" and (tmp_path / "m.pdf").stat().st_size == size


def test_a_tiff_too_big_to_hold_is_refused_with_a_message(tmp_path, monkeypatch):
    tiff = tmp_path / "t.tif"
    frames = [photo((600, 400)) for _ in range(4)]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])
    monkeypatch.setattr(compress, "MAX_FRAME_BYTES", 1_000_000)
    with pytest.raises(engine.ConversionError, match="Too many pages"):
        compress._load_frames(tiff, 300)


def test_cancel_is_noticed_inside_a_big_zip_entry(tmp_path):
    docx_with(tmp_path / "a.docx", {"word/document.xml": b"<x/>", "word/embeddings/blob.bin": b"\0" * 60_000_000})
    calls = []

    def cancelled():
        calls.append(1)
        return len(calls) > 5

    with pytest.raises(engine.Cancelled):
        ooxml.rewrite(tmp_path / "a.docx", tmp_path / "b.docx", 150, 65, cancelled)


def test_videos_are_not_read_and_stored_entries_stay_stored(tmp_path, monkeypatch):
    with zipfile.ZipFile(tmp_path / "a.pptx", "w") as z:
        z.writestr("ppt/presentation.xml", "<x/>", zipfile.ZIP_STORED)
        z.writestr("ppt/media/clip.mp4", b"\0" * 5000, zipfile.ZIP_STORED)
    monkeypatch.setattr(ooxml, "_shrink", lambda *args: pytest.fail("a video was read as a picture"))
    ooxml.rewrite(tmp_path / "a.pptx", tmp_path / "b.pptx", 150, 65)
    with zipfile.ZipFile(tmp_path / "b.pptx") as z:
        assert all(info.compress_type == zipfile.ZIP_STORED for info in z.infolist())


def test_signature_folder_in_capitals_and_oversized_totals_are_refused(tmp_path, monkeypatch):
    docx_with(tmp_path / "a.docx", {"word/document.xml": b"<x/>", "_XMLSIGNATURES/sig1.xml": b"<s/>"})
    with pytest.raises(engine.ConversionError, match="Signed file"):
        ooxml.rewrite(tmp_path / "a.docx", tmp_path / "b.docx", 150, 65)
    monkeypatch.setattr(ooxml, "MAX_TOTAL_BYTES", 100)
    docx_with(tmp_path / "c.docx", {"word/document.xml": b"x" * 500})
    with pytest.raises(engine.ConversionError, match="too large to compress"):
        ooxml.rewrite(tmp_path / "c.docx", tmp_path / "d.docx", 150, 65)
