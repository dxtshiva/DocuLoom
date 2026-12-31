"""Tables drawn with lines on a scanned page, with merged cells."""
from datetime import datetime

import cv2
import numpy as np
import pytest
from docx import Document
from PIL import Image, ImageDraw

from doculoom.engine import grid, ocr, report, scan, word
from doculoom.engine.report import PageReading

COLUMNS = [200, 330, 460, 1300, 2200]
ROWS = [400, 520, 700, 880, 1010, 1200, 1330]
CELLS = [
    (0, 0, 4, 1), (0, 1, 1, 3), (1, 1, 1, 1), (1, 2, 1, 1), (1, 3, 2, 1), (2, 1, 1, 1), (2, 2, 1, 1),
    (3, 1, 1, 1), (3, 2, 1, 1), (3, 3, 1, 1), (4, 0, 1, 1), (4, 1, 1, 2), (4, 3, 1, 1),
    (5, 0, 1, 1), (5, 1, 1, 1), (5, 2, 1, 1), (5, 3, 1, 1),
]


def questionnaire():
    page = Image.new("L", (2480, 3508), "white")
    draw = ImageDraw.Draw(page)
    for r, c, down, across in CELLS:
        draw.rectangle((COLUMNS[c], ROWS[r], COLUMNS[c + across], ROWS[r + down]), outline=30, width=3)
    return np.asarray(page)


def photographed(grey):
    """Return the page with its upright lines slanting apart and its level lines waving."""
    height, width = grey.shape
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    u, v = x / width - 0.5, y / height - 0.5
    return cv2.remap(grey, x + (90 * u + 40) * v, y + 25 * np.sin(5 * u), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)


def test_merged_cells_are_found():
    (table,), missed = grid.ruled_tables(questionnaire())
    assert not missed
    assert table.cells == CELLS
    assert table.columns == pytest.approx(COLUMNS, abs=4) and table.rows == pytest.approx(ROWS, abs=4)


def test_slanting_and_waving_lines_are_straightened():
    page = photographed(questionnaire())
    tables, _, straighten = grid.straight_tables(page)
    assert [table.cells for table in tables] == [CELLS]
    assert [table.cells for table in grid.ruled_tables(straighten(page))[0]] == [CELLS]


def tight(letters, rule=30, paper=255):
    """Return a page whose table has rows of one text line, with the letters drawn right up to its lines."""
    rows = list(range(400, 1321, 46))
    page = Image.new("L", (2480, 3508), paper)
    draw = ImageDraw.Draw(page)
    for top, bottom in zip(rows, rows[1:]):
        for left, right in zip(COLUMNS, COLUMNS[1:]):
            draw.rectangle((left, top, right, bottom), outline=rule, width=3)
    for top in rows[:-1]:
        for left, right in zip(COLUMNS, COLUMNS[1:]):
            for box in letters(left, top, right):
                draw.rectangle(box, fill=20)
    return np.asarray(page), rows


def stems(left, top, right):
    return [(x, top + 9, x + 5, top + 49) for x in range(left + 12, right - 60, 40)]


def bars(left, top, right):
    return [(x, top + 12, x + 119, top + 17) for x in range(left + 8, right - 130, 134)]


@pytest.mark.parametrize("letters, rule, paper", [
    (stems, 30, 255), (bars, 30, 255), (stems, 205, 235), (bars, 205, 235)])
def test_letters_that_touch_the_lines_are_not_taken_for_lines(letters, rule, paper):
    page, rows = tight(letters, rule, paper)
    tables, missed, _ = grid.straight_tables(page)
    assert not missed and len(tables) == 1
    assert tables[0].columns == pytest.approx(COLUMNS, abs=4) and tables[0].rows == pytest.approx(rows, abs=4)
    assert len(tables[0].cells) == 4 * (len(rows) - 1)


def test_only_the_lines_of_a_table_are_wiped_not_the_bars_of_its_letters():
    page, rows = tight(bars)
    table = grid.straight_tables(page)[0][0]
    wiped = np.zeros(page.shape, bool)
    wiped[table.box[1]:table.box[3], table.box[0]:table.box[2]] = table.lines
    assert not wiped[rows[0] + 13:rows[0] + 17, COLUMNS[2] + 10:COLUMNS[3] - 200].any()
    assert wiped[rows[1], COLUMNS[2] + 10:COLUMNS[3] - 10].all()


def crossed(*boxes):
    """Return the pictures of the cells of a questionnaire with dark boxes drawn on it, by (row, column)."""
    page = Image.fromarray(questionnaire())
    draw = ImageDraw.Draw(page)
    for box in boxes:
        draw.rectangle(box, fill=20)
    (table,), _ = grid.ruled_tables(np.asarray(page))
    return {cell[:2]: picture < 128 for cell, picture in
            zip(table.cells, grid.cell_pictures(np.asarray(page.convert("RGB")), table))}


def test_letter_across_a_line_is_whole_in_its_own_cell_only():
    cells = crossed((1000, ROWS[1] - 14, 1005, ROWS[1] + 30))
    assert not cells[0, 1].any()
    rows = np.flatnonzero(cells[1, 2].any((1, 2)))
    assert len(rows) == rows[-1] - rows[0] + 1 == pytest.approx(45, abs=1)


def test_letter_that_hangs_below_its_line_is_whole_in_its_own_cell_only():
    cells = crossed((1000, ROWS[1] - 30, 1005, ROWS[1] + 14))
    assert not cells[1, 2].any()
    assert cells[0, 1].any((1, 2)).sum() == pytest.approx(45, abs=1)


def test_dot_above_a_line_goes_with_the_letter_below_it():
    letter, dot = (1000, ROWS[1] + 4, 1040, ROWS[1] + 49), (1015, ROWS[1] - 11, 1022, ROWS[1] - 4)
    cells = crossed(letter, dot)
    assert not cells[0, 1].any()
    assert cells[1, 2].any((1, 2)).sum() == pytest.approx(54, abs=2)


def test_full_stop_stays_in_the_cell_above_a_line():
    letter, stop = (1000, ROWS[1] + 20, 1040, ROWS[1] + 65), (1015, ROWS[1] - 12, 1022, ROWS[1] - 5)
    cells = crossed(letter, stop)
    assert cells[0, 1].any((1, 2)).sum() == pytest.approx(8, abs=1)
    assert cells[1, 2].any((1, 2)).sum() == pytest.approx(46, abs=1)


def test_letters_joined_across_a_line_are_parted_there():
    cells = crossed((1000, ROWS[1] - 40, 1005, ROWS[1] + 40))
    assert cells[0, 1].any((1, 2)).sum() == pytest.approx(40, abs=8)
    assert cells[1, 2].any((1, 2)).sum() == pytest.approx(40, abs=8)


@pytest.mark.parametrize("spread", [4, 5])
def test_thick_spots_of_a_line_are_wiped(spread):
    cells = crossed(*((x, ROWS[1] - spread, x + 12, ROWS[1] + spread) for x in range(1000, 1200, 40)))
    assert not cells[0, 1].any() and not cells[1, 2].any()


def test_cell_without_crossing_letters_is_cut_at_its_lines():
    cells = crossed((1000, ROWS[1] + 40, 1005, ROWS[1] + 80))
    assert cells[1, 2].shape[:2] == pytest.approx((ROWS[2] - ROWS[1], COLUMNS[3] - COLUMNS[2]), abs=8)


def test_chart_and_plain_box_are_not_tables():
    page = Image.new("L", (2480, 3508), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle((300, 300, 2100, 1100), outline=30, width=3)
    for index in range(6):
        draw.rectangle((400 + index * 280, 500 + index * 60, 540 + index * 280, 1090), fill=90, outline=30, width=3)
    draw.rectangle((300, 1500, 2100, 1900), outline=30, width=3)
    assert grid.straight_tables(np.asarray(page)) == ([], False, None)


def test_chart_with_bars_of_the_same_height_is_not_a_table():
    page = Image.new("L", (2480, 3508), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle((500, 400, 1850, 940), outline=30, width=3)
    for index, top in enumerate((620, 480, 620, 760)):
        draw.rectangle((620 + index * 300, top, 780 + index * 300, 930), fill=100, outline=30, width=3)
    assert grid.straight_tables(np.asarray(page)) == ([], False, None)


def test_strokes_joined_to_the_underside_of_a_line_are_kept():
    lines = np.zeros((140, 900), bool)
    lines[100:103] = True
    lines[103:109, 100:700] = True
    band = grid._along(lines, [101], 12)
    assert band[100:103].all() and not band[106:].any()


def test_thick_lines_are_wiped_whole():
    page = 255 - cv2.dilate(255 - questionnaire(), np.ones((8, 8), np.uint8))
    (table,), _ = grid.ruled_tables(page)
    inside = page[table.box[1]:table.box[3], table.box[0]:table.box[2]]
    assert table.cells == CELLS and (inside[~table.lines] < 200).mean() < 0.001


def test_bars_of_letters_across_merged_columns_are_not_a_row():
    page = Image.fromarray(questionnaire())
    draw = ImageDraw.Draw(page)
    for y in (ROWS[4] + 28, ROWS[4] + 90):
        for x in range(COLUMNS[1] + 14, COLUMNS[3] - 150, 312):
            draw.rectangle((x, y, x + 299, y + 5), fill=20)
            draw.rectangle((x + 90, ROWS[4], x + 95, y), fill=20)
    (table,), missed = grid.ruled_tables(np.asarray(page))
    assert not missed and table.cells == CELLS


def test_a_broken_line_beside_a_merged_cell_does_not_join_the_cells_around_it():
    page = questionnaire().copy()
    page[ROWS[1] + 40:ROWS[1] + 90, COLUMNS[3] - 5:COLUMNS[3] + 6] = 255
    (table,), _ = grid.ruled_tables(page)
    assert table.cells == CELLS


@pytest.mark.parametrize("missing", [np.s_[ROWS[0] - 5:ROWS[0] + 6], np.s_[ROWS[-1] - 5:ROWS[-1] + 6],
                                     np.s_[:, COLUMNS[0] - 5:COLUMNS[0] + 6], np.s_[:, COLUMNS[-1] - 5:COLUMNS[-1] + 6]],
                         ids=["top", "bottom", "left", "right"])
def test_cells_along_a_missing_outer_line_are_kept(missing):
    page = questionnaire().copy()
    page[missing] = 255
    (table,), _ = grid.ruled_tables(page)
    assert table.cells == CELLS
    assert table.columns == pytest.approx(COLUMNS, abs=12) and table.rows == pytest.approx(ROWS, abs=12)


def test_page_beside_a_line_that_leaves_the_table_is_not_part_of_it():
    page = questionnaire().copy()
    page[ROWS[0] - 300:ROWS[0], COLUMNS[2] - 1:COLUMNS[2] + 2] = 30
    (table,), _ = grid.ruled_tables(page)
    assert table.cells == CELLS and table.box == pytest.approx((COLUMNS[0], ROWS[0], COLUMNS[-1], ROWS[-1]), abs=30)
    assert table.lines.shape == (table.box[3] - table.box[1], table.box[2] - table.box[0])


def test_chart_on_a_page_with_grain_in_one_half_is_not_a_table():
    page = Image.new("L", (2480, 3508), 200)
    draw = ImageDraw.Draw(page)
    draw.rectangle((500, 400, 1850, 940), outline=30, width=3)
    for index in range(4):
        draw.rectangle((680 + index * 290, 520 + index * 40, 820 + index * 290, 930), fill=100, outline=30, width=3)
    for y in range(1030, 1700, 72):
        for x in range(240, 2100, 134):
            draw.rectangle((x, y, x + 119, y + 5), fill=40)
    grain = np.random.default_rng(3).normal(0, 16, (1750, 2480))
    page = np.asarray(page).astype(float)
    page[:1750] += grain
    assert grid.straight_tables(page.clip(0, 255).astype(np.uint8)) == ([], False, None)


def test_page_without_lines_is_left_alone():
    assert grid.straight_tables(np.full((1000, 700), 255, np.uint8)) == ([], False, None)


def test_merged_cells_and_column_widths_reach_word(tmp_path):
    rows = [["1", "Garden notes", ""], ["", "Type", "Flowers"], ["", "Date", ""]]
    spans = [(0, 0, 3, 1), (0, 1, 1, 2), (1, 1, 1, 1), (1, 2, 2, 1), (2, 1, 1, 1)]
    item = scan.Item("table", (100, 100, 1100, 400), rows=rows, cells=[[90.0] * 3 for _ in rows], spans=spans,
                     widths=[100, 300, 600])
    word._write([(595, 842, word._scan_blocks([item], 2480, 3508, 0.24))], tmp_path / "out.docx")
    table = Document(tmp_path / "out.docx").tables[0]
    assert table.cell(2, 0).text == table.cell(0, 0).text == "1"
    assert table.cell(0, 2)._tc is table.cell(0, 1)._tc and table.cell(0, 1).text == "Garden notes"
    assert table.cell(2, 2).text == "Flowers" and table.cell(2, 1).text == "Date"
    widths = [column.width.pt for column in table.columns]
    assert widths == pytest.approx([24, 72, 144], abs=0.5)


def test_rows_without_upright_lines_are_reported_as_a_missed_table():
    page = Image.new("L", (2480, 3508), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle((300, 300, 2100, 1100), outline=30, width=3)
    for y in (500, 700, 900):
        draw.line((300, y, 2100, y), fill=30, width=3)
    tables, missed, _ = grid.straight_tables(np.asarray(page))
    assert tables == [] and missed


def test_upright_lines_without_rows_are_reported_as_a_missed_table():
    page = Image.new("L", (2480, 3508), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle((300, 300, 2100, 1100), outline=30, width=3)
    for x in (430, 1300):
        draw.line((x, 300, x, 1100), fill=30, width=3)
    tables, missed, _ = grid.straight_tables(np.asarray(page))
    assert tables == [] and missed


class Watcher:
    """A reader that keeps the page it was given and finds one picture as large as the page and a small one."""

    def formulas(self, image, languages, dpi):
        return []

    def read(self, image, languages, dpi):
        self.page = image
        return [], [(0, 0, *image.size), (300, 2500, 700, 2900)]

    def read_cell(self, image, languages, dpi):
        return []


@pytest.mark.parametrize("mode, shade", [("L", 190), ("RGB", (200, 195, 180))])
def test_table_is_blanked_in_the_shade_of_the_paper_and_not_copied_as_a_picture(mode, shade):
    page = Image.new(mode, (2480, 3508), shade)
    page.paste("black", (COLUMNS[0], ROWS[0], COLUMNS[-1], ROWS[-1]))
    tables, _ = grid.ruled_tables(questionnaire())
    reader = Watcher()
    items, _, _ = scan._read_parts(reader, page.convert("RGB"), page, tables, 300, "eng", False)
    assert reader.page.getcolors() == [(2480 * 3508, shade)]
    assert [(item.kind, item.box) for item in items if item.kind == "picture"] == [("picture", (300, 2500, 700, 2900))]


@pytest.mark.parametrize("cell, used", [("Whether any item is missing", "hin+eng"), ("क्या कोई सामान बाकी है", "hin")])
def test_language_of_a_scan_of_few_dots_is_chosen_from_its_table_too(cell, used):
    class Form(Watcher):
        def read(self, image, languages, dpi):
            return [ocr.Line("पृष्ठ", (300, 3300, 420, 3340), 60, 1)], []

        def read_cell(self, image, languages, dpi):
            return [ocr.Line(cell if "eng" in languages else "हिंदी पाठ", (5, 5, 90, 35), 90, 1)]

    page = Image.fromarray(questionnaire())
    tables, _ = grid.ruled_tables(questionnaire())
    items, languages, _ = scan._read_parts(Form(), page.convert("RGB"), page, tables, 300, "hin+eng", True)
    table = next(item for item in items if item.kind == "table")
    assert languages == used and table.rows[0][0] == (cell if used == "hin+eng" else "हिंदी पाठ")


def lines_item(text, numbers):
    return scan.Item("text", (100, 100, 900, 140), text, 11, lines=[(text, 95, numbers)])


def test_number_read_two_ways_is_the_only_highlighted_part(tmp_path):
    item = lines_item("Signed on 14-08-2019 at Delhi", ["14-08-2019"])
    word._write([(595, 842, word._scan_blocks([item], 2480, 3508, 0.24))], tmp_path / "out.docx")
    runs = Document(tmp_path / "out.docx").paragraphs[0].runs
    assert [(run.text, run.font.highlight_color is not None) for run in runs] == [
        ("Signed on ", False), ("14-08-2019", True), (" at Delhi", False)]


def test_report_lists_tables_and_numbers_to_check():
    reading = PageReading(number=4, how="recognised", languages="hin+eng", lines=[("x" * 200, 95, "line 1")], tables=1,
                          missed_table=True, numbers=[("9876543210", "table row 2, column 3")])
    text = report.text(report.Report(pages=[reading]), "a.pdf", datetime(2026, 12, 23))
    assert "Tables rebuilt from scans: 1" in text and "A table may not have been rebuilt on page 4" in text
    assert "Page 4, table row 2, column 3: 9876543210" in text


class Strips(ocr.Reader):
    """A reader whose second reading of any strip is given."""

    def __init__(self, first, second, score=0.95):
        super().__init__(".")
        self.first, self.strip = first, (second, score)

    def _first(self, image, languages, dpi, block):
        return [ocr.Line(text, (10, 10, 90, 30), 90, 1, [(word, (10, 10, 90, 30)) for word in text.split()])
                for text in self.first], []

    def _read_strip(self, image, box):
        return self.strip


@pytest.mark.parametrize("first, second, text, numbers", [
    ("दिनांक 14-08-201 तक", "14-08-2019", "दिनांक 14-08-2019 तक", ["14-08-2019"]),
    ("Dated 14-08-2019.", "14-08-2019", "Dated 14-08-2019.", []),
    ("Room 7 only", "9", "Room 7 only", []),
    ("Code 4455 end", "~~", "Code 4455 end", ["4455"]),
    ("जन्म १९४९ में", "1849", "जन्म १९४९ में", []),
])
def test_number_is_checked_with_a_second_reading(first, second, text, numbers):
    (line,), _ = Strips([first], second).read(Image.new("RGB", (200, 60), "white"), "hin+eng", 300)
    assert (line.text, line.numbers) == (text, numbers)


def cell(ink=True):
    image = Image.new("RGB", (400, 120), "white")
    if ink:
        ImageDraw.Draw(image).rectangle((20, 40, 40, 70), fill="black")
    return image


@pytest.mark.parametrize("first, second, score, ink, expected", [
    (["C"], "c", 0.9, True, ["c"]),
    ([], "3", 0.9, True, ["3"]),
    ([], "3", 0.2, True, []),
    ([], "3", 0.9, False, []),
    (["हाँ"], "gt", 0.9, True, ["हाँ"]),
    (["Dutch", "dancer"], "D", 0.9, True, ["Dutch", "dancer"]),
])
def test_short_cell_without_hindi_uses_the_second_reading(first, second, score, ink, expected):
    lines = Strips(first, second, score).read_cell(cell(ink), "hin+eng", 300)
    assert [line.text for line in lines] == expected


@pytest.mark.parametrize("first, second, numbers", [
    ("Seat 4455 due", "Seat 4465 due", ["4465"]),
    ("1tems 40", "number of items,", []),
])
def test_only_the_numbers_of_a_short_cell_are_listed(first, second, numbers):
    (line,) = Strips([first], second).read_cell(cell(), "eng", 300)
    assert (line.text, line.numbers) == (second, numbers)


def test_grain_of_an_empty_cell_is_not_read():
    grain = np.random.default_rng(1).normal(215, 14, (120, 400)).clip(0, 255).astype(np.uint8)
    assert Strips(["noise"], "noise").read_cell(Image.fromarray(grain).convert("RGB"), "eng", 300) == []


@pytest.mark.parametrize("size", [(0, 40), (40, 0), (2, 40)])
def test_sliver_of_a_cell_is_empty(size):
    assert Strips(["x"], "x").read_cell(Image.new("RGB", size, "white"), "eng", 300) == []


@pytest.mark.parametrize("text, size, spread, confidence, level", [
    ("Garden and trees", 16, 40, 95, 1),
    ("Garden and trees", 13, 30, 95, 2),
    ("Garden and trees", 16, 40, 40, 0),
    ("A plain line made tall by a speck", 16, 25, 95, 0),
    ("| 4 |", 16, 40, 95, 0),
])
def test_heading_has_larger_letters_than_the_text_in_tables(text, size, spread, confidence, level):
    item = scan.Item("text", (0, 0, 900, 70), text, size, spread, confidence=confidence)
    scan._settle_sizes([item], [(10, 25, 400)])
    assert item.level == level
