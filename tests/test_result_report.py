from datetime import datetime

import pytest
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

from doculoom import engine
from doculoom.engine import report as results
from doculoom.engine import scan, word
from doculoom.engine.report import PageReading, Report
from test_convert import words_pdf
from test_pdf_ocr import needs_models, page_picture, scanned_pdf


def reading(sure, number=1, how="recognised", length=60):
    lines = [("x" * length, confidence, f"line {index}") for index, confidence in enumerate(sure, 1)]
    return PageReading(number=number, how=how, languages="eng", lines=lines)


@pytest.mark.parametrize("sure, flagged", [
    ([95, 92, 90, 88], False),
    ([95, 92, 90, 50], False),
    ([95, 92, 60, 50], True),
    ([50, 50, 50, 50], True),
    ([85, 85, 85, 95], True),
    ([85, 85, 95, 95], False),
    ([], False),
])
def test_a_page_is_flagged_when_much_of_its_text_is_doubtful_or_unsure(sure, flagged):
    assert reading(sure).flagged() is flagged


def test_a_page_with_hardly_any_text_is_flagged():
    assert reading([95], length=60).flagged()
    assert not reading([95, 95], length=60).flagged()


def test_a_page_not_read_by_text_recognition_is_never_flagged():
    assert not reading([10, 10], how="text layer").flagged()
    assert not reading([10, 10], how="failed").flagged()


def test_a_long_doubtful_line_weighs_more_than_a_short_one():
    page = PageReading(how="recognised", lines=[("a" * 90, 40, "line 1"), ("b" * 10, 95, "line 2")])
    assert page.doubtful_share() == pytest.approx(0.9)


def test_the_report_lists_settings_pages_and_doubtful_text():
    report = Report(languages="hin+eng", forced=True)
    report.pages = [reading([95, 94], 1), reading([55, 50, 90], 2), reading([], 3, "text layer"), reading([], 4, "failed")]
    report.pages[1].lines[0] = ("Doubtful words here", 55, "line 1")
    report.pages[0].formulas = True
    text = results.text(report, "scan.pdf", datetime(2026, 12, 21, 9, 30))
    assert "File: scan.pdf" in text and "Converted: 2026-12-21 09:30" in text
    assert "Text recognition language: hin+eng" in text and "Recognition on every page: yes" in text
    assert "Pages: 4" in text and "Read by text recognition: 2" in text and "Copied from the text layer: 1" in text
    assert "Text recognition failed on page 4" in text
    assert "Pages to check: 2" in text
    assert "Formulas kept as pictures on page 1" in text
    assert "Page 2, line 1: Doubtful words here  [55]" in text
    assert "Page 1, line" not in text


def test_the_report_says_when_the_language_is_chosen_from_each_page():
    text = results.text(Report(pages=[reading([90, 90])]), "a.pdf", datetime(2026, 1, 1))
    assert "chosen from each page's script" in text and "Pages to check: none" in text


def test_a_long_doubtful_line_is_cut_short_in_the_report():
    report = Report(pages=[PageReading(how="recognised", lines=[("w" * 300, 40, "line 1")])])
    line = next(line for line in results.text(report, "a.pdf", datetime(2026, 1, 1)).splitlines() if "line 1" in line)
    assert "…" in line and len(line) < 130


def marked(document):
    return [run.text for paragraph in document.paragraphs for run in paragraph.runs
            if run.font.highlight_color == WD_COLOR_INDEX.YELLOW]


def test_doubtful_lines_are_highlighted_and_sure_lines_are_not(tmp_path):
    item = scan.Item("text", (0, 0, 600, 100), "first sure line then a doubtful one and a sure one", 12,
                     lines=[("first sure line", 95), ("then a doubtful one", 55), ("and a sure one", 91)])
    word._write([(612, 792, word._scan_blocks([item], 612, 792, 1))], tmp_path / "out.docx")
    document = Document(tmp_path / "out.docx")
    assert marked(document) == [" then a doubtful one"]
    assert document.paragraphs[0].text == "first sure line then a doubtful one and a sure one"


def test_neighbouring_doubtful_lines_share_one_highlight(tmp_path):
    item = scan.Item("text", (0, 0, 600, 100), "", 12, lines=[("one", 40), ("two", 50), ("three", 95)])
    word._write([(612, 792, word._scan_blocks([item], 612, 792, 1))], tmp_path / "out.docx")
    assert marked(Document(tmp_path / "out.docx")) == ["one two"]


def test_a_doubtful_list_line_and_table_cell_are_highlighted(tmp_path):
    bullet = scan.Item("bullet", (0, 0, 600, 40), "Apples", 12, lines=[("Apples", 50)])
    table = scan.Item("table", (0, 60, 600, 160), rows=[["Name", "City"], ["Asha", "Pnne"]],
                      cells=[[95, 96], [93, 45]])
    word._write([(612, 792, word._scan_blocks([bullet, table], 612, 792, 1))], tmp_path / "out.docx")
    document = Document(tmp_path / "out.docx")
    assert marked(document) == ["Apples"]
    cells = [[cell.paragraphs[0].runs[0].font.highlight_color for cell in row.cells] for row in document.tables[0].rows]
    assert cells == [[None, None], [None, WD_COLOR_INDEX.YELLOW]]


@needs_models
def test_converting_a_scan_saves_a_report_next_to_the_word_file(tmp_path):
    pdf = scanned_pdf(tmp_path / "scan.pdf", page_picture())
    out, work = tmp_path / "out", tmp_path / "work"
    out.mkdir(), work.mkdir()
    paths, note = engine.convert_file(engine.Source(pdf), out, "docx", work)
    assert sorted(path.name for path in paths) == ["scan.docx", "scan_report.txt"]
    assert note.endswith("A result report was saved next to the Word file")
    text = (out / "scan_report.txt").read_text(encoding="utf-8")
    assert "File: scan.pdf" in text and "Read by text recognition: 1" in text


def test_a_pdf_with_a_text_layer_gets_no_report(tmp_path):
    pdf = words_pdf(tmp_path / "text.pdf", "The quick brown fox jumps over the lazy dog and runs far away today")
    out, work = tmp_path / "out", tmp_path / "work"
    out.mkdir(), work.mkdir()
    paths, _ = engine.convert_file(engine.Source(pdf), out, "docx", work)
    assert [path.name for path in paths] == ["text.docx"]
