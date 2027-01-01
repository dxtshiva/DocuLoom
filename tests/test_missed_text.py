"""Text on a scanned page that the first reading passes over."""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from doculoom.engine import drawings, ocr, scan
from test_drawings import blank, line, signature


def written(draw, text, left, top, step=26, tall=40):
    """Draw a block for each letter of a line of text and return the line."""
    words, x = [], left
    for word in text.split():
        start = x
        for _ in word:
            draw.rectangle((x, top, x + step - 8, top + tall), fill=40)
            x += step
        words.append((word, (start, top, x - 8, top + tall)))
        x += step
    return ocr.Line(text, (left, top, x - step - 8, top + tall), 95, 1, words)


class Forgetful:
    """A reader that passes over some lines of a page and finds them when it is given only their part."""

    def __init__(self, seen, missed, confidence=90):
        self.seen, self.missed, self.confidence, self.parts = seen, missed, confidence, []

    def formulas(self, image, languages, dpi):
        return []

    def read(self, image, languages, dpi, block=False):
        if not block:
            return list(self.seen), []
        self.parts.append(image.size)
        return [ocr.Line(text, (10, 10 + 60 * i, 400, 50 + 60 * i), self.confidence, 1) for i, text in enumerate(self.missed)], []


def page_of(texts):
    page, draw = blank()
    return page, [written(draw, text, 300, 400 + i * 300) for i, text in enumerate(texts)]


def read(reader, page):
    return scan._read_parts(reader, page.convert("RGB"), page, [], 300, "eng", False)[0]


TEXTS = ["the first line of this page", "a second line in the middle", "the third line below them"]


def test_a_line_that_was_passed_over_is_read_again_and_stands_in_its_place():
    page, lines = page_of(TEXTS)
    lines[2].paragraph = 2
    reader = Forgetful([lines[0], lines[2]], [TEXTS[1]])
    assert [(item.kind, item.text) for item in read(reader, page)] == [("text", text) for text in TEXTS]
    assert len(reader.parts) == 1


def test_a_page_that_was_read_whole_is_not_read_again():
    page, lines = page_of(TEXTS)
    reader = Forgetful(lines, ["more"])
    read(reader, page)
    assert not reader.parts


def test_a_page_without_any_line_is_read_in_parts():
    page, _ = page_of(TEXTS[:1])
    assert [item.text for item in read(Forgetful([], TEXTS[:1]), page)] == TEXTS[:1]


@pytest.mark.parametrize("missed, confidence", [(["NV"], 60), (["a line of words"], 35)])
def test_a_doubtful_second_reading_is_not_used(missed, confidence):
    page, lines = page_of(TEXTS)
    items = read(Forgetful([lines[0], lines[2]], missed, confidence), page)
    assert not {item.text for item in items} & set(missed)


def test_drawings_and_rules_are_not_taken_for_unread_text():
    page, draw = blank()
    signature(draw)
    draw.ellipse((400, 2500, 900, 3000), outline=40, width=8)
    draw.line((300, 2000, 2200, 2000), fill=40, width=4)
    draw.rectangle((1200, 600, 1500, 1200), fill=90)
    assert drawings.unread(np.asarray(page), [], [], 300) == []


def test_the_parts_of_a_page_with_text_not_read_are_found_by_paragraph():
    page, draw = blank()
    for i in range(4):
        written(draw, "words of the first paragraph here", 300, 400 + i * 62)
    written(draw, "a line far below", 300, 1400)
    first, second = drawings.unread(np.asarray(page), [], [], 300)
    assert first[1] < 400 and 625 < first[3] < 700 and second[1] < 1400 and 1440 < second[3] < 1500
