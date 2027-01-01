"""Bold and italic words on scanned pages."""
import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from doculoom.engine import letters, ocr, scan, word

FONTS = {"": "arial.ttf", "bold": "arialbd.ttf", "italic": "ariali.ttf"}
PLAIN = "the village office keeps a list of every field and the people who work there through the year"


def page_of(lines, size=46):
    """Draw lines of (words, style) stretches; return the page and its lines with the box of each word."""
    page = Image.new("L", (2480, 1200), 255)
    draw, found = ImageDraw.Draw(page), []
    for row, stretches in enumerate(lines):
        x, y, words = 200, 150 + row * 90, []
        for text, style in stretches:
            font = ImageFont.truetype(FONTS[style], size)
            for part in text.split():
                draw.text((x, y), part, font=font, fill=30)
                words.append((part, draw.textbbox((x, y), part, font=font)))
                x += draw.textlength(part + " ", font=font)
        boxes = [box for _, box in words]
        found.append(ocr.Line(" ".join(text for text, _ in words), (200, y, max(box[2] for box in boxes), y + 60), 95, 1, words))
    return np.asarray(page), found


def told(lines, grey=None):
    page, found = page_of(lines)
    return letters.styles(page if grey is None else grey, found)


def test_bold_and_italic_words_are_told_from_plain_ones():
    marked = [("Please send", ""), ("the signed form", "bold"), ("before", ""), ("the last market day", "italic"), ("ends", "")]
    result = told([[(PLAIN, "")], marked, [(PLAIN, "")]])
    assert not any(map(any, result[0] + result[2]))
    assert result[1] == [(False, False)] * 2 + [(True, False)] * 3 + [(False, False)] + [(False, True)] * 4 + [(False, False)]


def test_a_word_without_upright_strokes_follows_its_neighbours():
    result = told([[(PLAIN, "")], [("it was seen as we saw", "")], [("this was seen late", "italic")]])
    assert not any(map(any, result[1])) and all(italic for _, italic in result[2])


def test_a_single_letter_inside_bold_words_is_bold_too():
    result = told([[(PLAIN, "")], [("Bring", ""), ("the form and a list of 24 names", "bold"), ("today with a pen", "")]])
    assert [bold for bold, _ in result[1]] == [False] + [True] * 8 + [False] * 4


def test_hindi_text_is_not_written_larger_than_it_is():
    items = [scan.Item("text", (0, 0, 900, 55), text, 13.2, lines=[(text, 95, [], [])]) for text in ("यह एक पूरा वाक्य है", "This is a sentence")]
    hindi, english = word._scan_blocks(items, 595, 842, 0.24)
    assert (hindi.data[0][1][2], english.data[0][1][2]) == (11, 13)


def test_nothing_is_told_on_a_page_of_uneven_letters():
    page, found = page_of([[(PLAIN, "")], [(PLAIN, "bold")], [(PLAIN, "")]])
    uneven = page.copy()
    for x in range(0, 2480, 248):
        size = 1 + 2 * ((x // 248) % 5)
        uneven[:, x:x + 248] = cv2.erode(page[:, x:x + 248], np.ones((size, size), np.uint8))
    assert not any(any(map(any, line)) for line in letters.styles(uneven, found))


def test_a_page_with_few_words_or_without_lines_is_left_alone():
    assert told([[("Only a few", ""), ("words", "bold")]]) == [[]] and letters.styles(np.full((99, 99), 255, np.uint8), []) == []


@pytest.mark.parametrize("confidence, marks", [(95, [False] * 3), (60, [True] * 3)])
def test_styles_become_runs_in_word(confidence, marks):
    runs = word._line_runs([("one two three four", confidence, [], [(False, False), (True, False), (True, False), (False, True)])], (False, False, 11))
    assert runs == [["one", (False, False, 11), marks[0]], [" two three", (True, False, 11), marks[1]], [" four", (False, True, 11), marks[2]]]


def test_a_number_to_check_inside_bold_words_keeps_both_marks():
    runs = word._line_runs([("paid 4455, today", 95, ["4455"], [(True, False)] * 2 + [(False, False)])], (False, False, 11))
    assert runs == [["paid ", (True, False, 11), False], ["4455", (True, False, 11), True], [",", (True, False, 11), False], [" today", (False, False, 11), False]]


def test_lines_without_styles_are_joined_as_before():
    assert word._line_runs([("one two", 95, [], []), ("three", 95, [], [])], (False, False, 11)) == [["one two three", (False, False, 11), False]]
