"""Tell bold and italic words on the picture of a page by the width of their strokes and their slant."""
import re
from statistics import median

import cv2
import numpy as np

DEVANAGARI = re.compile(r"[\u0900-\u097f]")
STEMS = frozenset("bdfhijklmnpqrtuBDEFHIJKLMNPRTU")
SLANTS = range(-8, 29, 2)
ITALIC = 10
CLEAR = 1.35
SAME_HEIGHT = 0.25
BOLD = 1.14
STEADY = 0.03
LEAST_WORDS = 12
SMALLEST = 12
LEAST_INK = 60
SURE = 70
SHORT_WORD = 2
LEAST_HINDI = 3


def _strokes(grey, box):
    """Return the width of the strokes of a word in pixels and its slant in degrees, or None for too little ink."""
    left, top, right, bottom = map(int, box)
    part = grey[max(top - 2, 0):bottom + 2, max(left - 2, 0):right + 2]
    if min(part.shape) < SMALLEST:
        return None
    part = cv2.resize(part, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    ink = (part < (np.percentile(part, 95) / 2 + np.percentile(part, 5) / 2)).astype(np.uint8)
    if ink.sum() < LEAST_INK:
        return None
    inside = cv2.distanceTransform(cv2.copyMakeBorder(ink, 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 3)
    height, width = ink.shape
    upright = []
    for slant in SLANTS:
        lean = np.tan(np.radians(slant))
        columns = cv2.warpAffine(ink, np.float32([[1, lean, 0], [0, 1, 0]]), (width + int(height * 0.6), height)).sum(0, dtype=float)
        upright.append(float((np.diff(columns) ** 2).sum()))
    best = int(np.argmax(upright))
    clear = upright[best] > upright[SLANTS.index(0)] * CLEAR
    return 2 * float(inside[inside > 0].mean()), SLANTS[best] if clear else 0


def styles(grey, lines):
    """Return (bold, italic) for each word of each line; the list of a line is empty where that cannot be told.

    The strokes of a word are compared with those usual on the page for its script and height. Nothing is told on a page
    where the strokes of ordinary words differ much, as on a poor photograph. Some words are told by the words next to
    them: whether one without an upright stroke, such as "was", is italic, and whether a number, a single letter, or a
    Hindi word of one or two letters is bold.
    """
    heights = [max([box[3] - box[1] for _, box in line.words] or [1]) for line in lines]
    body = median(height for height, line in zip(heights, lines) for _ in line.words or [None]) if lines else 1
    words = []
    for line, height in zip(lines, heights):
        scale = height / body if height > body * (1 + SAME_HEIGHT) else 1
        for text, box in line.words:
            found = _strokes(grey, box) if len(text) >= SHORT_WORD and line.confidence >= SURE else None
            words.append((text, bool(DEVANAGARI.search(text)), found and found[0] / scale, found and found[1]))
    usual, upright = {}, {}
    for script in (False, True):
        widths = [width for _, own, width, _ in words if own == script and width]
        if len(widths) >= LEAST_WORDS:
            low, middle = np.percentile(widths, [25, 50])
            if middle - low <= middle * STEADY:
                usual[script] = middle
                upright[script] = median(slant for _, own, _, slant in words if own == script and slant is not None)
    told = []
    for text, script, width, slant in words:
        clear = width is not None and script in usual
        enough = sum(map(str.isalpha, text)) >= (LEAST_HINDI if script else 1)
        told.append([width > usual[script] * BOLD if clear and enough else None,
                     slant - upright[script] >= ITALIC if clear and (script or not STEMS.isdisjoint(text)) else None])
    told, result = iter(told), []
    for line in lines:
        parts = [next(told) for _ in line.words]
        for index, part in enumerate(parts):
            for kind in (0, 1):
                if part[kind] is None:
                    near = parts[max(index - 1, 0):index] + parts[index + 1:index + 2]
                    part[kind] = bool(near) and all(other[kind] for other in near)
        result.append([(bool(bold), bool(italic)) for bold, italic in parts])
    return result if usual else [[] for _ in lines]
