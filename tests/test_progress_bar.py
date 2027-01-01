import pytest
from PIL import Image
from test_compress import scan_pdf
from test_gui import add_and_wait, make_pdf, run_dialog

from doculoom import engine
from doculoom.engine import compress
from doculoom.ui import prompts, workers
from doculoom.ui.compress_page import CompressPage
from doculoom.ui.main_window import MergePage


@pytest.fixture(autouse=True)
def every_report(monkeypatch):
    """Show every report of a job, however quickly they follow each other."""
    monkeypatch.setattr(workers, "PROGRESS_INTERVAL", 0)
    monkeypatch.setattr(prompts, "ask_keep", lambda *args: True)


def watched(dialog):
    """Run the popup and return its headings in order and the share of the bar at each move."""
    headings, shares = [], []
    show = dialog.stage.setText
    dialog.stage.setText = lambda text: (headings.append(text), show(text))
    dialog.bar.valueChanged.connect(lambda value: shares.append(value / max(dialog.bar.maximum(), 1)))
    run_dialog(dialog)
    return list(dict.fromkeys(headings)), shares


def merged(tmp_path, files, compression=None):
    page = MergePage()
    add_and_wait(page, files)
    return watched(page.merge_dialog(tmp_path / "out.pdf", compression))


def assert_filled_once(shares):
    assert shares == sorted(shares)
    assert shares[0] < 0.1 and shares[-1] >= 0.9


def test_merge_fills_the_bar_once(tmp_path):
    make_pdf(tmp_path / "a.pdf", 20)
    make_pdf(tmp_path / "b.pdf", 20)
    headings, shares = merged(tmp_path, [tmp_path / "a.pdf", tmp_path / "b.pdf"])
    assert_filled_once(shares)
    assert headings == ["Reading files", "Merging pages", "Saving"]


def test_merge_with_compression_fills_the_bar_once(tmp_path):
    headings, shares = merged(tmp_path, [scan_pdf(tmp_path / "a.pdf", 3)], engine.Compression(150, 75))
    assert_filled_once(shares)
    assert headings == ["Reading files", "Merging pages", "Saving", "Compressing"]


def test_merge_with_a_target_size_fills_the_bar_once_and_counts_the_attempts(tmp_path):
    headings, shares = merged(tmp_path, [scan_pdf(tmp_path / "a.pdf", 3)], engine.Compression(100, 60, target_bytes=1000))
    assert_filled_once(shares)
    assert headings[-3:] == [f"Compressing, attempt {number}" for number in (1, 2, 3)]


def test_only_files_that_are_converted_are_called_converting(tmp_path):
    make_pdf(tmp_path / "a.pdf", 1)
    Image.new("RGB", (80, 60), "red").save(tmp_path / "b.png")
    headings, _ = merged(tmp_path, [tmp_path / "a.pdf", tmp_path / "b.png"])
    assert headings[:2] == ["Reading files", "Converting files"]


def test_the_percentage_matches_the_bar(tmp_path):
    make_pdf(tmp_path / "a.pdf", 2)
    page = MergePage()
    add_and_wait(page, [tmp_path / "a.pdf"])
    dialog = page.merge_dialog(tmp_path / "out.pdf", None)
    dialog._on_progress("copy", 1, 2, "a.pdf")
    percent = dialog.bar.value() * 100 // dialog.bar.maximum()
    assert dialog.counter.text() == f"{percent}% – page 1 of 2"
    dialog.worker.cleanup()


def test_compress_counts_the_attempts_of_each_file(tmp_path):
    page = CompressPage()
    add_and_wait(page, [scan_pdf(tmp_path / "a.pdf", 2), scan_pdf(tmp_path / "b.pdf", 2)])
    page.compression.level.setCurrentText("Custom")
    page.compression.dpi.setValue(85)
    page.compression.quality.setValue(48)
    page.compression.target.setValue(0.1)
    headings, _ = watched(page.compress_dialog(tmp_path))
    assert [heading for heading in headings if "attempt" in heading] == [
        f"Compressing file {file} of 2, attempt {attempt}" for file in (1, 2) for attempt in (1, 2)]


@pytest.mark.parametrize("name", ["a.pdf", "a.jpg", "a.pptx"])
def test_attempts_are_reported_for_every_kind_of_file(tmp_path, name):
    from test_office_compress import jpeg_bytes, package
    source = tmp_path / name
    if name == "a.pdf":
        scan_pdf(source, 1)
    elif name == "a.jpg":
        Image.effect_noise((900, 900), 60).save(source, quality=95)
    else:
        package(source, {"image1.jpeg": jpeg_bytes(Image.effect_noise((900, 900), 60))})
    attempts = []
    settings = engine.Compression(100, 60, target_bytes=10)
    engine.compress_file(engine.Source(source), tmp_path / "out", settings, tmp_path,
                         on_attempt=lambda number, most: attempts.append((number, most)))
    assert attempts == [(1, 3), (2, 3), (3, 3)]


def test_attempts_are_not_reported_without_a_target_size(tmp_path):
    attempts = []
    compress.compress_pdf(scan_pdf(tmp_path / "a.pdf", 1), tmp_path, engine.Compression(100, 60),
                          on_attempt=lambda *args: attempts.append(args))
    assert attempts == []
