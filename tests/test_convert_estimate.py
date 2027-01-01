"""The time shown before a PDF to Word conversion, and going on with a stopped one."""
import pytest

from doculoom import engine
from doculoom.engine import unfinished
from doculoom.ui import prompts
from doculoom.ui.convert_page import SCAN_SECONDS, ConvertPage, time_text
from test_chosen_recognition import five_pages
from test_gui import add_and_wait, row, run_dialog, wait_until
from test_unfinished import read, scan_of  # noqa: F401


class Store(dict):
    def value(self, key, default):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


@pytest.fixture
def page():
    page = ConvertPage()
    page.store = Store({SCAN_SECONDS: 20.0})
    page.format.setCurrentIndex(page.format.findData("docx"))
    yield page
    page.counter.cancel_all()
    page.counter.wait(5000)


@pytest.mark.parametrize("seconds, text", [
    (0.5, "less than a minute"), (60, "about 1 minute"), (61, "about 2 minutes"), (3600, "about 1 hour"), (5000, "about 1 hour 24 minutes"),
])
def test_time_in_words(seconds, text):
    assert time_text(seconds) == text


def settled(page):
    wait_until(lambda: page.pages_to_scan() is not None)
    return page.note.text()


def test_the_time_is_shown_before_the_conversion_starts(tmp_path, page):
    add_and_wait(page, [scan_of(tmp_path / "scan.pdf", 6), five_pages(tmp_path)])
    assert settled(page).endswith("6 pages to scan, about 2 minutes")
    page.files._commit_range(row(page.files, 0), "1-3")
    assert settled(page).endswith("3 pages to scan, about 1 minute")
    page.ocr_pages.setText("2")
    assert settled(page).endswith("4 pages to scan, about 2 minutes")
    page.force_ocr.setChecked(True)
    assert "8 pages to scan" in settled(page)


def test_no_time_is_shown_without_pages_to_scan_or_for_other_formats(tmp_path, page):
    add_and_wait(page, [five_pages(tmp_path)])
    assert settled(page) == "1 of 1 file ready"
    page.force_ocr.setChecked(True)
    page.format.setCurrentIndex(page.format.findData("png"))
    page.refresh_state()
    assert page.note.text() == "1 of 1 file ready"


@pytest.mark.parametrize("answer, goes_on, left", [(True, True, [1, 2]), (False, True, []), (None, False, [1, 2])])
def test_a_stopped_conversion_is_asked_about(tmp_path, page, monkeypatch, answer, goes_on, left):
    pdf = scan_of(tmp_path / "scan.pdf", 4)
    kept = unfinished.kept_pages(engine.Source(pdf), page.options())
    for number in (1, 2):
        kept.save(number, None)
    asked = []
    monkeypatch.setattr(prompts, "ask_continue", lambda parent, files: asked.append(files) or answer)
    add_and_wait(page, [pdf])
    assert page.confirm() is goes_on and asked == [[("scan.pdf", 2)]]
    assert kept.numbers() == left


def test_nothing_is_asked_when_nothing_was_stopped(tmp_path, page, monkeypatch):
    monkeypatch.setattr(prompts, "ask_continue", lambda *parts: pytest.fail("asked"))
    add_and_wait(page, [scan_of(tmp_path / "scan.pdf", 2)])
    assert page.confirm()


@pytest.mark.parametrize("already_read, learnt", [(0, True), (2, False)])
def test_the_speed_is_learnt_only_from_whole_conversions(tmp_path, page, monkeypatch, read, already_read, learnt):  # noqa: F811
    pdf = scan_of(tmp_path / "scan.pdf", 4)
    for number in range(already_read):
        unfinished.kept_pages(engine.Source(pdf), page.options()).save(number + 1, None)
    monkeypatch.setattr(prompts, "ask_continue", lambda parent, files: True)
    add_and_wait(page, [pdf])
    settled(page)
    (tmp_path / "out").mkdir()
    assert page.confirm()
    run_dialog(page.convert_dialog(tmp_path / "out"))
    assert (page.store[SCAN_SECONDS] != 20.0) is learnt and len(read) == 4 - already_read
