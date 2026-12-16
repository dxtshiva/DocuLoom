import zipfile
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from doculoom import engine
from doculoom.ui.convert_page import ConvertPage
from test_gui import add_and_wait, make_pdf, row, run_dialog


def picture(path, size=(300, 200), colour="red", mode="RGB"):
    Image.new(mode, size, colour).save(path)
    return path


def convert(source, tmp_path, target, **options):
    out, work = tmp_path / "out", tmp_path / "work"
    out.mkdir(exist_ok=True)
    work.mkdir(exist_ok=True)
    if not isinstance(source, engine.Source):
        source = engine.Source(source)
    paths, note = engine.convert_file(source, out, target, work, **options)
    assert list(work.iterdir()) == []
    return paths, note


@pytest.mark.parametrize("name,target,reason", [
    ("a.pdf", "jpg", ""), ("a.pdf", "docx", ""), ("a.pdf", "txt", ""), ("a.pdf", "pdf", "Already PDF"),
    ("a.pdf", "xlsx", "Cannot become XLSX"),
    ("a.jpeg", "png", ""), ("a.jpeg", "jpg", "Already JPG"), ("a.tif", "tiff", "Already TIFF"), ("a.gif", "pdf", ""),
    ("a.rtf", "docx", ""), ("a.docx", "xlsx", "Cannot become XLSX"),
    ("a.xls", "csv", ""), ("a.ppt", "pptx", ""), ("a.csv", "pdf", ""), ("a.csv", "xlsx", "Cannot become XLSX"),
])
def test_which_formats_a_file_can_become(name, target, reason):
    assert engine.why_not(Path(name), target) == reason


def test_image_and_text_become_pdf_without_overwriting(tmp_path):
    image = picture(tmp_path / "a.png")
    text = tmp_path / "a.txt"
    text.write_text("hello", encoding="utf-8")
    first, _ = convert(image, tmp_path, "pdf")
    second, _ = convert(text, tmp_path, "pdf")
    assert [path.name for path in first + second] == ["a.pdf", "a (2).pdf"]
    assert all(len(PdfReader(path).pages) == 1 for path in first + second)


def test_pdf_result_can_be_protected(tmp_path):
    paths, _ = convert(picture(tmp_path / "a.png"), tmp_path, "pdf", output_password="new")
    reader = PdfReader(paths[0])
    assert reader.is_encrypted and reader.decrypt("new") and len(reader.pages) == 1


def choose(page, target):
    page.format.setCurrentIndex(page.format.findData(target))


def test_convert_page_marks_files_that_cannot_become_the_format(tmp_path):
    make_pdf(tmp_path / "a.pdf", 2)
    image = picture(tmp_path / "b.png")
    page = ConvertPage()
    add_and_wait(page, [tmp_path / "a.pdf", image])
    status = page.files.column("status")
    statuses = lambda: [row(page.files, i).text(status) for i in range(2)]
    assert statuses() == ["Already PDF", "Ready"]
    assert [source.path for source in page.files.sources()] == [image]
    choose(page, "jpg")
    assert statuses() == ["Ready", "Ready"]
    choose(page, "docx")
    assert statuses() == ["Ready", "Cannot become DOCX"]
    choose(page, "xlsx")
    assert not page.action_button.isEnabled()


def test_convert_page_shows_only_the_settings_that_apply(tmp_path):
    page = ConvertPage()
    assert page.format.currentData() == "pdf"
    assert not page.page_cards[0].isHidden() and page.protect.frame.isEnabled() and not page.dpi.isVisibleTo(page)
    choose(page, "jpg")
    assert page.page_cards[0].isHidden() and not page.protect.frame.isEnabled() and page.dpi.isVisibleTo(page)
    assert page.dpi.value() == 150 and (page.dpi.minimum(), page.dpi.maximum()) == (36, 600)


def test_protection_is_ignored_for_other_formats(tmp_path):
    page = ConvertPage()
    page.protect.enabled.setChecked(True)
    page.protect.password.setText("a")
    choose(page, "png")
    assert page.confirm() is True
    assert page.protect.value() == ""


def test_convert_page_converts_the_listed_files(tmp_path):
    image = picture(tmp_path / "b.png")
    out = tmp_path / "out"
    out.mkdir()
    page = ConvertPage()
    add_and_wait(page, [image])
    dialog = page.convert_dialog(out)
    run_dialog(dialog)
    assert dialog.title.text() == "Conversion complete"
    assert dialog.message.text() == "Converted 1 of 1 file(s) into 1 file(s) in out."
    assert (out / "b.pdf").exists()
    assert row(page.files, 0).text(page.files.column("status")) == "Saved"


@pytest.mark.parametrize("target,kind,suffix", [("jpg", "JPEG", "jpg"), ("png", "PNG", "png"), ("tiff", "TIFF", "tif")])
def test_pdf_becomes_one_picture_per_page(tmp_path, target, kind, suffix):
    make_pdf(tmp_path / "a.pdf", 3)
    seen = []
    paths, _ = convert(tmp_path / "a.pdf", tmp_path, target, dpi=144, on_page=seen.append)
    assert [path.name for path in paths] == [f"a_01.{suffix}", f"a_02.{suffix}", f"a_03.{suffix}"]
    assert seen == [1, 2, 3]
    with Image.open(paths[0]) as image:
        assert image.format == kind and image.size == (200, 200)


def test_page_range_keeps_the_original_page_numbers(tmp_path):
    make_pdf(tmp_path / "a.pdf", 12)
    paths, _ = convert(engine.Source(tmp_path / "a.pdf", "11,2"), tmp_path, "png")
    assert [path.name for path in paths] == ["a_11.png", "a_02.png"]


def test_protected_pdf_converts_with_its_password(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("secret", algorithm="AES-256")
    writer.write(tmp_path / "a.pdf")
    paths, _ = convert(engine.Source(tmp_path / "a.pdf", password="secret"), tmp_path, "png")
    assert len(paths) == 1


def words_pdf(path, words="Sales grew by twelve percent."):
    writer = PdfWriter()
    page = writer.add_blank_page(300, 200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject(
        {NameObject("/F1"): writer._add_object(font)})})
    stream = StreamObject()
    stream._data = f"BT /F1 12 Tf 20 100 Td ({words}) Tj ET".encode()
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    return path


def test_pdf_becomes_text(tmp_path):
    paths, _ = convert(words_pdf(tmp_path / "a.pdf"), tmp_path, "txt")
    assert paths[0].name == "a.txt"
    assert "Sales grew by twelve percent." in paths[0].read_text(encoding="utf-8")


def test_pdf_without_text_is_reported(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    with pytest.raises(engine.ConversionError, match="No text found in this PDF"):
        convert(tmp_path / "a.pdf", tmp_path, "txt")


def test_convert_page_uses_the_resolution_and_page_range(tmp_path):
    make_pdf(tmp_path / "a.pdf", 3)
    out = tmp_path / "out"
    out.mkdir()
    page = ConvertPage()
    choose(page, "png")
    page.dpi.setValue(72)
    add_and_wait(page, [tmp_path / "a.pdf"])
    page.files.tree.range_committed.emit(row(page.files, 0), "2-3")
    dialog = page.convert_dialog(out)
    run_dialog(dialog)
    assert sorted(path.name for path in out.iterdir()) == ["a_02.png", "a_03.png"]
    with Image.open(out / "a_02.png") as image:
        assert image.size == (100, 100)
    assert dialog.message.text() == "Converted 1 of 1 file(s) into 2 file(s) in out."


@pytest.mark.parametrize("source_type", ["jpg", "png", "tif", "bmp", "gif"])
@pytest.mark.parametrize("target,kind", [("jpg", "JPEG"), ("png", "PNG"), ("tiff", "TIFF"), ("bmp", "BMP")])
def test_every_image_pair(tmp_path, source_type, target, kind):
    source = picture(tmp_path / f"a.{source_type}")
    if engine.why_not(source, target):
        return
    paths, _ = convert(source, tmp_path, target)
    with Image.open(paths[0]) as image:
        assert image.format == kind and image.size == (300, 200)
        red, green, blue = image.convert("RGB").getpixel((10, 10))
        assert red > 240 and green < 20 and blue < 20


@pytest.mark.parametrize("target", ["jpg", "bmp"])
def test_transparent_areas_turn_white(tmp_path, target):
    source = tmp_path / "a.png"
    Image.new("RGBA", (20, 20), (255, 0, 0, 0)).save(source)
    paths, _ = convert(source, tmp_path, target)
    with Image.open(paths[0]) as image:
        assert min(image.convert("RGB").getpixel((5, 5))) > 250


def test_multi_page_tiff_gives_one_file_per_page(tmp_path):
    frames = [Image.new("RGB", (20, 20), colour) for colour in ("red", "lime", "blue")]
    frames[0].save(tmp_path / "a.tif", save_all=True, append_images=frames[1:])
    paths, _ = convert(tmp_path / "a.tif", tmp_path, "png")
    assert [path.name for path in paths] == ["a_01.png", "a_02.png", "a_03.png"]
    with Image.open(paths[2]) as image:
        assert image.getpixel((5, 5)) == (0, 0, 255)


def test_animated_gif_gives_its_first_frame(tmp_path):
    frames = [Image.new("RGB", (20, 20), colour) for colour in ("red", "lime")]
    frames[0].save(tmp_path / "a.gif", save_all=True, append_images=frames[1:])
    paths, _ = convert(tmp_path / "a.gif", tmp_path, "png")
    assert [path.name for path in paths] == ["a.png"]
    with Image.open(paths[0]) as image:
        assert image.convert("RGB").getpixel((5, 5)) == (255, 0, 0)


def test_photo_orientation_and_resolution_are_kept(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (40, 20), "red").save(tmp_path / "a.jpg", exif=exif, dpi=(200, 200))
    paths, _ = convert(tmp_path / "a.jpg", tmp_path, "png")
    with Image.open(paths[0]) as image:
        assert image.size == (20, 40) and round(image.info["dpi"][0]) == 200


@pytest.mark.parametrize("mode,colour", [("CMYK", (0, 255, 255, 0)), ("I;16", 40000), ("LA", (128, 255)), ("1", 1)])
def test_unusual_colour_modes_convert(tmp_path, mode, colour):
    source = tmp_path / "a.tif"
    Image.new(mode, (20, 20), colour).save(source)
    for target in ("jpg", "png", "bmp"):
        paths, _ = convert(source, tmp_path, target)
        with Image.open(paths[0]) as image:
            if mode == "I;16" and target == "png":
                assert image.getpixel((5, 5)) == 40000
                continue
            value = image.convert("RGB").getpixel((5, 5))
            assert mode != "I;16" or 140 < value[0] < 170
