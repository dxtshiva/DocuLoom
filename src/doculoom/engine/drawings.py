"""Find the charts, stamps, signatures, and other drawings on the picture of a page."""
from statistics import median

import cv2
import numpy as np

from doculoom.engine import grid

SCALE = 100
PAGE_INCHES = 11.7
LONG = 79
SHORT = 24
SHORT_OPEN = 17
NARROW = 0.08
DARKER = 0.12
DIMMEST = 0.75
SHARP = 0.07
OPEN = 0.32
SURE = 70
READ = 50
READ_ALONE = 60
CLOSE = 0.7
UNSURE = 40
TALL = 1.8
LEAST_LETTERS = 4


def _spread(first, second):
    """Return how far two boxes overlap across and down the page; the gap between them counts as less than nothing."""
    return tuple(min(first[i + 2], second[i + 2]) - max(first[i], second[i]) for i in (0, 1))


def _joined(first, second):
    return [*map(min, first[:2], second[:2]), *map(max, first[2:], second[2:])]


def _shared(box, others):
    """Return the share of a box that lies in the other boxes, which do not overlap each other."""
    overlaps = (_spread(box, other) for other in others)
    return sum(max(across, 0) * max(down, 0) for across, down in overlaps) / ((box[2] - box[0]) * (box[3] - box[1]))


def _side_by_side(first, second):
    """Return whether two pieces nearly touch, or stand next to each other at the same height or on the same level."""
    across, down = _spread(first, second)
    most = max(first[3] - first[1], second[3] - second[1])
    level = down > most * 0.5 or down > 0 and abs(first[3] - second[3]) < SCALE * 0.1
    return min(across, down) > -SCALE * 0.15 or down > 0 and across > -SCALE * (0.6 if level else 0.3)


def _is_rule(width, height, area):
    """Return whether a piece of ink of this size is one thin stroke along a straight or slightly bent line."""
    long, short = max(width, height), min(width, height)
    return SCALE * 0.35 <= long and short < SCALE * 0.3 and (
        short < long * 0.12 and area < long * SCALE * 0.06 or short < long * 0.25 and area < long * SCALE * 0.035)


def _parts(ink, sharp):
    """Return the (box, area) of each piece of ink that has clear edges and lies off the rim of the page."""
    height, width = ink.shape
    rim = SCALE // 10
    parts = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(ink, connectivity=8)[2][1:].tolist():
        if x < rim or y < rim or x + w > width - rim or y + h > height - rim or max(w, h) < SCALE * 0.2:
            continue
        if np.count_nonzero(sharp[y:y + h, x:x + w] & ink[y:y + h, x:x + w]) >= max(w, h):
            parts.append(([x, y, x + w, y + h], area))
    return parts


def _large(box, filled):
    """Return whether a box is large enough for a drawing, given the share of it that is ink."""
    width, height = box[2] - box[0], box[3] - box[1]
    return max(width, height) >= LONG and min(width, height) >= max(
        SHORT if filled >= OPEN else SHORT_OPEN, max(width, height) * NARROW)


def _is_drawn(box, area):
    """Return whether a piece of ink in a table is a drawing: large, and either open like a signature or very large."""
    width, height = box[2] - box[0], box[3] - box[1]
    filled = area / (width * height)
    return (_large(box, 1) and not _is_rule(width, height, area)
            and (filled < OPEN or min(width, height) >= SCALE))


def _merged(pieces):
    """Return the boxes of the drawings that the pieces belong to."""
    drawings = []
    for piece in pieces:
        while near := [box for box in drawings if _side_by_side(box, piece)]:
            for box in near:
                drawings.remove(box)
                piece = _joined(piece, box)
        drawings.append(piece)
    return drawings


def _with_labels(box, lines, tall):
    """Return the box widened to hold the short lines of text in and right around it."""
    near = SCALE * 0.2
    while True:
        wider = box
        for line in lines:
            x, y = (line.box[0] + line.box[2]) / 2, (line.box[1] + line.box[3]) / 2
            side = near * 2 if _count(line) <= 4 else 0
            beside = box[0] < x < box[2] or box[0] - side < line.box[2] and line.box[0] < box[2] + side
            if (beside and box[1] - near < y < box[3] + near and line.box[3] - line.box[1] < tall * 3
                    and line.box[2] - line.box[0] < (box[2] - box[0]) * 1.1
                    and sum(word[2] - word[0] for _, word in line.words) < (box[2] - box[0]) * 0.75):
                wider = _joined(wider, line.box)
        if wider == box:
            return box
        box = wider


def _scaled(line, factor):
    """Return the line with its boxes resized, and its own box as that of its words when these have none."""
    resize = lambda box: [value * factor for value in box]
    return type(line)(line.text, resize(line.box), line.confidence, line.paragraph,
                      [(text, resize(box)) for text, box in line.words or [(line.text, line.box)]])


def _count(line):
    return len(line.text.split())


def _factor(grey, dpi):
    return max(SCALE / dpi, SCALE * PAGE_INCHES / max(grey.shape))


def _ink(grey, factor):
    """Return the page made smaller by the factor: a mask of its ink, and one of its sharp edges."""
    small = cv2.resize(grey, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    paper = cv2.morphologyEx(small, cv2.MORPH_CLOSE, np.ones((SCALE // 2 | 1,) * 2, np.uint8))
    paper = np.maximum(cv2.blur(paper, (31, 31)), np.percentile(small, 80) * DIMMEST)
    light = paper.mean()
    sharp = cv2.morphologyEx(small, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > light * SHARP
    return (paper - small > light * DARKER).astype(np.uint8), sharp.astype(np.uint8)


def _area(box, margin):
    left, top, right, bottom = box
    return np.s_[max(int(top - margin), 0):int(bottom + margin) + 1, max(int(left - margin), 0):int(right + margin) + 1]


def unread(grey, lines, taken, dpi):
    """Return the boxes of the parts of a page that hold letters outside the lines that were read, by paragraph.

    taken holds the boxes to leave out.
    """
    factor = _factor(grey, dpi)
    ink, sharp = _ink(grey, factor)
    for box in [*taken, *(box for line in lines for _, box in line.words or [(line.text, line.box)])]:
        ink[_area([value * factor for value in box], 2)] = 0
    labels, parts = cv2.connectedComponentsWithStats(ink, connectivity=8)[1:3]
    edges = np.bincount(labels[(ink & sharp) > 0], minlength=len(parts))
    x, y, width, height, area = parts.T
    rim = SCALE // 10
    letters = ((height >= SCALE * 0.05) & (height <= SCALE * 0.4) & (width <= SCALE * 2.5) & (edges >= 4)
               & (np.minimum(x, y) > rim) & (x + width < ink.shape[1] - rim) & (y + height < ink.shape[0] - rim))
    letters[0] = False
    text = letters[labels].astype(np.uint8)
    joined = cv2.morphologyEx(text, cv2.MORPH_CLOSE, np.ones((22, 40), np.uint8))
    found = []
    for x, y, width, height, _ in cv2.connectedComponentsWithStats(joined, connectivity=8)[2][1:].tolist():
        part = np.s_[y:y + height, x:x + width]
        if width >= SCALE * 0.6 and len(np.unique(labels[part] * text[part])) > LEAST_LETTERS:
            box = (max(x - 6, 0), max(y - 6, 0), min(x + width + 6, ink.shape[1]), min(y + height + 6, ink.shape[0]))
            found.append(tuple(int(value / factor) for value in box))
    return sorted(found, key=lambda box: (box[1], box[0]))


def find(grey, lines, tables, dpi, taken=()):
    """Return the boxes of the drawings of a page, and (table, boxes) for each table that has drawings on it.

    A drawing is at least about 2 cm long on a page of A4 size. Its labels are in its box. lines holds the text read
    from the page outside the tables, and taken the boxes to leave out.
    """
    factor = _factor(grey, dpi)
    grey = grey.copy()
    for table in tables:
        left, top, right, bottom = table.box
        part = grey[top:bottom, left:right]
        part[grid.bare_lines(part, table)[1]] = np.median(part)
    ink, sharp = _ink(grey, factor)

    covered = []
    for table in tables:
        box = [value * factor for value in table.box]
        part = _area(box, 0)
        left, top = part[1].start, part[0].start
        drawn = [[round(value / factor) for value in (x0 + left, y0 + top, x1 + left, y1 + top)]
                 for (x0, y0, x1, y1), size in _parts(ink[part], sharp[part]) if _is_drawn((x0, y0, x1, y1), size)]
        if drawn:
            covered.append((table, drawn))
        ink[_area(box, 3)] = 0

    for box in taken:
        ink[_area([value * factor for value in box], 3)] = 0

    lines = [_scaled(line, factor) for line in lines if any(map(str.isalnum, line.text))]
    height = lambda box: box[3] - box[1]
    tall = median([height(line.box) for line in lines if line.confidence >= SURE] or [SCALE / 6])
    read = [line for line in lines if line.confidence >= (READ if _count(line) > 2 else READ_ALONE)
            or height(line.box) < tall * TALL and (_count(line) > 3 or _count(line) > 2 and line.confidence >= UNSURE)]
    for line in read:
        filled = sum(box[2] - box[0] for _, box in line.words) / max(line.box[2] - line.box[0], 1)
        plain = height(line.box) < tall * TALL and filled > CLOSE
        for box in [line.box] if plain else [box for _, box in line.words]:
            if height(box) < tall * (2.2 if line.confidence >= SURE else TALL):
                ink[_area(box, 2)] = 0

    sure = [box for line in lines if line.confidence >= SURE and _count(line) > 1 for _, box in line.words
            if height(box) < tall * 3]
    pieces, rules = [], []
    for box, size in _parts(cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)), sharp):
        width, deep = box[2] - box[0], box[3] - box[1]
        if _is_rule(width, deep, size):
            rules.append(box)
        elif min(width, deep) >= SCALE * (0.05 if max(width, deep) >= SCALE * 0.35 else 0.2):
            if deep >= tall * 2.5 or _shared(box, sure) < 0.5:
                pieces.append(box)

    prose = [line.box for line in read if _count(line) > 4 and height(line.box) < tall * TALL]
    found = []
    for box in _merged(pieces):
        for rule in rules:
            if (min(_spread(box, rule)) > -SCALE * 0.1 and rule[2] - rule[0] < (box[2] - box[0]) * 1.3
                    and height(rule) < height(box) * 1.6):
                box = _joined(box, rule)
        if _large(box, ink[box[1]:box[3], box[0]:box[2]].mean()) and _shared(box, prose) <= 0.3:
            found.append([round(value / factor) for value in _with_labels(box, lines, tall)])
    return sorted(found, key=lambda box: (box[1], box[0])), covered
