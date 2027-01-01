"""Read the text of a page picture with Tesseract, and English with RapidOCR too where Tesseract is doubtful."""
import os
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from doculoom.engine.kinds import ConversionError

PAGE_TIMEOUT = 300
SURE_TURN = 5.0
SURE_SCRIPT = 5.0
UNSURE_SCRIPT_LANGUAGE = "hin"
SECOND_BELOW = 90
SECOND_KEEPS = 0.9
SECOND_BOX_GROWTH = 0.8
SECOND_LANGUAGE = "eng"
READ_ORDER = {"hin+eng": "eng+hin"}
DIGIT = re.compile("[0-9]")
DEVANAGARI = re.compile("[\u0900-\u097f]")
SHORT_CELL_INCHES = 0.25
SMALLEST_MARK_INCHES = 0.04
INK_SHADE = 0.7
INK_SHARE = 0.0005
CELL_SCORE = 0.5
FORMULA_SCORE = 0.5
FORMULA_CLASS = 9
TEXT_SURE = 80
TEXT_WORDS = 4
LAYOUT_SIZE = (608, 800)
LAYOUT_STRIDES = (8, 16, 32, 64)
SCRIPT_LANGUAGES = {
    "Latin": "eng", "Devanagari": "hin", "Bengali": "ben", "Tamil": "tam", "Telugu": "tel", "Kannada": "kan",
    "Malayalam": "mal", "Gujarati": "guj", "Gurmukhi": "pan", "Oriya": "ori", "Cyrillic": "rus", "Greek": "ell",
    "Arabic": "ara", "Hebrew": "heb", "Han": "chi_sim", "Japanese": "jpn", "Hangul": "kor", "Korean": "kor",
    "Thai": "tha",
}


@dataclass
class Line:
    """One line of text, with its box in pixels from the top left.

    words holds the (text, box) of each word, numbers the numbers that two readings disagree on, and
    styles whether each word is (bold, italic), when that is known.
    """

    text: str
    box: tuple
    confidence: float
    paragraph: int
    words: list = field(default_factory=list)
    numbers: list = field(default_factory=list)
    styles: list = field(default_factory=list)


def _digits(text):
    return "".join(DIGIT.findall(text))


def _is_number(text):
    return len(DIGIT.findall(text)) >= 2 and not DEVANAGARI.search(text)


def _ink_box(image, dpi):
    """Return the box around the ink of a table cell, or None when it holds only paper."""
    import cv2
    import numpy as np

    if min(image.size) < SMALLEST_MARK_INCHES * dpi:
        return None
    grey = cv2.medianBlur(np.asarray(image.convert("L")), 5 if dpi >= 200 else 3)
    dark = grey < np.median(grey) * INK_SHADE
    if dark.sum() < dpi * dpi * INK_SHARE:
        return None
    xs, ys = np.flatnonzero(dark.any(0)), np.flatnonzero(dark.any(1))
    return int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1


def _data_folder():
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) / "ocr" if bundle else Path(__file__).resolve().parents[3] / "vendor" / "ocr"


def model_folder():
    """Return the folder that holds the language models."""
    folder = _data_folder() / "tessdata"
    if not (folder / "osd.traineddata").exists():
        raise ConversionError("The text recognition files are missing")
    return folder


def follow(guide, found):
    """Put (box, text, score) results into the reading order and paragraphs of the guide lines.

    A result's confidence is its own or that of its guide line, whichever is lower. Without guide lines the results are
    ordered from top to bottom.
    """
    placed = []
    for box, text, score in found:
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2

        def away(index):
            left, top, right, bottom = guide[index].box
            return max(left - x, 0, x - right) + max(top - y, 0, y - bottom), abs(y - (top + bottom) / 2)

        index = min(range(len(guide)), key=away) if guide else 0
        placed.append((index, 0 if guide else box[1], box, text, score * 100))
    lines, last = [], None
    for index, _, box, text, score in sorted(placed, key=lambda entry: (entry[0], entry[1], entry[2][0])):
        confidence = min(score, guide[index].confidence) if guide else score
        previous = lines[-1] if lines else None
        if guide and index == last and min(box[3], previous.box[3]) - max(box[1], previous.box[1]) > (box[3] - box[1]) / 2:
            previous.text += " " + text
            previous.box = (min(previous.box[0], box[0]), min(previous.box[1], box[1]),
                            max(previous.box[2], box[2]), max(previous.box[3], box[3]))
            previous.confidence = min(previous.confidence, confidence)
        else:
            lines.append(Line(text, box, confidence, guide[index].paragraph if guide else len(lines)))
        last = index
    return lines


def _widen(image, boxes):
    """Widen each box to the whole of any ink it cuts, where ink that lies close together counts as one.

    Ink more than three times as tall as the box is left out.
    """
    import cv2
    import numpy as np

    grey = np.asarray(image.convert("L"))
    ink = cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 51, 15)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((9, 41), np.uint8)))
    widened = []
    for x0, y0, x1, y1 in boxes:
        left, top, right, bottom = x0, y0, x1, y1
        for index in np.unique(labels[max(y0, 0):y1, max(x0, 0):x1]):
            x, y, width, height, _ = stats[index]
            if index and height < 3 * (y1 - y0):
                left, top, right, bottom = min(left, x), min(top, y), max(right, x + width), max(bottom, y + height)
        widened.append((int(max(left, 0)), int(max(top, 0)), int(min(right, image.width)), int(min(bottom, image.height))))
    return widened


def _without_text(image, box, lines):
    """Return the parts of a box that are left once its lines of ordinary text are taken out.

    A line is ordinary text when it is read with confidence and has several words. A part is kept when its ink is nearly
    as tall as a line of that text or taller.
    """
    import numpy as np

    def words(text):
        return sum(len(word) > 1 and any(letter.isalpha() for letter in word) for word in text.split())

    ordinary = [line for line in lines if line.confidence >= TEXT_SURE and words(line.text) >= TEXT_WORDS]
    if not ordinary:
        return [box]
    height = np.median([line.box[3] - line.box[1] for line in ordinary])
    free = np.ones(box[3] - box[1], bool)
    for line in ordinary:
        free[max(line.box[1] - box[1] - 4, 0):max(line.box[3] - box[1] + 4, 0)] = False
    inked = (np.asarray(image.crop(box).convert("L")) < 128).any(axis=1) & free
    parts, start = [], None
    for row, here in enumerate([*free, False]):
        if here and start is None:
            start = row
        elif not here and start is not None:
            rows = np.flatnonzero(inked[start:row])
            if rows.size and rows[-1] - rows[0] > 0.8 * height:
                parts.append((box[0], box[1] + start + int(rows[0]), box[2], box[1] + start + int(rows[-1]) + 1))
            start = None
    return parts


class Reader:
    """Holds the recognition engines for one conversion.

    Tesseract cannot open a model folder with non-ASCII characters in its path, so the models it needs are then copied
    into a private folder under the shared user folder.
    """

    def __init__(self, folder):
        self.source = Path(folder)
        self.folder = self.source
        self.copies = None
        self.apis = {}
        self.second = None
        self.layout = None

    def close(self):
        for api in self.apis.values():
            api.End()
        self.apis.clear()
        self.second = None
        self.layout = None
        if self.copies:
            shutil.rmtree(self.copies, ignore_errors=True)
            self.copies = None

    def available(self):
        """Return the codes of the installed language models."""
        return sorted(path.stem for path in self.source.glob("*.traineddata") if path.stem != "osd")

    def _api(self, languages, mode):
        import tesserocr

        languages = READ_ORDER.get(languages, languages)
        key = (languages, mode)
        if key not in self.apis:
            if not str(self.source).isascii():
                if not self.copies:
                    self.copies = tempfile.mkdtemp(prefix="doculoom-ocr-", dir=os.environ.get("PUBLIC"))
                    self.folder = Path(self.copies)
                for code in languages.split("+"):
                    target = self.folder / f"{code}.traineddata"
                    if not target.exists():
                        shutil.copyfile(self.source / target.name, target)
            try:
                self.apis[key] = tesserocr.PyTessBaseAPI(path=str(self.folder), lang=languages, psm=mode)
            except RuntimeError as exc:
                raise ConversionError("Text recognition could not start") from exc
        return self.apis[key]

    def orientation(self, image):
        """Return the turn in degrees that makes the page upright, and the script name.

        The turn is 0 and the name empty where Tesseract is not sure of them.
        """
        import tesserocr

        api = self._api("osd", tesserocr.PSM.OSD_ONLY)
        api.SetImage(image)
        found = api.DetectOrientationScript()
        if not found:
            return 0, ""
        turn = found["orient_deg"] if found["orient_conf"] >= SURE_TURN else 0
        return turn, found["script_name"] if found["script_conf"] >= SURE_SCRIPT else ""

    def languages_for(self, script):
        """Return the model codes used for a page written in a script."""
        codes = [SCRIPT_LANGUAGES.get(script, UNSURE_SCRIPT_LANGUAGE), "eng"]
        installed = self.available()
        return "+".join(dict.fromkeys(code for code in codes if code in installed)) or "eng"

    def read(self, image, languages, dpi, block=False):
        """Return the lines of a picture in reading order, and the boxes of the pictures inside it.

        A whole English page that Tesseract is doubtful about is also read by RapidOCR, whose text is used when it has
        nearly as many characters or more. On other pages RapidOCR reads the numbers again.
        """
        lines, pictures = self._first(image, languages, dpi, block)
        if block or languages != SECOND_LANGUAGE:
            self._check_numbers(image, lines)
            return lines, pictures
        characters = sum(len(line.text) for line in lines)
        if characters and sum(line.confidence * len(line.text) for line in lines) / characters >= SECOND_BELOW:
            self._check_numbers(image, lines)
            return lines, pictures
        found = self._second(image)
        if found and sum(len(text) for _, text, _ in found) >= SECOND_KEEPS * characters:
            return follow(lines, found), pictures
        self._check_numbers(image, lines)
        return lines, pictures

    def read_cell(self, image, languages, dpi):
        """Return the lines of a table cell, none for an empty one. One line without Hindi is read by RapidOCR."""
        box = _ink_box(image, dpi)
        if not box:
            return []
        lines, _ = self.read(image, languages, dpi, block=True)
        if len(lines) > 1 or DEVANAGARI.search("".join(line.text for line in lines)):
            return lines
        if not SMALLEST_MARK_INCHES * dpi <= box[3] - box[1] <= SHORT_CELL_INCHES * dpi:
            return lines
        text, score = self._read_strip(image, box)
        if not text or score < CELL_SCORE:
            return lines
        numbers = [word for word in text.split() if DIGIT.search(word)] if any(line.numbers for line in lines) else []
        return [Line(text, box, score * 100, 1, numbers=numbers)]

    def _check_numbers(self, image, lines):
        """Read each number of the lines again with RapidOCR, and use its reading where the digits differ."""
        for line in lines:
            place = 0
            for word, box in line.words:
                start = line.text.find(word, place)
                if start < 0:
                    continue
                place = start + len(word)
                if not _is_number(word):
                    continue
                again = self._read_strip(image, box)[0].replace(" ", "")
                if _digits(again) == _digits(word):
                    continue
                if _is_number(again) or (again.isalnum() and DIGIT.search(again)):
                    line.text = line.text[:start] + again + line.text[place:]
                    place = start + len(again)
                    word = again
                line.numbers.append(word)

    def _read_strip(self, image, box):
        """Return RapidOCR's (text, score) for the line of text in a box of a picture."""
        import numpy as np

        edge = 10
        strip = image.crop((max(box[0] - edge, 0), max(box[1] - edge, 0), min(box[2] + edge, image.width),
                            min(box[3] + edge, image.height)))
        result = self._rapid()(np.asarray(strip.convert("RGB"))[..., ::-1].copy(), use_det=False, use_cls=False,
                               use_rec=True)
        texts = getattr(result, "txts", None)
        return (texts[0].strip(), float(result.scores[0])) if texts else ("", 0.0)

    def _rapid(self):
        """Return the RapidOCR engine."""
        from rapidocr.main import RapidOCR

        if not self.second:
            folder = _data_folder() / "rapid"
            detection = folder / "ch_PP-OCRv5_det_mobile.onnx"
            recognition = folder / "en_PP-OCRv5_rec_mobile.onnx"
            if not (detection.exists() and recognition.exists()):
                raise ConversionError("The text recognition files are missing")
            self.second = RapidOCR(params={
                "Det.model_path": str(detection), "Rec.model_path": str(recognition),
                "Det.unclip_ratio": SECOND_BOX_GROWTH, "Global.use_cls": False, "Global.log_level": "error"})
        return self.second

    def _second(self, image):
        """Return the (box, text, score) results of RapidOCR for a picture."""
        import numpy as np

        pixels = np.asarray(image.convert("RGB"))[..., ::-1].copy()
        result = self._rapid()(pixels, use_det=True, use_cls=False, use_rec=True)
        if getattr(result, "boxes", None) is None:
            return []
        found = []
        for corners, text, score in zip(result.boxes, result.txts, result.scores):
            xs, ys = [point[0] for point in corners], [point[1] for point in corners]
            found.append(((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))), text, float(score)))
        return found

    def formulas(self, image, languages, dpi):
        """Return the boxes of the formulas in a page picture, leaving out lines that read as ordinary text."""
        import cv2
        import numpy as np

        if not self.layout:
            import onnxruntime

            model = _data_folder() / "layout" / "layout_cdla.onnx"
            if not model.exists():
                raise ConversionError("The text recognition files are missing")
            self.layout = onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        small = cv2.resize(np.asarray(image.convert("RGB"))[..., ::-1], LAYOUT_SIZE).astype(np.float32) / 255
        small = (small - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])
        outputs = self.layout.run(None, {"image": small.transpose(2, 0, 1)[None]})
        boxes, scores = [], []
        # The model gives class scores for each stride, then the spread of each box edge's distance for each stride.
        for stride, score, spread in zip(LAYOUT_STRIDES, outputs[:4], outputs[4:]):
            chosen = np.flatnonzero(score[0][:, FORMULA_CLASS] > FORMULA_SCORE)
            if not chosen.size:
                continue
            across = LAYOUT_SIZE[0] // stride
            centres = np.stack(((chosen % across + 0.5) * stride, (chosen // across + 0.5) * stride), axis=1)
            raw = spread[0][chosen].reshape(len(chosen), 4, -1)
            weights = np.exp(raw - raw.max(axis=2, keepdims=True))
            distance = weights / weights.sum(axis=2, keepdims=True) @ np.arange(raw.shape[2]) * stride
            corners = np.concatenate((centres - distance[:, :2], centres + distance[:, 2:]), axis=1)
            corners *= np.tile([image.width / LAYOUT_SIZE[0], image.height / LAYOUT_SIZE[1]], 2)
            boxes += corners.tolist()
            scores += score[0][chosen, FORMULA_CLASS].tolist()
        if not boxes:
            return []
        sized = [[x0, y0, x1 - x0, y1 - y0] for x0, y0, x1, y1 in boxes]
        kept = cv2.dnn.NMSBoxes(sized, scores, FORMULA_SCORE, 0.5)
        parts = []
        for box in _widen(image, [tuple(round(value) for value in boxes[index]) for index in np.array(kept).flatten()]):
            lines, _ = self._first(image.crop(box), languages, dpi, True)
            for line in lines:
                line.box = (line.box[0] + box[0], line.box[1] + box[1], line.box[2] + box[0], line.box[3] + box[1])
            parts += _without_text(image, box, lines)
        return parts

    def _first(self, image, languages, dpi, block):
        """Return Tesseract's lines of a picture and the boxes of the pictures inside it."""
        import tesserocr

        api = self._api(languages, tesserocr.PSM.SINGLE_BLOCK if block else tesserocr.PSM.AUTO)
        api.SetImage(image)
        api.SetSourceResolution(dpi)
        if not api.Recognize(PAGE_TIMEOUT * 1000):
            raise ConversionError("Reading a page took too long")
        lines, pictures, paragraph = [], [], 0
        iterator = api.GetIterator()
        level, word_level = tesserocr.RIL.TEXTLINE, tesserocr.RIL.WORD
        pictures_types = (tesserocr.PT.FLOWING_IMAGE, tesserocr.PT.HEADING_IMAGE, tesserocr.PT.PULLOUT_IMAGE)
        line = None
        for item in tesserocr.iterate_level(iterator, word_level) if iterator else ():
            if item.BlockType() in pictures_types:
                box = item.BoundingBox(tesserocr.RIL.BLOCK)
                if box and box not in pictures:
                    pictures.append(box)
                continue
            if item.IsAtBeginningOf(level):
                paragraph += item.IsAtBeginningOf(tesserocr.RIL.PARA)
                line = None
                try:
                    text = item.GetUTF8Text(level).strip()
                except RuntimeError:
                    continue
                if text:
                    line = Line(text, item.BoundingBox(level), item.Confidence(level), paragraph)
                    lines.append(line)
            if line:
                try:
                    line.words.append((item.GetUTF8Text(word_level).strip(), item.BoundingBox(word_level)))
                except RuntimeError:
                    continue
        return lines, pictures
