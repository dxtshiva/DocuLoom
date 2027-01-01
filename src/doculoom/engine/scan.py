"""Turn the picture of a page into paragraphs, list items, tables, and pictures."""
import io
import re
import unicodedata
from dataclasses import dataclass, field, replace
from statistics import median

import cv2
import numpy as np
from PIL import Image

from doculoom.engine import drawings, grid, letters

SKEW_LIMIT = 5.0
SKEW_STEP = 0.1
SKEW_SIDE = 1000
SKEW_SMALLEST = 0.15
BEND_SIDE = 1600
BEND_STRIPS = 16
BEND_BANDS = 5
BEND_REACH = 9
BEND_SMALLEST = 2
LITTLE_ENGLISH = 0.2
CHART_TEXT = 60
AGAIN_SURE = 45
CLEAR_WORD = 80
MOST_STRAY = 4
SMALL_DRAWING_INCHES = 1.65
COVERED_SHARE = 0.25
RIM_PICTURE = 0.12
POOR_ENGLISH = 65
BULLET = re.compile(r"^\s*[•●○◦▪■‣·*\-–—]\s+(?=\S)")
NUMBER = re.compile(r"^\s*([0-9]{1,3})[.)]\s+(?=\S)")
MARKER = re.compile(r"^\s*([०-९]{1,3}|[a-zA-Z])[.)]\s+(?=\S)")
NEST_POINTS = 14
SIZE_PER_HEIGHT = 1.0
SAME_SIZE = 1.5
HEADING_SIZE = 1.2
LARGE_HEADING_SIZE = 1.5
HEADING_SURE = 80
HEADING_SPREAD = 1.1
HEADING_LETTERS = 3
OUTLINE_SIDE = 800
OUTLINE_SHARE = (0.4, 0.97)
OUTLINE_CONTRAST = 30
OUTLINE_DETAIL = 0.01
WINDOW = 51
WINDOW_OFFSET = 10


@dataclass
class Item:
    """One part of a page: "text", "bullet", "number", "table", "picture", or "formula", with its box in pixels.

    spread is the width of a letter in pixels. lines holds the (text, confidence, numbers to check, styles of the
    words) of each line. For a table, rows, cells, and checks hold the text, confidence, and numbers to check of each
    cell, and spans the (row, column, rows covered, columns covered). covered holds the picture of each cell under a drawing, by (row, column).
    """

    kind: str
    box: tuple
    text: str = ""
    size: float = 0.0
    spread: float = 0.0
    level: int = 0
    start: int = 1
    confidence: float = 100.0
    rows: list = field(default_factory=list)
    data: bytes = b""
    lines: list = field(default_factory=list)
    cells: list = field(default_factory=list)
    checks: dict = field(default_factory=dict)
    spans: list = field(default_factory=list)
    widths: list = field(default_factory=list)
    covered: dict = field(default_factory=dict)


def _ink(grey):
    return cv2.threshold(grey, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def skew_angle(grey):
    """Return the turn in degrees that levels the text lines of a greyscale page."""
    scale = SKEW_SIDE / max(grey.shape)
    small = _ink(cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))
    centre = (small.shape[1] / 2, small.shape[0] / 2)

    def sharpness(angle):
        turned = cv2.warpAffine(small, cv2.getRotationMatrix2D(centre, angle, 1), small.shape[::-1])
        return float(np.sum(np.diff(turned.sum(axis=1, dtype=np.float64)) ** 2))

    coarse = max(np.arange(-SKEW_LIMIT, SKEW_LIMIT + 0.5, 0.5), key=sharpness)
    best = max(np.arange(coarse - 0.4, coarse + 0.45, SKEW_STEP), key=sharpness)
    return float(best) if sharpness(best) > sharpness(0.0) else 0.0


def level(image):
    """Return the page picture with its text lines level."""
    angle = skew_angle(np.asarray(image.convert("L")))
    if abs(angle) < SKEW_SMALLEST:
        return image
    white = "white" if image.mode == "L" else (255, 255, 255)
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=white)


def _drop(left, right):
    """Return how many rows the second row profile lies below the first, to a fraction of a row."""
    scores = np.array([float(left[BEND_REACH:-BEND_REACH] @ right[BEND_REACH + shift:len(right) - BEND_REACH + shift])
                       for shift in range(-BEND_REACH, BEND_REACH + 1)])
    best = int(scores.argmax())
    if not 0 < best < 2 * BEND_REACH:
        return 0.0
    before, peak, after = scores[best - 1:best + 2]
    curve = before - 2 * peak + after
    return best - BEND_REACH + (0.5 * (before - after) / curve if curve else 0.0)


def unbend(image):
    """Return the page picture with bent or slanting text lines straightened.

    The picture is returned as it is when its lines are already straight.
    """
    grey = np.asarray(image.convert("L"))
    scale = BEND_SIDE / max(grey.shape)
    small = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ink = cv2.adaptiveThreshold(small, 1, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    height, width = ink.shape
    edges = np.linspace(0, width, BEND_STRIPS + 1).astype(int)
    profiles = [ink[:, a:b].sum(axis=1, dtype=np.float32) for a, b in zip(edges, edges[1:])]
    centres = (edges[:-1] + edges[1:]) / 2
    band = height // (BEND_BANDS + 1) * 2
    rows, curves = [], []
    for index in range(BEND_BANDS):
        top = index * (height - band) // (BEND_BANDS - 1)
        parts = [profile[top:top + band] for profile in profiles]
        mass = np.array([part.sum() for part in parts])
        used = np.flatnonzero(mass >= max(mass.max() * 0.15, 1))
        if len(used) < BEND_STRIPS // 2:
            continue
        drops = [0.0]
        for a, b in zip(used, used[1:]):
            drops.append(drops[-1] + _drop(parts[a] - parts[a].mean(), parts[b] - parts[b].mean()))
        fit = np.polyfit(centres[used], drops, 3, w=mass[used])
        curve = np.polyval(fit, np.clip(np.arange(width), centres[used[0]], centres[used[-1]]))
        rows.append(top + band / 2)
        curves.append(curve - np.polyval(fit, width / 2))
    if not curves or np.abs(curves).max() < BEND_SMALLEST:
        return image
    curves = np.array(curves, np.float32)
    field = np.empty((height, width), np.float32)
    for column in range(width):
        field[:, column] = np.interp(np.arange(height), rows, curves[:, column])
    offsets = cv2.resize(field, (grey.shape[1], grey.shape[0])) / scale
    xs, ys = np.meshgrid(np.arange(grey.shape[1], dtype=np.float32), np.arange(grey.shape[0], dtype=np.float32))
    flat = cv2.remap(np.asarray(image), xs, ys + offsets.astype(np.float32), cv2.INTER_CUBIC,
                     borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(flat)


def page_outline(grey):
    """Return the corners of a sheet of paper photographed against a plain, darker background, else None.

    The corners are in the order top left, top right, bottom right, bottom left.
    """
    scale = OUTLINE_SIDE / max(grey.shape)
    small = cv2.GaussianBlur(cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), (5, 5), 0)
    bright = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    quad = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
    if len(quad) != 4 or not OUTLINE_SHARE[0] < cv2.contourArea(hull) / small.size < OUTLINE_SHARE[1]:
        return None
    sheet = np.zeros_like(small)
    cv2.fillConvexPoly(sheet, quad, 255)
    margin = np.ones((11, 11), np.uint8)
    inside, outside = cv2.erode(sheet, margin) > 0, cv2.dilate(sheet, margin) == 0
    if not outside.any() or np.median(small[inside]) - np.median(small[outside]) < OUTLINE_CONTRAST:
        return None
    if (cv2.Canny(small, 50, 150)[outside] > 0).mean() > OUTLINE_DETAIL:
        return None
    points = quad.reshape(4, 2).astype(np.float32) / scale
    total, difference = points.sum(axis=1), points[:, 0] - points[:, 1]
    return np.float32([points[total.argmin()], points[difference.argmax()], points[total.argmax()],
                       points[difference.argmin()]])


def straighten(image):
    """Return the sheet of paper in a photograph as a flat page, or None when the picture is not such a photograph."""
    corners = page_outline(np.asarray(image.convert("L")))
    if corners is None:
        return None
    top_left, top_right, bottom_right, bottom_left = corners
    width = max(np.linalg.norm(top_right - top_left), np.linalg.norm(bottom_right - bottom_left))
    height = max(np.linalg.norm(bottom_left - top_left), np.linalg.norm(bottom_right - top_right))
    scale = max(1.0, max(image.size) / max(width, height))
    size = (round(width * scale), round(height * scale))
    target = np.float32([[0, 0], [size[0], 0], [size[0], size[1]], [0, size[1]]])
    matrix = cv2.getPerspectiveTransform(corners, target)
    flat = cv2.warpPerspective(np.asarray(image), matrix, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(flat)


def black_and_white(grey):
    """Return a greyscale page as black text on white, judging each point against its surroundings."""
    return cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, WINDOW, WINDOW_OFFSET)


def _list_parts(text):
    """Return ("bullet" or "number", the text without its marker, its number) for a list line, else None."""
    match = BULLET.match(text)
    if match:
        return "bullet", text[match.end():], 1
    match = NUMBER.match(text)
    if match:
        return "number", text[match.end():], int(match.group(1))
    return None


def _join(lines):
    text = ""
    for line in lines:
        text += line if not text or text.endswith("-") else " " + line
    return text


def _spread(line):
    """Return the width of a line in pixels for each of its characters, not counting marks joined to a letter."""
    count = sum(not unicodedata.category(character).startswith(("M", "C")) for character in line.text)
    return (line.box[2] - line.box[0]) / max(count, 1)


def _paragraph_items(lines, points):
    """Return one item per paragraph, splitting off each list line."""
    groups = []
    for line in lines:
        starts_item = _list_parts(line.text) or MARKER.match(line.text)
        previous = groups[-1][-1] if groups else None
        if previous is None or starts_item or line.paragraph != previous.paragraph:
            groups.append([line])
        else:
            groups[-1].append(line)
    items = []
    for group in groups:
        box = (min(line.box[0] for line in group), min(line.box[1] for line in group),
               max(line.box[2] for line in group), max(line.box[3] for line in group))
        size = median(line.box[3] - line.box[1] for line in group) * points * SIZE_PER_HEIGHT
        spread = median(_spread(line) for line in group)
        confidence = sum(line.confidence for line in group) / len(group)
        parts = _list_parts(group[0].text)
        if parts:
            kind, first, start = parts
            texts = [first, *(line.text for line in group[1:])]
            items.append(Item(kind, box, _join(texts), size, spread, start=start, confidence=confidence, lines=[
                (text, line.confidence, line.numbers, line.styles[-len(text.split()):]) for text, line in zip(texts, group)]))
        else:
            items.append(Item("text", box, _join([line.text for line in group]), size, spread, confidence=confidence,
                              lines=[(line.text, line.confidence, line.numbers, line.styles) for line in group]))
    return items


def _settle_sizes(items, cell_sizes=()):
    """Give body paragraphs one text size and mark the short ones with larger letters as headings.

    cell_sizes holds the (size, letter width, characters) of the text lines in tables.
    """
    words = [item for item in items if item.kind in ("text", "bullet", "number")]
    if not words:
        return
    sizes = [(item.size, item.spread, len(item.text)) for item in words] + list(cell_sizes)
    body, spread = (median(size[part] for size in sizes for _ in range(max(size[2] // 20, 1))) for part in (0, 1))
    lists = [item for item in words if item.kind != "text"]
    left = min((item.box[0] for item in lists), default=0)
    for item in words:
        heading = (item.kind == "text" and item.size >= body * HEADING_SIZE and len(item.text) < 120
                   and item.spread >= spread * HEADING_SPREAD and item.confidence >= HEADING_SURE
                   and sum(map(str.isalpha, item.text)) >= HEADING_LETTERS)
        if heading:
            item.level = 1 if item.size >= body * LARGE_HEADING_SIZE else 2
        elif item.size >= body - SAME_SIZE:
            item.size = body
    for item in lists:
        item.level = 1 if item.box[0] - left > NEST_POINTS * 4 else 0


def _png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _place(items, extra):
    """Insert a table or picture before the first item below it that shares its width."""
    for index, other in enumerate(items):
        if other.box[1] >= extra.box[3] - 4 and other.box[0] < extra.box[2] and extra.box[0] < other.box[2]:
            items.insert(index, extra)
            return
    items.append(extra)


def _crosses(box, other):
    return box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]


def _english_share(lines):
    """Return the share of the letters in some lines that are English letters."""
    letters = [letter for line in lines for letter in line.text if letter.isalpha()]
    return sum(letter.isascii() for letter in letters) / max(len(letters), 1)


def _is_rim(box, size):
    """Return whether a box is a narrow strip along the edge of the page."""
    at_edge = min(box[:2]) <= 5 or box[2] >= size[0] - 5 or box[3] >= size[1] - 5
    return at_edge and min(box[2] - box[0], box[3] - box[1]) < max(size) * RIM_PICTURE


def _is_chart(grey, table, item):
    """Return whether a table without any clearly read text has a cell that is mostly filled with ink."""
    if any(sure >= CHART_TEXT and sum(map(str.isalnum, text)) > 1
           for texts, sureness in zip(item.rows, item.cells) for text, sure in zip(texts, sureness)):
        return False
    left, top, right, bottom = table.box
    paper = np.median(grey[top:bottom, left:right])
    return any((grey[table.rows[r]:table.rows[r + down], table.columns[c]:table.columns[c + across]] < paper * 0.85).mean() > 0.5
               for r, c, down, across in table.cells)


def _missed_lines(reader, readable, grey, lines, taken, dpi, languages):
    """Read the parts of a page that hold unread letters and return the lines that are read well enough."""
    found = []
    for number, box in enumerate(drawings.unread(grey, lines, taken, dpi), 1):
        part = [line for line in reader.read(readable.crop(box), languages, dpi, block=True)[0]
                if line.confidence >= AGAIN_SURE]
        if sum(len(line.text.split()) for line in part) < 2 and not any(line.confidence >= HEADING_SURE for line in part):
            continue
        left, top = box[:2]
        move = lambda inner: (inner[0] + left, inner[1] + top, inner[2] + left, inner[3] + top)
        for line in part:
            line.box, line.words = move(line.box), [(text, move(inner)) for text, inner in line.words]
            line.paragraph -= number * 1000
        found += part
    return found


def _without_stray_letters(lines, boxes):
    """Return the lines without the doubtful words that lie in the boxes of signatures, stamps, and logos.

    A line of more than MOST_STRAY words is a line of a paragraph and stays whole.
    """
    def outside(box):
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return not any(left <= x <= right and top <= y <= bottom for left, top, right, bottom in boxes)

    result = []
    for line in lines:
        words = [(text, box) for text, box in line.words or [(line.text, line.box)] if outside(box)]
        if line.confidence >= CLEAR_WORD or len(line.text.split()) > MOST_STRAY or len(words) == len(line.words or [line]):
            result.append(line)
        elif words:
            box = (min(box[0] for _, box in words), min(box[1] for _, box in words),
                   max(box[2] for _, box in words), max(box[3] for _, box in words))
            result.append(replace(line, text=" ".join(text for text, _ in words), box=box, words=words))
    return result


def _covered_cells(image, table, boxes):
    """Return the picture of each cell of a table that a drawing lies on, by (row, column)."""
    pictures = {}
    for r, c, down, across in table.cells:
        cell = table.columns[c], table.rows[r], table.columns[c + across], table.rows[r + down]
        for box in boxes:
            wide, high = min(cell[2], box[2]) - max(cell[0], box[0]), min(cell[3], box[3]) - max(cell[1], box[1])
            smaller = min((part[2] - part[0]) * (part[3] - part[1]) for part in (cell, box))
            if wide > 0 and high > 0 and wide * high >= smaller * COVERED_SHARE:
                pictures[r, c] = _png(image.crop(cell))
    return pictures


def _read_parts(reader, image, readable, tables, dpi, languages, few_dots):
    """Return the items of a levelled page, the model codes used, and the confidence of its text out of 100.

    A page enlarged from a scan of few dots, read as Hindi and English but holding little English, is read again as
    Hindi alone.
    """
    points = 72 / dpi
    formulas = [box for box in reader.formulas(image, languages, dpi)
                if not any(_crosses(box, table.box) for table in tables)]
    rest = np.array(readable)
    paper = np.median(rest[::8, ::8], axis=(0, 1))
    for box in [*(table.box for table in tables), *formulas]:
        rest[box[1]:box[3], box[0]:box[2]] = paper
    remaining = Image.fromarray(rest)
    lines, pictures = reader.read(remaining, languages, dpi)
    grey = np.asarray(image.convert("L"))
    missed = _missed_lines(reader, readable, grey, lines, [*(table.box for table in tables), *formulas], dpi, languages)
    cell_lines, tabled = [], []

    for table in tables:
        size = len(table.rows) - 1, len(table.columns) - 1
        cells, sureness = [[""] * size[1] for _ in range(size[0])], [[100.0] * size[1] for _ in range(size[0])]
        checks = {}
        for (r, c, _, _), picture in zip(table.cells, grid.cell_pictures(np.asarray(readable), table)):
            found = reader.read_cell(Image.fromarray(picture), languages, dpi)
            cell_lines += found
            numbers = [number for line in found for number in line.numbers]
            if numbers:
                checks[r, c] = numbers
            cells[r][c] = _join([line.text for line in found])
            sureness[r][c] = min((line.confidence for line in found), default=100.0)
        widths = [right - left for left, right in zip(table.columns, table.columns[1:])]
        tabled.append(Item("table", table.box, rows=cells, cells=sureness, checks=checks, spans=table.cells,
                           widths=widths))
    if few_dots and languages == "hin+eng" and _english_share([*lines, *missed, *cell_lines]) < LITTLE_ENGLISH:
        return _read_parts(reader, image, readable, tables, dpi, "hin", few_dots)
    kept = [(table, item) for table, item in zip(tables, tabled) if not _is_chart(grey, table, item)]
    drawn, covered = drawings.find(grey, [*lines, *missed], [table for table, _ in kept], dpi, formulas)
    small = [box for box in drawn if min(box[2] - box[0], box[3] - box[1]) <= SMALL_DRAWING_INCHES * dpi]
    lines, missed = _without_stray_letters(lines, small), _without_stray_letters(missed, small)
    for line, styles in zip([*lines, *missed], letters.styles(grey, [*lines, *missed])):
        line.styles = styles
    items = _paragraph_items(lines, points)
    for item in _paragraph_items(missed, points):
        _place(items, item)
    _settle_sizes(items, [((line.box[3] - line.box[1]) * points * SIZE_PER_HEIGHT, _spread(line), len(line.text))
                          for line in cell_lines])
    for table, item in kept:
        for other, boxes in covered:
            if other is table:
                item.covered = _covered_cells(image, table, boxes)
        _place(items, item)
    for box in formulas:
        _place(items, Item("formula", box, data=_png(image.crop(box))))
    pictures = [box for box in pictures if min(box[2] - box[0], box[3] - box[1]) * points > 20
                and not _is_rim(box, image.size) and not any(_crosses(box, other) for other in [*drawn, *(table.box for table, _ in kept)])]
    for box in [*drawn, *pictures]:
        _place(items, Item("picture", tuple(box), data=_png(image.crop(box))))
    text_lines = [*lines, *missed, *cell_lines]
    confidence = (sum(line.confidence * len(line.text) for line in text_lines)
                  / max(sum(len(line.text) for line in text_lines), 1))
    return items, languages, confidence


def read_page(reader, image, dpi, languages="", few_dots=False):
    """Return the upright page picture, its items in reading order, the model codes used, and if a table may be missing.

    With no languages given, a page read as English with low confidence is read again as Hindi and English, and the
    reading with the higher confidence is kept.
    """
    image = image.convert("RGB")
    flat = straighten(image)
    image = flat or image
    turn, script = reader.orientation(image)
    if turn:
        image = image.rotate(turn, expand=True)
    image = unbend(level(image))
    chosen = languages or reader.languages_for(script)
    grey = np.asarray(image.convert("L"))
    readable = Image.fromarray(black_and_white(grey)) if flat else image

    tables, missed, straighten_lines = grid.straight_tables(grey)
    if straighten_lines:
        image, readable = (Image.fromarray(straighten_lines(np.asarray(picture))) for picture in (image, readable))
    items, used, confidence = _read_parts(reader, image, readable, tables, dpi, chosen, few_dots)
    if not languages and used == "eng" and confidence < POOR_ENGLISH:
        second = _read_parts(reader, image, readable, tables, dpi, reader.languages_for(""), few_dots)
        if second[2] > confidence:
            items, used, confidence = second
    return image, items, used, missed
