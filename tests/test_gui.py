import zipfile

from PIL import Image
from PySide6.QtCore import QEventLoop, QTimer
from pypdf import PdfReader, PdfWriter

from doculoom import engine
from doculoom.ui import file_list, resources
from doculoom.ui.file_list import LEVEL, NAME, PAGES_COLUMN, STATUS, FileList
from doculoom.ui.main_window import MergePage
from doculoom.ui.progress_dialog import RESULT_PAGE


def make_pdf(path, pages, password=None):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(100, 100)
    if password:
        writer.encrypt(password)
    writer.write(path)


def make_docx(path):
    """A file that has the parts of a Word document and nothing else."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", "<x/>")
    return path


def wait_until(condition, timeout=60000):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(30)
    timer.timeout.connect(lambda: loop.quit() if condition() else None)
    timer.start()
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    timer.stop()
    assert condition()


def row(files, index):
    return files.tree.topLevelItem(index)


def test_rows_appear_at_once_then_are_checked(tmp_path):
    pdf = tmp_path / "a.pdf"
    make_pdf(pdf, 3)
    locked = tmp_path / "locked.pdf"
    make_pdf(locked, 1, password="secret")
    png = tmp_path / "b.png"
    Image.new("RGB", (80, 60), "red").save(png)
    doc = make_docx(tmp_path / "c.docx")
    bad = tmp_path / "d.zip"
    bad.write_bytes(b"x")

    files = FileList()
    files.add_files([str(p) for p in (pdf, locked, png, doc, bad)])
    assert files.count() == 5
    assert files.pending() == 5
    assert row(files, 0).text(STATUS) == "Checking…"
    wait_until(lambda: files.pending() == 0)

    assert [row(files, i).text(STATUS) for i in range(5)] == [
        "Ready", "Password needed", "Ready", "Converted on merge", "Unsupported file type",
    ]
    assert [row(files, i).text(PAGES_COLUMN) for i in range(5)] == ["All pages", "–", "1", "All pages", "–"]
    assert row(files, 4).data(NAME, LEVEL) == "error"


def test_page_range_editing(tmp_path):
    pdf = tmp_path / "a.pdf"
    make_pdf(pdf, 5)
    files = FileList()
    files.add_files([str(pdf)])
    wait_until(lambda: files.pending() == 0)
    item = row(files, 0)

    files._commit_range(item, "1-3,5")
    assert item.text(PAGES_COLUMN) == "1-3, 5"
    assert item.text(STATUS) == "Ready"
    files._commit_range(item, "9")
    assert "outside" in item.text(STATUS)
    assert item.data(NAME, LEVEL) == "error"
    files._commit_range(item, "")
    assert item.text(PAGES_COLUMN) == "All pages"
    assert "5 pages" in item.toolTip(PAGES_COLUMN)
    assert files.sources()[0].pages == ""


def test_reorder_remove_and_cancel(tmp_path):
    paths = []
    for name in "abc":
        path = tmp_path / f"{name}.pdf"
        make_pdf(path, 1)
        paths.append(str(path))
    files = FileList()
    files.add_files(paths)
    row(files, 1).setSelected(True)
    files.move_selected(-1)
    assert row(files, 0).text(NAME) == "b.pdf"
    files.remove_selected()
    assert files.count() == 2
    files.clear()
    assert files.count() == 0
    assert files.pending() == 0


def test_merge_page_gates_merge_until_checked(tmp_path):
    pdf = tmp_path / "a.pdf"
    make_pdf(pdf, 1)
    page = MergePage()
    assert not page.action_button.isEnabled()
    page.files.add_files([str(pdf)])
    assert not page.action_button.isEnabled()
    assert "Checking" in page.note.text()
    wait_until(lambda: page.files.pending() == 0)
    assert page.action_button.isEnabled()


def run_dialog(dialog):
    dialog.start()
    wait_until(lambda: dialog.pages.currentIndex() == RESULT_PAGE)


def add_and_wait(page, paths):
    page.files.ask_repair = lambda parent, names: [False] * len(names)
    page.files.add_files([str(p) for p in paths])
    wait_until(lambda: page.files.pending() == 0)


def test_progress_dialog_merges_and_shows_result(tmp_path):
    pdf = tmp_path / "a.pdf"
    make_pdf(pdf, 3)
    png = tmp_path / "b.png"
    Image.new("RGB", (80, 60), "red").save(png)
    bad = tmp_path / "d.zip"
    bad.write_bytes(b"x")
    out = tmp_path / "out.pdf"

    page = MergePage()
    add_and_wait(page, [pdf, png, bad])
    dialog = page.merge_dialog(out, None)
    run_dialog(dialog)

    assert dialog.title.text() == "Merge complete"
    assert "4 pages" in dialog.message.text()
    assert "d.zip" in dialog.details.toPlainText()
    assert len(PdfReader(out).pages) == 4


def test_progress_dialog_reports_failure(tmp_path):
    pdf = tmp_path / "a.pdf"
    make_pdf(pdf, 1)
    page = MergePage()
    add_and_wait(page, [pdf])
    pdf.write_bytes(b"gone")
    dialog = page.merge_dialog(tmp_path / "out.pdf", None)
    run_dialog(dialog)
    assert dialog.title.text() == "Merge failed"
    assert not dialog.open_button.isVisibleTo(dialog)


def test_every_icon_is_bundled():
    assert [key for key in resources.ICON_FILES if resources.file_icon(key).isNull()] == []


def test_status_colours_exist_for_every_level():
    for level in ("ok", "warn", "error"):
        assert level in file_list.palette.STATUS_COLOURS
