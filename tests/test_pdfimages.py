import io
import zlib

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject, TextStringObject,
)

from doculoom import engine
from doculoom.engine import pdfimages
from test_compress import photo


def jpeg(image, quality=95):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


def picture(writer, data, size, kind="/DCTDecode", space="/DeviceRGB", extra=None):
    item = StreamObject()
    item._data = data
    item.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(size[0]), NameObject("/Height"): NumberObject(size[1]),
        NameObject("/ColorSpace"): NameObject(space), NameObject("/BitsPerComponent"): NumberObject(8),
    })
    if kind:
        item[NameObject("/Filter")] = NameObject(kind)
    item.update(extra or {})
    return writer._add_object(item)


def build_page(writer, reference, content, size=(612, 792)):
    """Add a page that draws the picture with the given content stream, which names it /Im0."""
    page = writer.add_blank_page(*size)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): reference})})
    contents = StreamObject()
    contents._data = content
    page[NameObject("/Contents")] = writer._add_object(contents)
    return page


def finish(writer, path):
    writer.write(path)
    return path


def make(tmp_path, data, size, content, **options):
    writer = PdfWriter()
    build_page(writer, picture(writer, data, size, **options), content)
    return finish(writer, tmp_path / "a.pdf")


def first_image(path):
    page = PdfReader(path).pages[0]
    return next(iter(page["/Resources"]["/XObject"].values())).get_object()


def shrink(source, tmp_path, dpi=100, quality=60, **options):
    out = tmp_path / "out.pdf"
    pdfimages.shrink_pictures(source, out, dpi, quality, **options)
    return out


def test_picture_is_brought_down_to_its_placed_resolution(tmp_path):
    source = make(tmp_path, jpeg(photo((3000, 2000))), (3000, 2000), b"q 720 0 0 480 36 100 cm /Im0 Do Q")
    item = first_image(shrink(source, tmp_path))
    assert (item["/Width"], item["/Height"]) == (1000, 667)
    assert item["/Filter"] == "/DCTDecode"


def test_picture_drawn_twice_keeps_the_resolution_of_the_larger_drawing(tmp_path):
    source = make(tmp_path, jpeg(photo((3000, 2000))), (3000, 2000),
                  b"q 72 0 0 48 0 0 cm /Im0 Do Q q 720 0 0 480 0 200 cm /Im0 Do Q")
    assert first_image(shrink(source, tmp_path))["/Width"] == 1000


def test_turned_drawing_is_measured_along_its_edges(tmp_path):
    source = make(tmp_path, jpeg(photo((3000, 2000))), (3000, 2000), b"q 0 720 -480 0 500 0 cm /Im0 Do Q")
    assert first_image(shrink(source, tmp_path))["/Width"] == 1000


def test_picture_inside_a_form_uses_the_form_matrix(tmp_path):
    writer = PdfWriter()
    reference = picture(writer, jpeg(photo((3000, 2000))), (3000, 2000))
    form = StreamObject()
    form._data = b"q 720 0 0 480 0 0 cm /Im0 Do Q"
    form.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject([FloatObject(v) for v in (0, 0, 720, 480)]),
        NameObject("/Matrix"): ArrayObject([FloatObject(v) for v in (0.5, 0, 0, 0.5, 0, 0)]),
        NameObject("/Resources"): DictionaryObject({NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): reference})}),
    })
    page = writer.add_blank_page(612, 792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(
        {NameObject("/Fm0"): writer._add_object(form)})})
    contents = StreamObject()
    contents._data = b"q 1 0 0 1 0 0 cm /Fm0 Do Q"
    page[NameObject("/Contents")] = writer._add_object(contents)
    out = shrink(finish(writer, tmp_path / "a.pdf"), tmp_path)
    form_item = first_image(out)
    item = next(iter(form_item["/Resources"]["/XObject"].values())).get_object()
    assert item["/Width"] == 500


def test_picture_already_at_the_target_is_left_alone(tmp_path):
    data = jpeg(photo((700, 500)), quality=55)
    source = make(tmp_path, data, (700, 500), b"q 504 0 0 360 0 0 cm /Im0 Do Q")
    assert first_image(shrink(source, tmp_path))._data == data


def test_thin_pictures_are_left_alone(tmp_path):
    thin = jpeg(photo((3000, 6)))
    assert first_image(shrink(make(tmp_path, thin, (3000, 6), b"q 720 0 0 2 0 0 cm /Im0 Do Q"), tmp_path))._data == thin


def test_flate_photograph_becomes_a_jpeg_and_a_graphic_stays_lossless(tmp_path):
    data = zlib.compress(photo((1500, 1000)).tobytes())
    source = make(tmp_path, data, (1500, 1000), b"q 360 0 0 240 0 0 cm /Im0 Do Q", kind="/FlateDecode")
    item = first_image(shrink(source, tmp_path))
    assert item["/Filter"] == "/DCTDecode" and item["/Width"] == 500
    graphic = Image.new("RGB", (1500, 1000), "white")
    graphic.paste("navy", (100, 100, 900, 500))
    source = make(tmp_path, zlib.compress(graphic.tobytes()), (1500, 1000), b"q 360 0 0 240 0 0 cm /Im0 Do Q",
                  kind="/FlateDecode")
    item = first_image(shrink(source, tmp_path))
    assert item["/Filter"] == "/FlateDecode" and item["/Width"] == 500
    assert Image.frombytes("RGB", (500, 333), item.get_data()).getpixel((100, 100)) == (0, 0, 128)


def test_grey_scan_becomes_a_jpeg(tmp_path):
    scan = Image.effect_noise((2000, 2800), 30)
    source = make(tmp_path, zlib.compress(scan.tobytes()), (2000, 2800), b"q 595 0 0 833 0 0 cm /Im0 Do Q",
                  kind="/FlateDecode", space="/DeviceGray")
    item = first_image(shrink(source, tmp_path))
    assert item["/Filter"] == "/DCTDecode" and item["/Width"] == 826


def test_forms_bookmarks_and_links_survive(tmp_path):
    writer = PdfWriter()
    reference = picture(writer, jpeg(photo((3000, 2000))), (3000, 2000))
    page = build_page(writer, reference, b"q 720 0 0 480 0 0 cm /Im0 Do Q")
    field = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject("name"),
        NameObject("/V"): TextStringObject("Asha Rao"),
        NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (10, 10, 100, 30)]),
    }))
    page[NameObject("/Annots")] = ArrayObject([field])
    writer.root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject([field])})
    writer.add_outline_item(title="Start", page_number=0)
    reader = PdfReader(shrink(finish(writer, tmp_path / "a.pdf"), tmp_path))
    assert reader.get_fields()["name"]["/V"] == "Asha Rao"
    assert [item.title for item in reader.outline] == ["Start"]


def test_protected_source_gives_an_unprotected_result_and_a_wrong_password_is_refused(tmp_path):
    writer = PdfWriter()
    reference = picture(writer, jpeg(photo((3000, 2000))), (3000, 2000))
    build_page(writer, reference, b"q 720 0 0 480 0 0 cm /Im0 Do Q")
    writer.encrypt("secret", algorithm="AES-256")
    source = finish(writer, tmp_path / "a.pdf")
    out = shrink(source, tmp_path, password="secret")
    assert not PdfReader(out).is_encrypted and out.stat().st_size < source.stat().st_size / 2
    with pytest.raises(engine.PasswordError, match="Wrong password"):
        shrink(source, tmp_path, password="nope")


def test_pages_are_reported_and_cancel_stops_the_work(tmp_path):
    writer = PdfWriter()
    reference = picture(writer, jpeg(photo((600, 400))), (600, 400))
    for _ in range(3):
        build_page(writer, reference, b"q 300 0 0 200 0 0 cm /Im0 Do Q")
    source = finish(writer, tmp_path / "a.pdf")
    pages = []
    shrink(source, tmp_path, on_page=pages.append)
    assert pages == [1, 2, 3]
    with pytest.raises(engine.Cancelled):
        shrink(source, tmp_path, cancelled=lambda: True)


def test_picture_with_a_soft_mask_is_shrunk_together_with_its_mask(tmp_path):
    writer = PdfWriter()
    colour = photo((1500, 1000))
    alpha = Image.new("L", (1500, 1000), 0)
    alpha.paste(255, (200, 100, 1300, 900))
    mask = picture(writer, zlib.compress(alpha.tobytes()), (1500, 1000), "/FlateDecode", "/DeviceGray")
    reference = picture(writer, zlib.compress(colour.tobytes()), (1500, 1000), "/FlateDecode",
                        extra={NameObject("/SMask"): mask})
    build_page(writer, reference, b"q 360 0 0 240 0 0 cm /Im0 Do Q")
    item = first_image(shrink(finish(writer, tmp_path / "a.pdf"), tmp_path))
    assert item["/Width"] == 500 and item["/Filter"] == "/DCTDecode"
    shrunk = item["/SMask"].get_object()
    assert (shrunk["/Width"], shrunk["/Height"]) == (500, 333)
    edge = Image.frombytes("L", (500, 333), shrunk.get_data())
    assert edge.getpixel((250, 166)) == 255 and edge.getpixel((10, 10)) == 0


def test_picture_with_a_premultiplied_mask_is_left_alone(tmp_path):
    writer = PdfWriter()
    mask = picture(writer, zlib.compress(bytes(1500 * 1000)), (1500, 1000), "/FlateDecode", "/DeviceGray",
                   extra={NameObject("/Matte"): ArrayObject([FloatObject(0)] * 3)})
    data = zlib.compress(photo((1500, 1000)).tobytes())
    reference = picture(writer, data, (1500, 1000), "/FlateDecode", extra={NameObject("/SMask"): mask})
    build_page(writer, reference, b"q 360 0 0 240 0 0 cm /Im0 Do Q")
    item = first_image(shrink(finish(writer, tmp_path / "a.pdf"), tmp_path))
    assert item["/Width"] == 1500


def test_font_share_counts_embedded_font_files(tmp_path):
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    file = StreamObject()
    file._data = bytes(50_000)
    descriptor = writer._add_object(DictionaryObject({NameObject("/FontFile2"): writer._add_object(file)}))
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/TrueType"),
        NameObject("/FontDescriptor"): descriptor,
    }))
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    writer.write(tmp_path / "a.pdf")
    assert pdfimages.font_bytes(tmp_path / "a.pdf") == 50_000


def test_pages_without_readable_content_do_not_stop_the_work(tmp_path):
    writer = PdfWriter()
    reference = picture(writer, jpeg(photo((600, 400))), (600, 400))
    empty = build_page(writer, reference, b"")
    del empty["/Contents"]
    build_page(writer, reference, b"q 300 0 0 200 0 0 << /BI broken Do Q (((")
    build_page(writer, reference, b"q 300 0 0 200 0 0 cm /Im0 Do Q")
    out = shrink(finish(writer, tmp_path / "a.pdf"), tmp_path)
    assert len(PdfReader(out).pages) == 3
