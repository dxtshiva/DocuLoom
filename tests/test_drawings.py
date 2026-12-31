"""Charts, stamps, signatures, and other drawings on a scanned page."""
from datetime import datetime

import cv2
import numpy as np
import pytest
from docx import Document
from PIL import Image, ImageDraw

from doculoom.engine import drawings, grid, ocr, report, scan, word
from doculoom.engine.report import PageReading
from test_pdf_ocr import scanned_pdf
from test_scanned_tables import COLUMNS, ROWS, Watcher, questionnaire

PAGE = (2480, 3508)


def blank(shade=255):
    page = Image.new("L", PAGE, shade)
    return page, ImageDraw.Draw(page)


def line(text, box, confidence=95, filled=0.9):
    """Return a line of text whose words share its box evenly, each filling this much of its share."""
    words, step = text.split(), (box[2] - box[0]) / len(text.split())
    return ocr.Line(text, box, confidence, 1, [
        (word, (round(box[0] + step * i), box[1], round(box[0] + step * (i + filled)), box[3])) for i, word in enumerate(words)])


def found(page, lines=(), tables=()):
    return drawings.find(np.asarray(page), list(lines), list(tables), 300)


def close(box, wanted, by=15):
    return all(abs(a - b) <= by for a, b in zip(box, wanted))


def bars(draw, left=700, bottom=1400, heights=(300, 480, 220, 600), step=300, wide=160):
    for i, height in enumerate(heights):
        draw.rectangle((left + i * step, bottom - height, left + i * step + wide, bottom), fill=110, outline=40, width=3)
    return left, bottom - max(heights), left + (len(heights) - 1) * step + wide, bottom


def signature(draw, left=1500, top=2600):
    points = [(left + i * 40, top + (100 if i % 2 else 0)) for i in range(13)]
    draw.line(points, fill=40, width=7)
    return left, top, left + 480, top + 100


def test_bars_that_stand_apart_are_one_drawing():
    page, draw = blank()
    box = bars(draw)
    (kept,), left_out = found(page)
    assert close(kept, box) and not left_out


def test_axes_and_labels_belong_to_their_chart():
    page, draw = blank()
    bars(draw)
    draw.line((640, 700, 640, 1405), fill=40, width=4)
    draw.line((640, 1405, 1800, 1405), fill=40, width=4)
    labels = [line("100", (540, 790, 610, 820)), line("2015 2016 2017 2018", (720, 1425, 1740, 1455), filled=0.4),
              line("Sales by year", (1000, 650, 1300, 685))]
    for label in labels:
        for _, box in label.words:
            draw.rectangle(box, fill=60)
    (kept,), _ = found(page, labels)
    assert close(kept, (540, 650, 1800, 1455), 25)


@pytest.mark.parametrize("shade", [255, 200])
def test_a_stamp_and_a_signature_are_kept_but_a_tick_and_a_rule_are_not(shade):
    page, draw = blank(shade)
    draw.ellipse((400, 2500, 800, 2900), outline=90, width=8)
    signed = signature(draw)
    draw.line([(300, 2200), (330, 2240), (380, 2160)], fill=30, width=7)
    draw.line((300, 2000, 2200, 2000), fill=30, width=4)
    kept, _ = found(page)
    assert len(kept) == 2
    assert close(kept[0], (400, 2500, 800, 2900)) and close(kept[1], signed)


@pytest.mark.parametrize("text, confidence", [("NV NV", 51), ("aA", 57), ("yA Vg Vd", 33)])
def test_a_signature_read_as_letters_is_still_kept(text, confidence):
    page, draw = blank()
    lines = [line("some words of a paragraph that was read", (300, 400 + i * 80, 1400, 456 + i * 80)) for i in range(6)]
    for item in lines:
        draw.rectangle(item.box, fill=40)
    signed = signature(draw)
    (kept,), _ = found(page, [*lines, line(text, signed, confidence)])
    assert close(kept, signed)


def test_a_signature_in_the_box_of_a_badly_formed_line_is_still_kept():
    page, draw = blank()
    lines = [line("some words of a paragraph that was read", (300, 400 + i * 80, 1400, 456 + i * 80)) for i in range(6)]
    for item in lines:
        draw.rectangle(item.box, fill=40)
    signed = signature(draw)
    lines[0].box = (300, 400, 2100, 2800)
    lines[0].words.append(("word", (300, 400, 2100, 2800)))
    (kept,), _ = found(page, lines)
    assert close(kept, signed)


def test_a_low_signature_is_kept_but_a_low_line_of_unread_letters_is_not():
    page, draw = blank()
    draw.line([(1500 + i * 40, 2600 + (56 if i % 2 else 0)) for i in range(13)], fill=40, width=6)
    for i in range(16):
        draw.rectangle((300 + i * 40, 1000, 330 + i * 40, 1060), fill=40)
    (kept,), _ = found(page)
    assert close(kept, (1500, 2600, 1980, 2656))


def test_a_diagram_is_whole_when_its_words_are_read_as_one_line():
    page, draw = blank()
    for left in (400, 1050, 1700):
        draw.rounded_rectangle((left, 600, left + 450, 800), 18, outline=40, width=4)
    for left in (850, 1500):
        draw.line((left, 700, left + 200, 700), fill=40, width=4)
    words = ocr.Line("start then stop", (560, 680, 1990, 720), 95, 1, [
        ("start", (560, 680, 690, 720)), ("then", (1210, 680, 1340, 720)), ("stop", (1860, 680, 1990, 720))])
    for _, box in words.words:
        draw.rectangle(box, fill=60)
    (kept,), _ = found(page, [words])
    assert close(kept, (400, 600, 2150, 800))


def test_a_tick_beside_a_stamp_is_not_part_of_it():
    page, draw = blank()
    draw.ellipse((700, 2500, 1100, 2900), outline=90, width=8)
    draw.line([(420, 2540), (450, 2580), (530, 2500)], fill=30, width=7)
    (kept,), _ = found(page)
    assert close(kept, (700, 2500, 1100, 2900))


def test_lines_of_text_are_not_drawings():
    page, draw = blank()
    lines = []
    for i in range(12):
        lines.append(line("some words of a paragraph that was read", (300, 400 + i * 60, 2200, 440 + i * 60)))
        for _, box in lines[-1].words:
            draw.rectangle(box, fill=40)
    assert found(page, lines) == ([], [])


def test_a_heading_read_without_its_words_is_not_a_drawing():
    page, draw = blank()
    heading = ocr.Line("A heading over the text", (300, 400, 1500, 485), 96, 1)
    for i in range(5):
        draw.rectangle((300 + i * 240, 400, 520 + i * 240, 485), fill=40)
    lines = [line("some words of a paragraph that was read", (300, 600 + i * 60, 2200, 635 + i * 60)) for i in range(4)]
    assert found(page, [heading, *lines]) == ([], [])


def test_a_paragraph_beside_a_drawing_stays_out_of_it():
    page, draw = blank()
    draw.ellipse((300, 500, 900, 1100), outline=40, width=8)
    lines = [line("words of a paragraph beside it", (960, 520 + i * 60, 2200, 560 + i * 60)) for i in range(8)]
    for item in lines:
        draw.rectangle(item.box, fill=40)
    (kept,), _ = found(page, lines)
    assert close(kept, (300, 500, 900, 1100))


def test_soft_shadow_and_the_edge_of_the_paper_are_not_drawings():
    grey = np.full(PAGE[::-1], 235, np.float32)
    x, y = np.meshgrid(np.arange(PAGE[0]), np.arange(PAGE[1]))
    grey -= 120 * np.exp(-(((x - 1500) / 500) ** 2 + ((y - 1800) / 700) ** 2))
    grey[:, :60] = 90
    grey[3440:] = 90
    assert found(Image.fromarray(grey.astype(np.uint8))) == ([], [])


def test_a_page_enlarged_less_than_its_paper_keeps_small_drawings():
    page, draw = blank()
    signature(draw)
    small = page.resize((1488, 2105), Image.Resampling.LANCZOS)
    kept, _ = found(small)
    assert len(kept) == 1


def table_page():
    page = Image.fromarray(questionnaire())
    (table,), _ = grid.ruled_tables(np.asarray(page))
    return page, ImageDraw.Draw(page), table


def test_a_drawing_inside_a_table_is_left_out_and_named():
    page, draw, table = table_page()
    assert found(page, tables=[table]) == ([], [])
    signature(draw, 1500, ROWS[1] + 60)
    assert found(page, tables=[table]) == ([], [table])


def test_letters_in_a_table_are_not_drawings():
    page, draw, table = table_page()
    for left in range(COLUMNS[3] + 40, COLUMNS[4] - 60, 45):
        for top in range(ROWS[1] + 30, ROWS[3] - 60, 55):
            draw.rectangle((left, top, left + 30, top + 40), fill=30)
    assert found(page, tables=[table]) == ([], [])


class Quiet(Watcher):
    def __init__(self, lines=()):
        self.lines = list(lines)

    def read(self, image, languages, dpi):
        return self.lines, []


def parts(page, lines=(), tables=()):
    return scan._read_parts(Quiet(lines), page.convert("RGB"), page, list(tables), 300, "eng", False)[0]


def test_a_chart_becomes_a_picture_and_its_words_stay_as_text():
    page, draw = blank()
    bars(draw)
    label = line("Sales by year", (1000, 1430, 1300, 1465))
    draw.rectangle(label.box, fill=60)
    items = parts(page, [label])
    assert sorted(item.kind for item in items) == ["picture", "text"]
    assert next(item.text for item in items if item.kind == "text") == "Sales by year"


def ruled_chart():
    page, draw = blank()
    for top in range(700, 1401, 175):
        draw.line((640, top, 1860, top), fill=170, width=3)
    draw.line((640, 700, 640, 1400), fill=40, width=4)
    bars(draw, heights=(700, 525, 700, 350))
    return page


def test_a_chart_with_lines_across_it_is_a_picture_not_an_empty_table():
    page = ruled_chart()
    tables, _ = grid.ruled_tables(np.asarray(page))
    assert len(tables) == 1 and [item.kind for item in parts(page, tables=tables)] == ["picture"]


@pytest.mark.parametrize("text, confidence, kind", [("|", 95, "picture"), ("net.", 29, "picture"), ("1", 67, "picture"), ("Total", 90, "table")])
def test_only_clearly_read_text_makes_a_chart_a_table(text, confidence, kind):
    page = ruled_chart()
    tables, _ = grid.ruled_tables(np.asarray(page))
    reader = Quiet()
    reader.read_cell = lambda image, languages, dpi: [ocr.Line(text, (5, 5, 60, 40), confidence, 1)]
    items = scan._read_parts(reader, page.convert("RGB"), page, tables, 300, "eng", False)[0]
    assert [item.kind for item in items] == [kind]


@pytest.mark.parametrize("box, kept", [((0, 700, 170, 2100), False), ((0, 0, 2480, 260), False), ((0, 0, 2480, 900), True)])
def test_a_narrow_strip_along_the_edge_of_a_page_is_not_a_picture(box, kept):
    page, _ = blank()
    reader = Quiet()
    reader.read = lambda image, languages, dpi: ([], [box])
    items = scan._read_parts(reader, page.convert("RGB"), page, [], 300, "eng", False)[0]
    assert [item.box for item in items] == ([box] if kept else [])


def test_an_empty_ruled_form_stays_a_table():
    page, _, table = table_page()
    assert [item.kind for item in parts(page, tables=[table])] == ["table"]


def test_the_table_that_holds_a_drawing_is_marked():
    page, draw, table = table_page()
    signature(draw, 1500, ROWS[1] + 60)
    (item,) = parts(page, tables=[table])
    assert item.kind == "table" and item.drawing_left_out


def test_the_report_names_the_pages_with_a_drawing_left_out():
    pages = [PageReading(number=n, how="recognised", lines=[("x" * 200, 95, "line 1")], drawing_left_out=n != 2) for n in (1, 2, 3)]
    text = report.text(report.Report(pages=pages), "a.pdf", datetime(2026, 12, 31))
    assert "A drawing in a table was left out on page 1, 3" in text


def test_the_result_names_the_page_with_a_drawing_left_out(tmp_path, monkeypatch):
    page, _, _ = table_page()
    pdf = scanned_pdf(tmp_path / "scan.pdf", page.convert("RGB"))
    table = scan.Item("table", (100, 100, 900, 400), rows=[["a", "b"]], cells=[[95.0, 95.0]],
                      spans=[(0, 0, 1, 1), (0, 1, 1, 1)], widths=[400, 400], drawing_left_out=True)
    monkeypatch.setattr(ocr, "Reader", lambda folder: Quiet())
    monkeypatch.setattr(Quiet, "close", lambda self: None, raising=False)
    monkeypatch.setattr(scan, "read_page", lambda *parts: (page.convert("RGB"), [table], "eng", False))
    note = word.pdf_to_docx(pdf, tmp_path / "out.docx")
    assert "A drawing in a table was left out on page 1" in note
    assert Document(tmp_path / "out.docx").tables[0].cell(0, 0).text == "a"
