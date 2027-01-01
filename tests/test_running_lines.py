"""Lines repeated at the top or bottom of scanned pages."""
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

from doculoom.engine import running, word
from doculoom.engine.word import Block

STYLE = (False, False, 9)


def text(words, bottom, left=60, right=300, style=STYLE, marked=False):
    return Block("text", (left, bottom, right, bottom + 12), [[words, style, marked]])


def document(footers, headers=None, body="Paragraph number"):
    names = ["one", "two", "three", "four", "five", "six"]
    pages = []
    for index, footer in enumerate(footers):
        blocks = [text(f"{body} {names[index % 6]} of the text", 500)]
        if headers and headers[index]:
            blocks.insert(0, text(headers[index], 800))
        if footer:
            blocks.append(text(footer, 30))
        pages.append((595, 842, blocks))
    return pages


def left_over(pages):
    return ["".join(run[0] for run in block.data) for _, _, blocks in pages for block in blocks]


def test_page_numbers_become_the_footer():
    pages = document(["7", "8", "9", "10"])
    header, (footer,) = running.take(pages, range(4))
    assert not header and footer.parts == [None] and footer.start == 7 and footer.on_first
    assert all("Paragraph" in words for words in left_over(pages))


def test_words_around_the_page_number_and_a_fixed_number_stay():
    pages = document(["Page 1 of 16", "Page 2 of 16", "Page 3 of 16", "Page 4 of 18", "Page 5 of 16"])
    _, (footer,) = running.take(pages, range(5))
    assert footer.parts == ["Page ", None, " of 16"] and footer.start == 1


def test_a_repeated_heading_read_slightly_wrong_on_a_page_is_still_taken():
    headers = ["Annual Report 2024", "Annual Report 2024", "Annua1 Report 2024", "Annual Report 2024"]
    pages = document([""] * 4, headers)
    (header,), footer = running.take(pages, range(4))
    assert header.text() == "Annual Report 2024" and header.start is None and not footer
    assert len(left_over(pages)) == 4


@pytest.mark.parametrize("footers, scanned", [
    (["1", "2"], range(2)),
    (["1", "2", "", "", "", ""], range(6)),
    (["Note 4", "Note 19", "Note 2", "Note 33"], range(4)),
    (["first words", "other things", "nothing alike", "at all here"], range(4)),
    (["1", "2", "3", "4"], [0, 1]),
])
def test_lines_that_are_not_repeated_stay_in_the_text(footers, scanned):
    pages = document(footers)
    before = left_over(pages)
    assert running.take(pages, scanned) == ([], []) and left_over(pages) == before


def test_a_cover_page_without_the_line_is_told_apart():
    pages = document(["", "2", "3", "4", "5"])
    _, (footer,) = running.take(pages, range(5))
    assert not footer.on_first and footer.start == 1


def test_two_lines_at_the_bottom_keep_their_order():
    pages = document(["1", "2", "3"])
    for _, _, blocks in pages:
        blocks.append(text("Village office, form B", 50))
    _, footer = running.take(pages, range(3))
    assert [line.text() for line in footer] == ["Village office, form B", "#"]


def test_repeated_text_in_the_middle_of_the_pages_stays():
    pages = [(595, 842, [text("The same words", 400)]) for _ in range(4)]
    assert running.take(pages, range(4)) == ([], [])


def test_word_gets_a_real_header_and_page_numbers(tmp_path):
    pages = document(["", "Page 2 of 5", "Page 3 of 5", "Page 4 of 5", "Page 5 of 5"], ["Village office"] * 5)
    header, footer = running.take(pages, range(5))
    word._write(pages, tmp_path / "out.docx", header, footer)
    made = Document(tmp_path / "out.docx")
    section = made.sections[0]
    assert section.different_first_page_header_footer
    assert section.header.paragraphs[0].text == section.first_page_header.paragraphs[0].text == "Village office"
    assert "PAGE" in section.footer._element.xml and "of 5" in section.footer._element.xml
    assert "PAGE" not in section.first_page_footer._element.xml
    assert 'w:start="1"' in section._sectPr.xml
    assert [p.text for p in made.paragraphs] == [f"Paragraph number {n} of the text" for n in ("one", "two", "three", "four", "five")]


def test_the_place_of_the_page_number_is_kept(tmp_path):
    pages = [(595, 842, [text(f"Text of page {n}", 500), text(str(n), 30, 290, 305)]) for n in (4, 5, 6)]
    _, footer = running.take(pages, range(3))
    word._write(pages, tmp_path / "out.docx", [], footer)
    section = Document(tmp_path / "out.docx").sections[0]
    assert section.footer.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER and 'w:start="4"' in section._sectPr.xml
    assert not section.different_first_page_header_footer
