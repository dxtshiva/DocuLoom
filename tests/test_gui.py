from PIL import Image
from PySide6.QtCore import QEventLoop, QTimer
from pypdf import PdfReader, PdfWriter

from doculoom import gui


def make_pdf(path, pages):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(100, 100)
    writer.write(path)


def wait_until(condition, timeout=60000):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(50)
    timer.timeout.connect(lambda: loop.quit() if condition() else None)
    timer.start()
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    timer.stop()


def test_add_reorder_and_merge(tmp_path):
    pdf = tmp_path / "a.pdf"
    make_pdf(pdf, 3)
    png = tmp_path / "b.png"
    Image.new("RGB", (80, 60), "red").save(png)
    txt = tmp_path / "c.txt"
    txt.write_text("hello")
    bad = tmp_path / "d.zip"
    bad.write_bytes(b"x")

    page = gui.MergePage()
    results = []
    page.show_result = results.append
    page.add_files([str(p) for p in (pdf, png, txt, bad)])
    tree = page.tree
    assert tree.topLevelItemCount() == 4
    assert tree.topLevelItem(0).text(2) == "3"
    assert tree.topLevelItem(3).text(4) == "Unsupported file type"

    tree.topLevelItem(0).setText(3, "9")
    assert "outside" in tree.topLevelItem(0).text(4)
    tree.topLevelItem(0).setText(3, "1-2")
    assert tree.topLevelItem(0).text(4) == "Ready"

    tree.topLevelItem(1).setSelected(True)
    page.move_selected(-1)
    assert tree.topLevelItem(0).text(0) == "b.png"

    out = tmp_path / "out.pdf"
    page.merge_to(out)
    wait_until(lambda: bool(results))
    assert len(results) == 1
    assert [name for name, _ in results[0]] == ["d.zip"]
    assert len(PdfReader(out).pages) == 1 + 2 + 1
    assert page.content.isEnabled()
