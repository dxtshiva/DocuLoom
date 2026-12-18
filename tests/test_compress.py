import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject, TextStringObject

from doculoom import engine
from doculoom.engine import compress, ghostscript, protect
from doculoom.ui import workers
from doculoom.ui import prompts
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.file_list import LEVEL, NAME, FileList
from doculoom.ui.merge_page import MergePage
from doculoom.ui.progress_dialog import RESULT_PAGE
from test_gui import add_and_wait, make_pdf, row, run_dialog, wait_until


def photo(size=(1600, 1200)):
    return Image.merge("RGB", [Image.effect_noise(size, sigma) for sigma in (60, 70, 80)])


def scan_pdf(path, pages=2):
    frames = [photo((1240, 1754)) for _ in range(pages)]
    frames[0].save(path, "PDF", resolution=150, quality=95, save_all=True, append_images=frames[1:])
    return path


def form_pdf(path, signed=False):
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    field = DictionaryObject({NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject("name")})
    acro = DictionaryObject({NameObject("/Fields"): ArrayObject([writer._add_object(field)])})
    if signed:
        acro[NameObject("/SigFlags")] = NumberObject(3)
    writer.root_object[NameObject("/AcroForm")] = acro
    writer.write(path)
    return path


def damaged(path, source):
    data = source.read_bytes()
    path.write_bytes(data[: data.rfind(b"xref")])
    return path


def test_levels():
    assert compress.LEVELS == {"Light": (300, 90), "Balanced": (150, 75), "Strong": (120, 65)}


def test_target_steps_only_go_stronger():
    assert compress.steps(150, 75, False) == [(150, 75)]
    assert compress.steps(150, 75, True) == [(150, 75), (100, 60), (85, 48), (72, 35)]
    assert compress.steps(60, 20, True) == [(60, 20)]


def test_reserve_path(tmp_path):
    first = tmp_path / "a_compressed.pdf"
    assert protect.reserve_path(first) == first
    assert first.exists()
    assert protect.reserve_path(first).name == "a_compressed (2).pdf"


def test_compress_pdf_reports_pages_and_shrinks(tmp_path):
    source = scan_pdf(tmp_path / "50% scan.pdf")
    pages = []
    result = engine.compress_file(
        engine.Source(source), tmp_path, engine.Compression(100, 60), tmp_path, pages.append
    )
    assert result.status == "saved"
    assert result.destination.name == "50% scan_compressed.pdf"
    assert result.size < result.original_size
    assert pages == [1, 2]
    assert len(PdfReader(result.destination).pages) == 2
    assert source.exists()


def test_stronger_level_gives_smaller_file(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 1)
    sizes = []
    for name, (dpi, quality) in compress.LEVELS.items():
        work = tmp_path / name
        work.mkdir()
        sizes.append(compress.compress_pdf(source, work, engine.Compression(dpi, quality)).stat().st_size)
    assert sizes[0] > sizes[1] > sizes[2]


def test_unreachable_target_is_reported_and_staged(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 1)
    result = engine.compress_file(
        engine.Source(source), tmp_path, engine.Compression(150, 75, target_bytes=1000), tmp_path
    )
    assert result.status == "missed"
    assert result.staged.exists() and not result.destination.exists()
    engine.keep(result)
    assert result.status == "saved" and result.destination.exists()


def test_no_gain_saves_nothing(tmp_path):
    source = tmp_path / "a.pdf"
    make_pdf(source, 1)
    out = tmp_path / "out"
    out.mkdir()
    result = engine.compress_file(engine.Source(source), out, engine.Compression(150, 75), tmp_path)
    assert result.status == "unchanged"
    assert list(out.iterdir()) == []


def test_images_keep_format_or_become_pdf(tmp_path):
    source = tmp_path / "photo.jpg"
    photo((3000, 2000)).save(source, quality=95)
    kept = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(150, 75), tmp_path)
    assert kept.destination.suffix == ".jpg"
    with Image.open(kept.destination) as img:
        assert img.size == (1754, 1169)
    as_pdf = engine.compress_file(
        engine.Source(source), tmp_path, engine.Compression(150, 75, image_output="pdf"), tmp_path
    )
    assert as_pdf.destination.suffix == ".pdf"
    assert len(PdfReader(as_pdf.destination).pages) == 1


def test_animated_gif_is_left_alone(tmp_path):
    source = tmp_path / "a.gif"
    frames = [Image.new("P", (20, 20), i) for i in range(3)]
    frames[0].save(source, save_all=True, append_images=frames[1:])
    result = engine.compress_file(engine.Source(source), tmp_path, engine.Compression(150, 75), tmp_path)
    assert result.status == "unchanged"


def test_cancel_stops_ghostscript(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 3)
    with pytest.raises(engine.Cancelled):
        compress.compress_pdf(source, tmp_path, engine.Compression(150, 75), cancelled=lambda: True)


def test_repair_damaged_pdf(tmp_path):
    good = scan_pdf(tmp_path / "good.pdf")
    bad = damaged(tmp_path / "bad.pdf", good)
    with pytest.raises(Exception):
        engine.inspect(bad)
    fixed = tmp_path / "fixed.pdf"
    engine.repair_pdf(bad, fixed)
    assert engine.inspect(fixed) == 2


def test_features(tmp_path):
    assert engine.pdf_features(form_pdf(tmp_path / "form.pdf")) == {"form"}
    assert engine.pdf_features(form_pdf(tmp_path / "signed.pdf", signed=True)) == {"form", "signed"}
    plain = tmp_path / "plain.pdf"
    make_pdf(plain, 1)
    assert engine.pdf_features(plain) == set()


def test_rows_mark_signed_and_forms(tmp_path):
    files = FileList()
    files.add_files([str(form_pdf(tmp_path / "form.pdf")), str(form_pdf(tmp_path / "s.pdf", signed=True))])
    wait_until(lambda: files.pending() == 0)
    status = files.column("status")
    assert row(files, 0).text(status) == "Fillable form"
    assert row(files, 1).text(status) == "Signed form"
    assert files.risks() == (["s.pdf"], [])


def test_repair_is_offered_once_and_used(tmp_path):
    bad = damaged(tmp_path / "bad.pdf", scan_pdf(tmp_path / "good.pdf"))
    garbage = tmp_path / "garbage.pdf"
    garbage.write_bytes(b"not a pdf")
    asked = []
    files = FileList()
    files.ask_repair = lambda parent, names: asked.append(names) or [True] * len(names)
    files.add_files([str(bad), str(garbage)])
    status = files.column("status")
    wait_until(lambda: row(files, 0).text(status) == "Repaired")
    assert asked == [["bad.pdf"]]
    assert row(files, 1).text(status) == "Unreadable file"
    source = files.sources()[0]
    assert source.origin == bad and source.path != bad
    out = tmp_path / "out.pdf"
    engine.merge(files.sources(), out)
    assert [item.title for item in PdfReader(out).outline] == ["bad"]


def test_declined_repair_leaves_the_file_out(tmp_path):
    bad = damaged(tmp_path / "bad.pdf", scan_pdf(tmp_path / "good.pdf"))
    files = FileList()
    files.ask_repair = lambda parent, names: [False] * len(names)
    files.add_files([str(bad)])
    wait_until(lambda: files.pending() == 0)
    wait_until(lambda: row(files, 0).data(NAME, LEVEL) == "warn")
    assert row(files, 0).text(files.column("status")) == "Needs repair"
    assert files.sources() == []
    assert files.unusable() == [("bad.pdf", "Needs repair")]


def test_compress_page_saves_copies_and_updates_rows(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 1)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    add_and_wait(page, [source])
    dialog = page.compress_dialog(out)
    run_dialog(dialog)
    assert dialog.title.text() == "Compression complete"
    assert (out / "a_compressed.pdf").exists()
    assert row(page.files, 0).text(page.files.column("status")) == "Saved"
    assert row(page.files, 0).text(page.files.column("compressed")) != "–"


@pytest.mark.parametrize("keep", [True, False])
def test_compress_page_asks_about_a_missed_target(tmp_path, monkeypatch, keep):
    source = scan_pdf(tmp_path / "a.pdf", 8)
    out = tmp_path / "out"
    out.mkdir()
    asked = []
    monkeypatch.setattr(prompts, "ask_keep", lambda *args: asked.append(args) or keep)
    page = CompressPage()
    page.compression.target.setValue(0.1)
    add_and_wait(page, [source])
    run_dialog(page.compress_dialog(out))
    assert len(asked) == 1
    assert (out / "a_compressed.pdf").exists() is keep


def test_merge_can_compress_the_result(tmp_path):
    source = scan_pdf(tmp_path / "a.pdf", 2)
    out = tmp_path / "out.pdf"
    page = MergePage()
    add_and_wait(page, [source])
    assert page.settings.compression.settings() is None
    page.settings.compression.level.setCurrentText("Strong")
    dialog = page.merge_dialog(out, page.settings.compression.settings())
    run_dialog(dialog)
    assert "Compressed from" in dialog.message.text()
    assert out.stat().st_size < source.stat().st_size
    assert [item.title for item in PdfReader(out).outline] == ["a"]


def test_compression_card_levels():
    page = CompressPage()
    card = page.compression
    assert card.settings().dpi == 150 and card.settings().quality == 75
    assert not card.dpi.isEnabled()
    card.level.setCurrentText("Custom")
    assert (card.dpi.value(), card.quality.value()) == (150, 65)
    card.dpi.setValue(200)
    card.level.setCurrentText("Light")
    card.level.setCurrentText("Custom")
    assert card.dpi.value() == 200
    card.target.setValue(2)
    assert card.settings().target_bytes == 2_000_000


def test_missing_file_does_not_stop_the_batch(tmp_path):
    first = scan_pdf(tmp_path / "a.pdf", 1)
    second = scan_pdf(tmp_path / "b.pdf", 1)
    out = tmp_path / "out"
    out.mkdir()
    page = CompressPage()
    add_and_wait(page, [first, second])
    first.unlink()
    dialog = page.compress_dialog(out)
    run_dialog(dialog)
    assert dialog.title.text() == "Compression complete"
    assert "a.pdf: File not found" in dialog.details.toPlainText()
    assert (out / "b_compressed.pdf").exists()


def cut(path, source, fraction):
    data = source.read_bytes()
    path.write_bytes(data[: int(len(data) * fraction)])
    return path


def repaired(tmp_path, bad):
    return workers.repair_file(bad, tmp_path / "fixed.pdf", lambda: False)


def test_repair_reports_missing_pages(tmp_path):
    result = repaired(tmp_path, cut(tmp_path / "bad.pdf", scan_pdf(tmp_path / "good.pdf", 4), 0.6))
    assert (result.message, result.pages, result.usable) == ("Partly repaired", 2, True)


@pytest.mark.parametrize("content", [b"%PDF-1.4\njunk", None])
def test_repair_fails_when_no_page_is_recovered(tmp_path, content):
    bad = tmp_path / "bad.pdf"
    if content:
        bad.write_bytes(content)
    else:
        cut(bad, scan_pdf(tmp_path / "good.pdf", 4), 0.1)
    result = repaired(tmp_path, bad)
    assert (result.message, result.usable, result.repaired) == ("Could not be repaired", False, None)


def test_repair_marks_output_without_ink(tmp_path):
    blank = tmp_path / "blank.pdf"
    make_pdf(blank, 2)
    result = repaired(tmp_path, damaged(tmp_path / "bad.pdf", blank))
    assert (result.message, result.pages, result.usable) == ("Looks blank", 2, True)


def test_page_range_keeps_the_repair_status(tmp_path):
    bad = cut(tmp_path / "bad.pdf", scan_pdf(tmp_path / "good.pdf", 4), 0.6)
    files = FileList()
    files.ask_repair = lambda parent, names: [True] * len(names)
    files.add_files([str(bad)])
    status = files.column("status")
    wait_until(lambda: row(files, 0).text(status) == "Partly repaired")
    files.tree.range_committed.emit(row(files, 0), "9")
    assert row(files, 0).data(NAME, LEVEL) == "error"
    files.tree.range_committed.emit(row(files, 0), "1")
    assert row(files, 0).text(status) == "Partly repaired"


def broken_content(path):
    """A PDF that opens but has a page whose content cannot be decoded."""
    writer = PdfWriter()
    for index in range(2):
        page = writer.add_blank_page(200, 200)
        stream = StreamObject()
        stream._data = b"0 0 100 100 re f" if index == 0 else b"not compressed data"
        if index:
            stream[NameObject("/Filter")] = NameObject("/FlateDecode")
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    return path


def test_damaged_file_that_opens_is_flagged(tmp_path):
    bad = broken_content(tmp_path / "bad.pdf")
    assert engine.inspect(bad) == 2
    result = workers.check_file(bad)
    assert (result.message, result.usable, result.repairable) == ("Damaged", True, True)
    healthy = scan_pdf(tmp_path / "good.pdf", 1)
    assert workers.check_file(healthy).message == "Ready"


def test_declined_repair_keeps_a_damaged_file_usable(tmp_path):
    bad = broken_content(tmp_path / "bad.pdf")
    asked = []
    files = FileList()
    files.ask_repair = lambda parent, names: asked.append(names) or [False]
    files.add_files([str(bad)])
    wait_until(lambda: asked)
    assert asked == [["bad.pdf"]]
    assert row(files, 0).text(files.column("status")) == "Damaged"
    assert [source.path for source in files.sources()] == [bad]


def test_failed_repair_keeps_a_damaged_file_usable(tmp_path, monkeypatch):
    def fail(*args):
        raise engine.ConversionError("Could not be repaired")

    monkeypatch.setattr(engine, "repair_pdf", fail)
    bad = broken_content(tmp_path / "bad.pdf")
    files = FileList()
    files.ask_repair = lambda parent, names: [True]
    files.add_files([str(bad)])
    status = files.column("status")
    wait_until(lambda: row(files, 0).text(status) == "Repair failed")
    assert [source.path for source in files.sources()] == [bad]


@pytest.mark.parametrize("lines,damaged_file", [
    (["The following errors were encountered at least once while processing this file:\n",
      "\tcircular reference to indirect object\n",
      "   **** This file had errors that were repaired or ignored.\n"], False),
    (["The following warnings were encountered at least once while processing this file:\n",
      "\tA CMap has too many code maps.\n",
      "   **** This file had errors that were repaired or ignored.\n"], False),
    (["The following errors were encountered at least once while processing this file:\n",
      "\txref table was repaired\n"], True),
    (["The following warnings were encountered at least once while processing this file:\n",
      "\trecoverable image error\n"], True),
])
def test_which_ghostscript_reports_count_as_damage(lines, damaged_file):
    reading = ghostscript.Reading()
    for line in lines:
        reading(line)
    assert reading.damaged() is damaged_file
