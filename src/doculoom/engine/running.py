"""Find the lines that scanned pages repeat at their top or bottom, for the header and footer of the Word file."""
import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

BAND = 0.12
LEAST_PAGES = 3
MOST_PAGES_SHARE = 2 / 3
ALIKE = 0.8
LONGEST = 150
MOST_LINES = 3
CENTRE = 0.05
DIGITS = re.compile(r"\d+")


@dataclass
class RunningLine:
    """A repeated line. None among its parts stands for the page number, and start is the number of the first page."""

    parts: list
    size: float
    align: str = "left"
    start: int | None = None
    on_first: bool = True

    def text(self):
        return "".join("#" if part is None else part for part in self.parts)


def _words(block):
    return "".join(run[0] for run in block.data).strip()


def _outermost(page, top):
    """Return the text block closest to the top or bottom edge of a page, when it lies in the band along that edge."""
    _, height, blocks = page
    blocks = [block for block in blocks if block.kind in ("text", "list", "table", "picture")]
    if not blocks:
        return None
    block = max(blocks, key=lambda block: block.box[3]) if top else min(blocks, key=lambda block: block.box[1])
    inside = block.box[1] > height * (1 - BAND) if top else block.box[3] < height * BAND
    return block if inside and block.kind == "text" and 0 < len(_words(block)) <= LONGEST else None


def _key(text):
    return DIGITS.sub("#", re.sub(r"\s+", " ", text).casefold())


def _align(block, width):
    left, right = block.box[0], block.box[2]
    if abs((left + right) / 2 - width / 2) < width * CENTRE:
        return "center"
    return "right" if left > width * 0.55 else "left"


def _most_common(values):
    return Counter(values).most_common(1)[0]


def _repeated(pages, found):
    """Return the RunningLine that most of the pages share, and the pages it stands on, or None."""
    keys = {index: _key(_words(block)) for index, block in found.items()}
    if not keys:
        return None
    shared, _ = _most_common(keys.values())
    needed = max(LEAST_PAGES, len(pages) * MOST_PAGES_SHARE)
    members = [index for index, key in keys.items() if key == shared or SequenceMatcher(None, key, shared, False).ratio() >= ALIKE]
    exact = [index for index in members if keys[index] == shared]
    if len(members) < needed or len(exact) < len(members) / 2:
        return None
    texts = {index: re.sub(r"\s+", " ", _words(found[index])) for index in exact}
    numbers = {index: [int(number) for number in DIGITS.findall(text)] for index, text in texts.items()}
    start, page_place, fixed = None, None, {}
    for place in range(len(numbers[exact[0]])):
        value, same = _most_common(numbers[index][place] for index in exact)
        first, in_step = _most_common(numbers[index][place] - index for index in exact)
        if in_step >= len(exact) * MOST_PAGES_SHARE and page_place is None:
            start, page_place = first, place
        elif same >= len(exact) * MOST_PAGES_SHARE:
            fixed[place] = str(value)
        else:
            return None
    wording = _most_common(DIGITS.sub("\0", text) for text in texts.values())[0].split("\0")
    parts = [wording[0]]
    for place, words in enumerate(wording[1:]):
        if place == page_place:
            parts += [None, words]
        else:
            parts[-1] += fixed[place] + words
    return RunningLine(
        [part for part in parts if part is None or part], _most_common(found[index].data[0][1][2] for index in members)[0],
        _most_common(_align(found[index], pages[index][0]) for index in members)[0], start, 0 in members), members


def take(pages, scanned):
    """Take the repeated lines out of (width, height, blocks) pages and return those of the header and of the footer.

    scanned holds the zero-based pages that were read from their picture. A line counts when at least three pages and
    two thirds of the document have it.
    """
    lines = {True: [], False: []}
    for top in lines:
        for _ in range(MOST_LINES):
            found = {index: block for index in scanned if (block := _outermost(pages[index], top))}
            result = _repeated(pages, found)
            if result is None:
                break
            line, members = result
            lines[top].append(line)
            for index in members:
                pages[index][2].remove(found[index])
    return lines[True], lines[False][::-1]
