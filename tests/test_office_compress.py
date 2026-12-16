import io
import zipfile

import pytest
import win32com.client
from PIL import Image

from doculoom import engine
from doculoom.ui.compress_page import CompressPage
from test_compress import photo
from test_gui import add_and_wait, row, run_dialog


def jpeg_bytes(image, quality=95, **options):
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, **options)
    return buffer.getvalue()


def package(path, media, extra=()):
    """Write a zip laid out like an Office file, with the given pictures."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("ppt/slides/slide1.xml", "<slide/>" * 50)
        for name, data in media.items():
            archive.writestr(f"ppt/media/{name}", data)
        for name in extra:
            archive.writestr(name, "<x/>")
    return path


def compress(path, out, **settings):
    out.mkdir(exist_ok=True)
    return engine.compress_file(engine.Source(path), out, engine.Compression(100, 60, **settings), out.parent)


def test_pictures_are_shrunk_and_the_format_is_kept(tmp_path):
    transparent = io.BytesIO()
    Image.new("RGBA", (3000, 2000), (255, 0, 0, 128)).save(transparent, "PNG")
    rotated = Image.Exif()
    rotated[0x0112] = 6
    source = package(tmp_path / "deck.pptx", {
        "image1.jpeg": jpeg_bytes(photo((3000, 2000)), exif=rotated), "image2.png": transparent.getvalue(),
        "clip.mp4": b"video" * 100, "drawing.emf": b"vector" * 100,
    })
    result = compress(source, tmp_path / "out")
    assert result.status == "saved" and result.destination.name == "deck_compressed.pptx"
    assert result.size < result.original_size / 2
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(result.destination) as after:
        assert after.namelist() == before.namelist()
        for name in ("ppt/slides/slide1.xml", "ppt/media/clip.mp4", "ppt/media/drawing.emf"):
            assert after.read(name) == before.read(name)
        with Image.open(io.BytesIO(after.read("ppt/media/image1.jpeg"))) as image:
            assert image.format == "JPEG" and image.size == (1169, 779)
            assert image.getexif()[0x0112] == 6
        with Image.open(io.BytesIO(after.read("ppt/media/image2.png"))) as image:
            assert image.format == "PNG" and image.mode == "RGBA" and image.getpixel((0, 0))[3] == 128


def test_nothing_is_saved_when_it_would_not_be_smaller(tmp_path):
    source = package(tmp_path / "a.pptx", {})
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
    result = compress(source, tmp_path / "out")
    assert result.status == "unchanged" and list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("content,extra,message", [
    (b"not a zip", (), "Password protected or damaged file"),
    (None, ("_xmlsignatures/sig1.xml",), "Signed file, left unchanged"),
])
def test_files_that_cannot_be_rewritten_are_reported(tmp_path, content, extra, message):
    source = tmp_path / "a.docx"
    if content:
        source.write_bytes(content)
    else:
        package(source, {}, extra)
    with pytest.raises(engine.ConversionError, match=message):
        compress(source, tmp_path / "out")


def powerpoint_with_picture(tmp_path):
    picture = tmp_path / "photo.jpg"
    photo((3000, 2000)).save(picture, quality=95)
    try:
        app = win32com.client.DispatchEx("PowerPoint.Application")
    except Exception:
        pytest.skip("PowerPoint is not installed")
    path = tmp_path / "deck.pptx"
    try:
        deck = app.Presentations.Add(False)
        deck.Slides.Add(1, 12).Shapes.AddPicture(str(picture), False, True, 10, 10, 600, 400)
        deck.SaveAs(str(path))
        deck.Close()
    finally:
        app.Quit()
    return path


def test_a_real_presentation_still_opens_after_compression(tmp_path):
    source = powerpoint_with_picture(tmp_path)
    result = compress(source, tmp_path / "out")
    assert result.status == "saved" and result.size < result.original_size / 2
    app = win32com.client.DispatchEx("PowerPoint.Application")
    try:
        deck = app.Presentations.Open(str(result.destination), True, False, False)
        shape = deck.Slides(1).Shapes(1)
        assert (round(shape.Width), round(shape.Height)) == (600, 400)
        deck.Close()
    finally:
        app.Quit()


@pytest.mark.parametrize("output,suffix", [("keep", ".pptx"), ("pdf", ".pdf")])
def test_compress_page_follows_the_output_choice(tmp_path, output, suffix):
    source = powerpoint_with_picture(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    add_and_wait(page, [source])
    assert row(page.files, 0).text(page.files.column("status")) == "Ready"
    page.image_output.setCurrentIndex(page.image_output.findData(output))
    run_dialog(page.compress_dialog(out))
    assert [path.name for path in out.iterdir()] == [f"deck_compressed{suffix}"]


def office_app(name):
    try:
        app = win32com.client.DispatchEx(name)
    except Exception:
        pytest.skip(f"{name} is not installed")
    app.DisplayAlerts = 0
    return app


@pytest.mark.parametrize("kind", ["docx", "xlsx"])
def test_real_documents_still_open_after_compression(tmp_path, kind):
    picture = tmp_path / "photo.jpg"
    photo((3000, 2000)).save(picture, quality=95)
    source = tmp_path / f"a.{kind}"
    app = office_app("Word.Application" if kind == "docx" else "Excel.Application")
    try:
        if kind == "docx":
            document = app.Documents.Add()
            document.Content.InlineShapes.AddPicture(str(picture), False, True)
            document.SaveAs2(str(source), 16)
            document.Close(False)
        else:
            book = app.Workbooks.Add()
            book.Worksheets(1).Shapes.AddPicture(str(picture), False, True, 10, 10, 600, 400)
            book.SaveAs(str(source), 51)
            book.Close(False)
        result = compress(source, tmp_path / "out")
        assert result.status == "saved" and result.size < result.original_size / 2
        if kind == "docx":
            document = app.Documents.Open(str(result.destination), ReadOnly=True)
            assert document.InlineShapes.Count == 1
            document.Close(False)
        else:
            book = app.Workbooks.Open(str(result.destination), 0, True)
            assert book.Worksheets(1).Shapes.Count == 1
            book.Close(False)
    finally:
        app.Quit()
