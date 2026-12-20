"""Turn the picture of a page into paragraphs, list items, tables, and pictures."""
import io
import re
from dataclasses import dataclass, field
from statistics import median

import cv2
import numpy as np
from PIL import Image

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
POOR_ENGLISH = 65
BULLET = re.compile(r"^\s*[•●○◦▪■‣·*\-–—]\s+(?=\S)")
NUMBER = re.compile(r"^\s*([0-9]{1,3})[.)]\s+(?=\S)")
MARKER = re.compile(r"^\s*([०-९]{1,3}|[a-zA-Z])[.)]\s+(?=\S)")
NEST_POINTS = 14
CELL_INSET = 4
SIZE_PER_HEIGHT = 1.0
SAME_SIZE = 1.5
HEADING_SIZE = 1.2
OUTLINE_SIDE = 800
OUTLINE_SHARE = (0.4, 0.97)
OUTLINE_CONTRAST = 30
OUTLINE_DETAIL = 0.01
WINDOW = 51
WINDOW_OFFSET = 10


@dataclass
class Item:
    """One part of a page: "text", "bullet", "number", "table", "picture", or "formula", with its box in pixels."""

    kind: str
    box: tuple
    text: str = ""
    size: float = 0.0
    level: int = 0
    start: int = 1
    confidence: float = 100.0
    rows: list = field(default_factory=list)
    data: bytes = b""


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


def _positions(mask, axis, least):
    """Return the middle of each run of rows or columns whose line pixels cover at least this many points."""
    found = np.flatnonzero((mask > 0).sum(axis=axis) >= least)
    if not found.size:
        return []
    groups = np.split(found, np.flatnonzero(np.diff(found) > 3) + 1)
    return [int(group.mean()) for group in groups]


def ruled_tables(grey):
    """Return (box, column edges, row edges) for each table drawn with lines."""
    height, width = grey.shape
    ink = _ink(grey)
    across = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (width // 30, 1)))
    down = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, height // 60)))
    grid = cv2.dilate(across | down, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(grid)
    tables = []
    for index in range(1, count):
        x, y, w, h, _ = stats[index]
        if w < width * 0.2 or h < height * 0.02:
            continue
        own = labels[y:y + h, x:x + w] == index
        rows = _positions(across[y:y + h, x:x + w] * own, 1, w * 0.5)
        columns = _positions(down[y:y + h, x:x + w] * own, 0, h * 0.5)
        if len(rows) > 2 and len(columns) > 2:
            tables.append(((int(x), int(y), int(x + w), int(y + h)),
                           [int(x) + c for c in columns], [int(y) + r for r in rows]))
    return sorted(tables, key=lambda table: table[0][1])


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
        confidence = sum(line.confidence for line in group) / len(group)
        parts = _list_parts(group[0].text)
        if parts:
            kind, first, start = parts
            text = _join([first, *(line.text for line in group[1:])])
            items.append(Item(kind, box, text, size, start=start, confidence=confidence))
        else:
            items.append(Item("text", box, _join([line.text for line in group]), size, confidence=confidence))
    return items


def _settle_sizes(items):
    """Give body paragraphs one text size and mark the larger short ones as headings."""
    words = [item for item in items if item.kind in ("text", "bullet", "number")]
    if not words:
        return
    body = median(size for item in words for size in [item.size] * max(len(item.text) // 20, 1))
    lists = [item for item in words if item.kind != "text"]
    left = min((item.box[0] for item in lists), default=0)
    for item in words:
        heading = item.kind == "text" and item.size >= body * HEADING_SIZE and len(item.text) < 120
        if not heading and item.size >= body - SAME_SIZE:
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


def _read_parts(reader, image, readable, tables, dpi, languages, few_dots):
    """Return the items of a levelled page, the model codes used, and the confidence of its text out of 100.

    A page enlarged from a scan of few dots, read as Hindi and English but holding little English, is read again as
    Hindi alone.
    """
    points = 72 / dpi
    formulas = [box for box in reader.formulas(image, languages, dpi)
                if not any(_crosses(box, table) for table, _, _ in tables)]
    remaining = readable.copy()
    for box in [*(table for table, _, _ in tables), *formulas]:
        remaining.paste("white", box)
    lines, pictures = reader.read(remaining, languages, dpi)
    if few_dots and languages == "hin+eng" and _english_share(lines) < LITTLE_ENGLISH:
        languages = "hin"
        lines, pictures = reader.read(remaining, languages, dpi)
    items = _paragraph_items(lines, points)
    _settle_sizes(items)
    text_lines = list(lines)

    for box, columns, rows in tables:
        cells = []
        for top, bottom in zip(rows, rows[1:]):
            cells.append([])
            for left, right in zip(columns, columns[1:]):
                area = (left + CELL_INSET, top + CELL_INSET, right - CELL_INSET, bottom - CELL_INSET)
                found = []
                if area[2] > area[0] and area[3] > area[1]:
                    found, _ = reader.read(readable.crop(area), languages, dpi, block=True)
                    text_lines += found
                cells[-1].append(_join([line.text for line in found]))
        _place(items, Item("table", box, rows=cells))
    for box in formulas:
        _place(items, Item("formula", box, data=_png(image.crop(box))))
    for box in pictures:
        if min(box[2] - box[0], box[3] - box[1]) * points > 20:
            _place(items, Item("picture", box, data=_png(image.crop(box))))
    confidence = (sum(line.confidence * len(line.text) for line in text_lines)
                  / max(sum(len(line.text) for line in text_lines), 1))
    return items, languages, confidence


def read_page(reader, image, dpi, languages="", few_dots=False):
    """Return the upright page picture, its items in reading order, and the model codes used.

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
    if flat:
        grey = black_and_white(grey)
    readable = Image.fromarray(grey) if flat else image

    tables = ruled_tables(grey)
    items, used, confidence = _read_parts(reader, image, readable, tables, dpi, chosen, few_dots)
    if not languages and used == "eng" and confidence < POOR_ENGLISH:
        second = _read_parts(reader, image, readable, tables, dpi, reader.languages_for(""), few_dots)
        if second[2] > confidence:
            items, used, confidence = second
    return image, items, used
