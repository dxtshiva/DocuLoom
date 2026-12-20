"""Decide whether the text layer of a PDF page can be used."""
import re
import unicodedata

CHECK_DPI = 50
SCAN_PICTURE = 0.85
MOST_UNREADABLE = 0.1
MOST_MISPLACED = 0.03
MOST_VOWELLESS = 0.3
MOST_SYMBOLS = 0.5
MOST_UNCOVERED = 0.5
FEWEST_WORDS = 10
INK = 140
LATIN_WORD = re.compile(r"[A-Za-z]{4,}")
VOWEL = re.compile(r"[AEIOUYaeiouy]")


def _unreadable(char):
    return char == "�" or unicodedata.category(char) in ("Co", "Cn", "Cc")


def garbled(text):
    """Return why extracted text does not read as text, or an empty string."""
    text = re.sub(r"\(cid:\d+\)", "�", text)
    marks = [char for char in text if not char.isspace()]
    if not marks:
        return "no text layer"
    if sum(map(_unreadable, marks)) > len(marks) * MOST_UNREADABLE:
        return "the text layer has unreadable characters"
    words = text.split()
    if len(words) >= FEWEST_WORDS:
        misplaced = sum(unicodedata.category(word[0]).startswith("M") for word in words)
        if misplaced > len(words) * MOST_MISPLACED:
            return "the letters in the text layer are out of order"
        latin = LATIN_WORD.findall(text)
        if len(latin) >= FEWEST_WORDS and sum(not VOWEL.search(word) for word in latin) > len(latin) * MOST_VOWELLESS:
            return "the text layer does not form words"
    if sum(unicodedata.category(char)[0] not in "LMN" for char in marks) > len(marks) * MOST_SYMBOLS:
        return "the text layer is mostly symbols"
    return ""


def _uncovered_ink(page):
    """Return the share of the dark points of a page that no character of its text layer lies on."""
    image = page.to_image(resolution=CHECK_DPI).original.convert("L")
    dark = image.point(lambda value: 255 if value < INK else 0)
    total = dark.histogram()[255]
    if not total:
        return 0.0
    scale, left, top = CHECK_DPI / 72, page.bbox[0], page.bbox[1]
    for char in page.chars:
        box = (int((char["x0"] - left) * scale) - 2, int((char["top"] - top) * scale) - 2,
               int((char["x1"] - left) * scale) + 3, int((char["bottom"] - top) * scale) + 3)
        box = (max(box[0], 0), max(box[1], 0), min(box[2], dark.width), min(box[3], dark.height))
        if box[0] < box[2] and box[1] < box[3]:
            dark.paste(0, box)
    return dark.histogram()[255] / total


def why_ocr(page):
    """Return why a pdfplumber page has to be read with OCR, or an empty string when its text can be used."""
    reason = garbled(page.extract_text() or "")
    if reason:
        return reason
    area = page.width * page.height
    scanned = any(picture["width"] * picture["height"] > SCAN_PICTURE * area for picture in page.images)
    if scanned and _uncovered_ink(page) > MOST_UNCOVERED:
        return "most of the page is a picture the text layer does not cover"
    return ""
