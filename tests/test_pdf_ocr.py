import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont

from doculoom.engine import grid, ocr, scan, textlayer
from doculoom.engine.kinds import ConversionError
from doculoom.engine.word import pdf_to_docx

try:
    ocr.model_folder()
    MODELS = True
except ConversionError:
    MODELS = False
needs_models = pytest.mark.skipif(not MODELS, reason="text recognition models are not installed")


def page_picture(angle=0, table=False):
    image = Image.new("RGB", (2480, 3508), "white")
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype("arial.ttf", 80)
    body = ImageFont.truetype("arial.ttf", 46)
    draw.text((250, 250), "Quarterly Report", font=title, fill="black")
    draw.text((250, 450), "The river was quiet in the early morning and the boats", font=body, fill="black")
    draw.text((250, 510), "waited beside the old wooden landing for passengers.", font=body, fill="black")
    for row, words in enumerate(("Bring the blue folder", "Check the final total", "Send it before noon")):
        draw.text((300, 700 + row * 80), f"{row + 1}. {words}", font=body, fill="black")
    if table:
        for y in (1100, 1200, 1300, 1400):
            draw.line((250, y, 2200, y), fill="black", width=4)
        for x in (250, 900, 1550, 2200):
            draw.line((x, 1100, x, 1400), fill="black", width=4)
        for row, cells in enumerate((("Name", "City", "Amount"), ("Asha", "Pune", "420"), ("Ravi", "Delhi", "915"))):
            for column, value in enumerate(cells):
                draw.text((280 + column * 650, 1120 + row * 100), value, font=body, fill="black")
    return image.rotate(angle, expand=False, fillcolor="white", resample=Image.Resampling.BICUBIC) if angle else image


def scanned_pdf(path, image):
    image.save(path, "PDF", resolution=300)
    return path


@pytest.mark.parametrize("text, reason", [
    ("The quick brown fox jumps over the lazy dog and runs far away today.", ""),
    ("", "no text layer"),
    ("�" * 20, "the text layer has unreadable characters"),
    ("(cid:3)(cid:4)(cid:5) (cid:9)(cid:7)", "the text layer has unreadable characters"),
    ("िकताब ािदन िमत्र ाघर िसर िफर " * 3, "the letters in the text layer are out of order"),
    ("qwrt pfgh jklm nbvc xzsd rtpq wsdf ghjk lmnb vcxz " * 2, "the text layer does not form words"),
    ("#$% &*( )!@ ^~| <>? {}[ ]+= #$% &*( )!@ ^~|", "the text layer is mostly symbols"),
])
def test_garbled_text_is_recognised(text, reason):
    assert textlayer.garbled(text) == reason


@pytest.mark.parametrize("line, parts", [
    ("• Apples", ("bullet", "Apples", 1)),
    ("- Pears", ("bullet", "Pears", 1)),
    ("3. Third step", ("number", "Third step", 3)),
    ("2019. That year", None),
    ("Plain sentence.", None),
])
def test_list_lines_are_split_from_their_markers(line, parts):
    assert scan._list_parts(line) == parts


def test_skew_of_a_turned_page_is_found():
    import numpy as np

    grey = np.asarray(page_picture(angle=2.0).convert("L"))
    assert scan.skew_angle(grey) == pytest.approx(-2.0, abs=0.3)


def test_ruled_table_is_found_with_its_cells():
    import numpy as np

    (table,), missed = grid.ruled_tables(np.asarray(page_picture(table=True).convert("L")))
    assert len(table.columns) == 4 and len(table.rows) == 4 and len(table.cells) == 9 and not missed


@needs_models
def test_scanned_page_becomes_editable_text_lists_and_table(tmp_path):
    pdf = scanned_pdf(tmp_path / "scan.pdf", page_picture(angle=1.2, table=True))
    note = pdf_to_docx(pdf, tmp_path / "out.docx")
    document = Document(tmp_path / "out.docx")
    text = " ".join(paragraph.text for paragraph in document.paragraphs)
    assert "Quarterly Report" in text
    assert "boats waited beside the old wooden landing" in text
    numbered = [p.text for p in document.paragraphs if p.style.name == "List Number"]
    assert numbered == ["Bring the blue folder", "Check the final total", "Send it before noon"]
    assert [[cell.text for cell in row.cells] for row in document.tables[0].rows] == [
        ["Name", "City", "Amount"], ["Asha", "Pune", "420"], ["Ravi", "Delhi", "915"]]
    assert not document.inline_shapes
    assert "Text recognition read 1 of 1 pages" in note


@needs_models
def test_upside_down_page_is_turned_before_reading(tmp_path):
    pdf = scanned_pdf(tmp_path / "scan.pdf", page_picture().rotate(180))
    pdf_to_docx(pdf, tmp_path / "out.docx")
    assert "Quarterly Report" in " ".join(p.text for p in Document(tmp_path / "out.docx").paragraphs)


@needs_models
def test_models_in_a_non_ascii_folder_are_copied_and_removed(tmp_path):
    import shutil

    folder = tmp_path / "मॉडल"
    folder.mkdir()
    for name in ("eng", "osd"):
        shutil.copyfile(ocr.model_folder() / f"{name}.traineddata", folder / f"{name}.traineddata")
    reader = ocr.Reader(folder)
    lines, _ = reader.read(page_picture(), "eng", 300)
    copies = reader.folder
    reader.close()
    assert any("Quarterly Report" in line.text for line in lines)
    assert str(copies).isascii() and not copies.exists()


def test_hindi_run_gets_complex_script_font_and_language(tmp_path):
    from doculoom.engine.word import _add_runs

    document = Document()
    paragraph = document.add_paragraph()
    _add_runs(paragraph, [["नमस्ते दुनिया", (False, False, 12)]])
    xml = paragraph.runs[0]._element.xml
    assert 'w:cs="Nirmala UI"' in xml and '<w:szCs w:val="24"' in xml and 'w:bidi="hi-IN"' in xml


def test_convert_page_offers_recognition_settings_for_word_only():
    from doculoom.ui.convert_page import ConvertPage

    page = ConvertPage()
    page.format.setCurrentIndex(page.format.findData("docx"))
    assert not page.language.isHidden() and not page.force_ocr.isHidden()
    assert page.language.text() == "Automatic" and page.options().ocr_languages == ""
    for action in page.languages:
        action.setChecked(True)
    page.force_ocr.setChecked(True)
    assert page.options().ocr_languages == "hin+eng" and page.options().ocr_force
    page.format.setCurrentIndex(page.format.findData("pdf"))
    assert page.language.isHidden() and page.force_ocr.isHidden()


@pytest.mark.parametrize("orient_conf, script, script_conf, turn, languages", [
    (20.0, "Latin", 12.0, 180, "eng"),
    (20.0, "Devanagari", 50.0, 180, "hin+eng"),
    (3.3, "Arabic", 0.7, 0, "hin+eng"),
])
def test_unsure_orientation_and_script_are_not_trusted(monkeypatch, tmp_path, orient_conf, script, script_conf, turn,
                                                       languages):
    class Detector:
        def SetImage(self, image):
            pass

        def DetectOrientationScript(self):
            return {"orient_deg": 180, "orient_conf": orient_conf, "script_name": script, "script_conf": script_conf}

    for code in ("eng", "hin"):
        (tmp_path / f"{code}.traineddata").write_bytes(b"")
    reader = ocr.Reader(tmp_path)
    monkeypatch.setattr(reader, "_api", lambda codes, mode: Detector())
    found_turn, name = reader.orientation(Image.new("RGB", (10, 10)))
    assert found_turn == turn and reader.languages_for(name) == languages


def photographed(page):
    import cv2
    import numpy as np

    width, height = page.size
    source = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    target = np.float32([[260, 190], [2500, 330], [2420, 3420], [180, 3330]])
    matrix = cv2.getPerspectiveTransform(source, target)
    desk = (120, 110, 90)
    return Image.fromarray(cv2.warpPerspective(np.asarray(page), matrix, (2700, 3600), borderValue=desk))


def test_photographed_page_is_cut_out_and_flattened():
    flat = scan.straighten(photographed(page_picture()))
    assert flat is not None
    assert flat.width / flat.height == pytest.approx(2480 / 3508, rel=0.05)


def test_page_with_a_dark_heading_band_is_not_cut():
    image = page_picture()
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 2480, 420), fill=(30, 40, 90))
    font = ImageFont.truetype("arial.ttf", 120)
    for row in range(2):
        draw.text((200, 60 + row * 180), "ANNUAL REPORT OF THE RIVER TRUST", font=font, fill="white")
    assert scan.straighten(image) is None
    assert scan.straighten(page_picture()) is None


@needs_models
def test_photographed_page_is_read(tmp_path):
    pdf = scanned_pdf(tmp_path / "photo.pdf", photographed(page_picture()))
    pdf_to_docx(pdf, tmp_path / "out.docx")
    text = " ".join(p.text for p in Document(tmp_path / "out.docx").paragraphs)
    assert "boats waited beside the old wooden landing" in text


def test_second_engine_text_follows_the_reading_order_of_the_first():
    guide = [ocr.Line("left one", (100, 100, 900, 140), 80, 1), ocr.Line("left two", (100, 150, 900, 190), 60, 1),
             ocr.Line("right one", (1100, 100, 1900, 140), 90, 2)]
    found = [((1100, 98, 1900, 142), "Right one", 0.99), ((100, 148, 900, 192), "Left two", 0.97),
             ((520, 98, 900, 142), "one", 0.95), ((100, 98, 480, 142), "Left", 0.75)]
    lines = ocr.follow(guide, found)
    assert [(line.text, line.paragraph) for line in lines] == [("Left one", 1), ("Left two", 1), ("Right one", 2)]
    assert [line.confidence for line in lines] == [75, 60, 90]
    assert [line.text for line in ocr.follow([], found)] == ["Left", "one", "Right one", "Left two"]


@pytest.mark.parametrize("confidence, second, languages, block, expected", [
    (95, "Second reading", "eng", False, "First reading"),
    (60, "Second reading", "eng", False, "Second reading"),
    (60, "Second reading", "hin+eng", False, "First reading"),
    (60, "Second", "eng", False, "First reading"),
    (60, "Second reading", "ben+eng", False, "First reading"),
    (60, "Second reading", "eng", True, "First reading"),
])
def test_second_engine_is_used_only_on_doubtful_pages(monkeypatch, tmp_path, confidence, second, languages, block,
                                                      expected):
    reader = ocr.Reader(tmp_path)
    box = (10, 10, 500, 50)
    monkeypatch.setattr(reader, "_first", lambda *args: ([ocr.Line("First reading", box, confidence, 1)], []))
    monkeypatch.setattr(reader, "_second", lambda image: [(box, second, 0.99)])
    lines, _ = reader.read(Image.new("RGB", (600, 100)), languages, 300, block=block)
    assert [line.text for line in lines] == [expected]


@needs_models
def test_second_engine_reads_a_page():
    reader = ocr.Reader(ocr.model_folder())
    found = reader._second(page_picture())
    reader.close()
    assert any("Quarterly Report" in text for _, text, _ in found)


def dense_page():
    image = Image.new("L", (2480, 3508), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("arial.ttf", 46)
    for row in range(34):
        draw.text((200, 250 + row * 90), "the river was quiet in the early morning and the boats waited beside the landing",
                  font=font, fill=0)
    return image.convert("RGB")


def bent(image, depth=22):
    import cv2
    import numpy as np

    height, width = image.height, image.width
    xs, ys = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    offset = depth * np.sin(2 * np.pi * 0.8 * xs / width + 0.6).astype(np.float32)
    return Image.fromarray(cv2.remap(np.asarray(image), xs, ys + offset, cv2.INTER_CUBIC, borderValue=(255, 255, 255)))


def left_to_right_drop(image):
    import numpy as np

    ink = 255.0 - np.asarray(image.convert("L"), dtype=float)
    left, right = ink[:, 250:550].sum(axis=1), ink[:, 1250:1550].sum(axis=1)
    return max(range(-40, 41), key=lambda shift: float(left[100:-100] @ np.roll(right, -shift)[100:-100]))


def test_bent_text_lines_are_straightened():
    page = bent(dense_page())
    assert abs(left_to_right_drop(page)) >= 15
    assert abs(left_to_right_drop(scan.unbend(page))) <= 4


def test_pages_with_straight_or_no_lines_are_left_as_they_are():
    for page in (dense_page(), Image.new("RGB", (2480, 3508), "white"), Image.new("RGB", (30, 4), "white")):
        assert scan.unbend(page) is page


@pytest.mark.parametrize("width, resolution, dpi", [(827, 100, 200), (1240, 150, 300), (2480, 300, 300)])
def test_only_a_scan_of_few_dots_is_enlarged(tmp_path, width, resolution, dpi):
    import pdfplumber

    from doculoom.engine.word import _page_picture

    page_picture().resize((width, round(width * 3508 / 2480))).save(tmp_path / "s.pdf", "PDF", resolution=resolution)
    with pdfplumber.open(tmp_path / "s.pdf") as pdf:
        image, used, enlarged = _page_picture(pdf.pages[0], 300)
    assert used == dpi and enlarged == (resolution == 100)
    assert image.width == pytest.approx(width / resolution * dpi, abs=2)


def test_a_small_picture_of_few_dots_does_not_change_the_page(tmp_path):
    import pdfplumber
    from docx.shared import Inches

    from doculoom.engine.word import _page_picture

    page = Image.new("RGB", (850, 1100), "white")
    page.save(tmp_path / "s.pdf", "PDF", resolution=100)
    with pdfplumber.open(tmp_path / "s.pdf") as pdf:
        sheet = pdf.pages[0]
        small = [{"width": 100, "height": 100, "srcsize": (50, 50)}]
        sheet.__dict__["_objects"] = {"image": small}
        assert _page_picture(sheet, 300)[1] == 300


@pytest.mark.parametrize("few_dots, chosen, words, expected", [
    (True, "hin+eng", "नमस्ते दुनिया सब ठीक है", ["hin+eng", "hin"]),
    (True, "hin+eng", "नमस्ते दुनिया mixed English words", ["hin+eng"]),
    (False, "hin+eng", "नमस्ते दुनिया सब ठीक है", ["hin+eng"]),
    (True, "eng", "Plain English words", ["eng"]),
])
def test_a_hindi_scan_of_few_dots_with_little_english_is_read_again_as_hindi_alone(few_dots, chosen, words, expected):
    read = []

    class Reader:
        def orientation(self, image):
            return 0, ""

        def formulas(self, image, languages, dpi):
            return []

        def read(self, image, languages, dpi, block=False):
            read.append(languages)
            return [ocr.Line(words, (10, 10, 500, 50), 90, 1)], []

    _, items, used, _ = scan.read_page(Reader(), Image.new("RGB", (600, 400), "white"), 200, chosen, few_dots)
    assert read == expected and used == expected[-1] and items[0].text == words


class ScoredReader:
    def __init__(self, script, scores):
        self.scores, self.guess, self.read_with = scores, script, []

    def orientation(self, image):
        return 0, self.guess

    def languages_for(self, script):
        return "eng" if script == "Latin" else "hin+eng"

    def formulas(self, image, languages, dpi):
        return []

    def read(self, image, languages, dpi, block=False):
        self.read_with.append(languages)
        return [ocr.Line(languages, (10, 10, 100, 30), self.scores[languages], 1)], []

    def read_cell(self, image, languages, dpi):
        return self.read(image, languages, dpi, block=True)[0]


@pytest.mark.parametrize("script, given, scores, expected, used", [
    ("Latin", "", {"eng": 30, "hin+eng": 90}, ["eng", "hin+eng"], "hin+eng"),
    ("Latin", "", {"eng": 60, "hin+eng": 40}, ["eng", "hin+eng"], "eng"),
    ("Latin", "", {"eng": 75, "hin+eng": 90}, ["eng"], "eng"),
    ("Latin", "eng", {"eng": 30, "hin+eng": 90}, ["eng"], "eng"),
    ("", "", {"hin+eng": 30}, ["hin+eng"], "hin+eng"),
])
def test_a_poor_automatic_reading_as_english_is_read_again_with_hindi(script, given, scores, expected, used):
    reader = ScoredReader(script, scores)
    _, items, languages, _ = scan.read_page(reader, Image.new("RGB", (600, 400), "white"), 200, given)
    assert reader.read_with == expected and languages == used and items[0].text == used


def test_the_table_cells_of_a_page_without_other_text_decide_the_second_reading():
    reader = ScoredReader("Latin", {"eng": 30, "hin+eng": 90})
    read = reader.read
    reader.read = lambda image, languages, dpi, block=False: (
        read(image, languages, dpi, block) if block else ([], []))
    page = Image.new("RGB", (1000, 1400), "white")
    draw = ImageDraw.Draw(page)
    for y in (200, 300, 400):
        draw.line((100, y, 900, y), fill="black", width=3)
    for x in (100, 500, 900):
        draw.line((x, 200, x, 400), fill="black", width=3)
    _, items, languages, _ = scan.read_page(reader, page, 200)
    assert languages == "hin+eng" and items[0].rows == [["hin+eng"] * 2] * 2


def formula_page():
    image = Image.new("RGB", (2480, 3508), "white")
    draw = ImageDraw.Draw(image)
    body = ImageFont.truetype("arial.ttf", 46)
    big = ImageFont.truetype("times.ttf", 90)
    for row in range(8):
        draw.text((250, 300 + row * 66), "The river was quiet in the early morning and the boats waited beside the landing",
                  font=body, fill="black")
    draw.text((720, 1010), "x =", font=big, fill="black")
    draw.text((960, 940), "\u2212b \u00b1 \u221a(b\u00b2 \u2212 4ac)", font=big, fill="black")
    draw.line((950, 1065, 1650, 1065), fill="black", width=5)
    draw.text((1240, 1080), "2a", font=big, fill="black")
    for row in range(8):
        draw.text((250, 1350 + row * 66), "Passengers carried their bags down to the water while the crew made ready to sail",
                  font=body, fill="black")
    return image


def overlap(a, b):
    return max(min(a[2], b[2]) - max(a[0], b[0]), 0) * max(min(a[3], b[3]) - max(a[1], b[1]), 0)


def test_a_box_that_cuts_ink_is_widened_to_the_whole_of_it():
    image = Image.new("RGB", (1000, 600), "white")
    ImageDraw.Draw(image).rectangle((300, 280, 700, 300), fill="black")
    (box,) = ocr._widen(image, [(450, 260, 550, 320)])
    assert box[0] <= 300 and box[2] >= 700


@needs_models
def test_a_display_formula_is_found():
    reader = ocr.Reader(ocr.model_folder())
    found = reader.formulas(formula_page(), "eng", 300)
    reader.close()
    assert any(overlap(box, (720, 940, 1650, 1180)) > 0.6 * 930 * 240 for box in found)
    assert not any(overlap(box, (250, 300, 2200, 810)) or overlap(box, (250, 1350, 2200, 1860)) for box in found)


@needs_models
def test_a_formula_is_kept_as_a_picture_where_it_stands(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr.Reader, "formulas", lambda self, image, languages, dpi: [(700, 920, 1700, 1200)])
    pdf = scanned_pdf(tmp_path / "scan.pdf", formula_page())
    note = pdf_to_docx(pdf, tmp_path / "out.docx")
    document = Document(tmp_path / "out.docx")
    kinds = ["picture" if p._element.xpath(".//w:drawing") else p.text for p in document.paragraphs]
    before = next(i for i, text in enumerate(kinds) if "river" in text)
    after = next(i for i, text in enumerate(kinds) if "Passengers" in text)
    assert kinds.index("picture") in range(before + 1, after) and len(document.inline_shapes) == 1
    assert not any("4ac" in text for text in kinds)
    assert "Formulas kept as pictures on page 1" in note


@pytest.mark.parametrize("words, confidence, expected", [
    ("this ordinary line of text", 93, [(200, 100, 1800, 201)]),
    ("this ordinary line of text", 40, [(200, 100, 1800, 400)]),
    ("x = 2 5", 93, [(200, 100, 1800, 400)]),
])
def test_confidently_read_text_is_released_from_a_formula_area(words, confidence, expected):
    image = Image.new("RGB", (2000, 600), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((700, 100, 1200, 200), fill="black")
    draw.rectangle((250, 320, 1750, 370), fill="black")
    lines = [ocr.Line(words, (250, 320, 1750, 370), confidence, 1)]
    assert ocr._without_text(image, (200, 100, 1800, 400), lines) == expected


def test_an_area_of_text_alone_is_dropped():
    image = Image.new("RGB", (2000, 600), "white")
    ImageDraw.Draw(image).rectangle((250, 320, 1750, 370), fill="black")
    lines = [ocr.Line("this ordinary line of text", (250, 320, 1750, 370), 93, 1)]
    assert ocr._without_text(image, (200, 310, 1800, 380), lines) == []

