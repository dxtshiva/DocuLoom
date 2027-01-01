"""Write a PDF's paragraphs, headings, tables, and pictures into a .docx file."""
import io
import re
from collections import Counter
from dataclasses import dataclass, field

import pdfplumber
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from pdfminer.layout import LTChar, LTContainer, LTImage, LTTextBox, LTTextLine
from PIL import Image, ImageFilter

from doculoom.engine import ocr, running
from doculoom.engine.report import PageReading, Report, doubtful
from doculoom.engine.kinds import Cancelled, ConversionError
from doculoom.engine.textlayer import SCAN_PICTURE, why_ocr
from doculoom.engine.unfinished import MISSING

# Characters Word cannot store, and placeholders for glyphs that have no text.
UNUSABLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]|\(cid:\d+\)")
PICTURE_DPI = 150
CELL_PADDING = 12
DEVANAGARI = re.compile(r"[\u0900-\u097f]")
DEVANAGARI_SIZE = 0.82
SMALLEST_PICTURE = 10
FULL_PAGE = 0.85
NARROWEST_COLUMN = 0.35
SIMPLIFIED = "Layout is simplified, so check the result"
PICTURES_ONLY = "This PDF has no text, only pictures"
OCR_DPI = 300
OCR_PIXELS = 40_000_000
LOW_SCAN_DPI = 130
ENLARGED_DPI = 200
SHARPEN_PERCENT = 80
COMPLEX_FONT = "Nirmala UI"
# The first code point of each 128-character block of Indian scripts, and its language.
INDIC_LANGUAGES = {
    0x0900: "hi-IN", 0x0980: "bn-IN", 0x0A00: "pa-IN", 0x0A80: "gu-IN", 0x0B00: "or-IN", 0x0B80: "ta-IN",
    0x0C00: "te-IN", 0x0C80: "kn-IN", 0x0D00: "ml-IN",
}


@dataclass
class Block:
    """One paragraph, table, or picture, with its box in PDF coordinates."""

    kind: str
    box: tuple
    data: object
    marks: frozenset = frozenset()
    spans: tuple = ()
    widths: tuple = ()
    level: int | None = None
    pictures: dict = field(default_factory=dict)


def _style(char):
    """Return (bold, italic, size) of a character."""
    name = char.fontname.lower()
    return "bold" in name, "italic" in name or "oblique" in name, round(char.size * 2) / 2


def _size(line):
    return max((_style(char)[2] for char in line if isinstance(char, LTChar)), default=0)


def _first_word_width(line):
    chars = []
    for char in line:
        if isinstance(char, LTChar) and char.get_text().strip():
            chars.append(char)
        elif chars:
            break
    return chars[-1].x1 - chars[0].x0 if chars else 0


def _paragraphs(lines, right):
    """Split the lines of a text box where a line ends early or the text size changes."""
    group = []
    for line in lines:
        if group:
            previous = group[-1]
            size = _size(previous)
            ends_early = previous.x1 + _first_word_width(line) + size / 4 < right
            if ends_early or abs(_size(line) - size) > 1:
                yield group
                group = []
        group.append(line)
    if group:
        yield group


def _column_edge(element, lines, page_width):
    """Return the right edge of the column a text box sits in."""
    column = [line.x1 for line in lines if abs(line.x0 - element.x0) < 3]
    return max([element.x1, element.x0 + page_width * NARROWEST_COLUMN, *column])


def _runs(lines):
    """Join lines into [text, style] runs."""
    runs = []
    for line in lines:
        if runs and not runs[-1][0].endswith(("-", " ")):
            runs[-1][0] += " "
        for char in line:
            text = UNUSABLE.sub("", char.get_text().replace("\n", ""))
            if isinstance(char, LTChar):
                style = _style(char)
                if runs and runs[-1][1] == style:
                    runs[-1][0] += text
                else:
                    runs.append([text, style])
            elif runs:
                runs[-1][0] += text
    if runs:
        runs[-1][0] = runs[-1][0].rstrip()
    return [run for run in runs if run[0]]


def _walk(container):
    for element in container:
        if isinstance(element, (LTTextBox, LTImage)):
            yield element
        elif isinstance(element, LTContainer):
            yield from _walk(element)


def _inside(element, box):
    x, y = (element.x0 + element.x1) / 2, (element.y0 + element.y1) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _place(blocks, block):
    """Insert a table or picture before the first block that starts below it in the same column."""
    for index, other in enumerate(blocks):
        below = other.box[3] <= block.box[1] + 2
        if below and other.box[0] < block.box[2] and block.box[0] < other.box[2]:
            blocks.insert(index, block)
            return
    blocks.append(block)


def _picture(page, box):
    """Return the area of a page as PNG bytes, or None when too little of it is on the page.

    box uses the layout's coordinates, which start at the bottom left of the page. Cropping uses
    pdfplumber's, which count downwards and keep the origin of the page box.
    """
    height = page.layout.height
    left, top = page.bbox[0], page.bbox[1]
    x0, x1 = max(box[0], 0), min(box[2], page.width)
    y0, y1 = max(box[1], 0), min(box[3], height)
    if min(x1 - x0, y1 - y0) < SMALLEST_PICTURE:
        return None
    area = (left + x0, top + height - y1, left + x1, top + height - y0)
    image = page.crop(area, strict=False).to_image(resolution=PICTURE_DPI).original
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _read_page(page):
    """Return the blocks of a page in reading order."""
    height = page.layout.height
    left, origin = page.bbox[0], page.bbox[1]
    elements = list(_walk(page.layout))
    tables = []
    for table in page.find_tables():
        rows = table.extract()
        if len(rows) > 1 and len(rows[0]) > 1:
            x0, top, x1, bottom = table.bbox
            box = (x0 - left, height - (bottom - origin), x1 - left, height - (top - origin))
            tables.append(Block("table", box, rows))

    boxes = []
    for element in elements:
        if isinstance(element, LTTextBox):
            lines = [line for line in element if isinstance(line, LTTextLine) and line.get_text().strip()
                     and not any(_inside(line, table.box) for table in tables)]
            boxes.append((element, lines))
    all_lines = [line for _, lines in boxes for line in lines]

    blocks = []
    for element, lines in boxes:
        for group in _paragraphs(lines, _column_edge(element, all_lines, page.width)):
            box = (min(line.x0 for line in group), min(line.y0 for line in group),
                   max(line.x1 for line in group), max(line.y1 for line in group))
            runs = _runs(group)
            if runs:
                blocks.append(Block("text", box, runs))
    has_text = bool(blocks or tables)

    for table in tables:
        _place(blocks, table)
    for element in elements:
        if not isinstance(element, LTImage) or min(element.width, element.height) < SMALLEST_PICTURE:
            continue
        # A picture covering a page that also has text is the scan behind it.
        if has_text and element.width * element.height > FULL_PAGE * page.width * height:
            continue
        box = (element.x0, element.y0, element.x1, element.y1)
        data = _picture(page, box)
        if data:
            _place(blocks, Block("picture", box, data))
    return blocks


def _set_script(run):
    """Give a run of Indian-script text its complex-script font, size, weight, and language."""
    block = next((ord(char) & ~0x7F for char in run.text if ord(char) & ~0x7F in INDIC_LANGUAGES), None)
    if block is None:
        return
    properties = run._element.get_or_add_rPr()
    properties.get_or_add_rFonts().set(qn("w:cs"), COMPLEX_FONT)
    run.font.cs_bold, run.font.cs_italic = run.bold, run.italic
    size = properties.find(qn("w:sz"))
    if size is not None:
        complex_size = OxmlElement("w:szCs")
        complex_size.set(qn("w:val"), size.get(qn("w:val")))
        size.addnext(complex_size)
    language = OxmlElement("w:lang")
    language.set(qn("w:bidi"), INDIC_LANGUAGES[block])
    properties.append(language)


def _add_runs(paragraph, runs):
    for text, (bold, italic, size), *marked in runs:
        run = paragraph.add_run(text)
        run.bold, run.italic = bold or None, italic or None
        run.font.size = Pt(size)
        if marked and marked[0]:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        _set_script(run)


def _number_from(document, paragraph, start):
    """Start a new numbered list at this paragraph and return its numbering id."""
    numbering = document.part.numbering_part.element
    style_id = paragraph.style.element.pPr.numPr.numId.val
    number = numbering.add_num(numbering.num_having_numId(style_id).abstractNumId.val)
    number.add_lvlOverride(ilvl=0).add_startOverride(start)
    return number.numId


def _add_list_item(document, block, numbers):
    """Add a bulleted or numbered paragraph. numbers holds the numbering id of each open list level."""
    kind, level, start, runs = block.data
    name = "List Bullet" if kind == "bullet" else "List Number"
    paragraph = document.add_paragraph(style=f"{name} 2" if level else name)
    _add_runs(paragraph, runs)
    if kind == "number":
        if level not in numbers:
            numbers[level] = _number_from(document, paragraph, start)
        properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        properties.get_or_add_ilvl().val = 0
        properties.get_or_add_numId().val = numbers[level]
    return paragraph


def _add_text(document, block, body_size, page_width):
    size = max(run[1][2] for run in block.data)
    length = sum(len(run[0]) for run in block.data)
    level = block.level
    if level is None:
        level = 1 if size >= body_size * 1.5 else 2 if size >= body_size * 1.2 else 0
    paragraph = document.add_heading(level=level) if level and length < 200 else document.add_paragraph()
    _add_runs(paragraph, block.data)
    if paragraph.style.name.startswith("Heading"):
        for run in paragraph.runs:
            run.font.color.rgb = RGBColor(0, 0, 0)
    x0, x1 = block.box[0], block.box[2]
    if abs((x0 + x1) / 2 - page_width / 2) < page_width * 0.02 and x0 > page_width * 0.2:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return paragraph


def _add_table(document, block, room):
    """Add a table with its merged cells, and its column widths where they are known, at most room points wide."""
    rows, marks = block.data, block.marks
    table = document.add_table(rows=len(rows), cols=max(len(row) for row in rows), style="Table Grid")
    scale = min(room / sum(block.widths), 1) if block.widths else 1
    if block.widths:
        table.autofit = False
        for column, width in zip(table.columns, block.widths):
            column.width = Pt(width * scale)
            for cell in column.cells:
                cell.width = Pt(width * scale)
    for r, c, down, across in block.spans:
        if down * across > 1:
            table.cell(r, c).merge(table.cell(r + down - 1, c + across - 1))
    covered = {(r + i, c + j) for r, c, down, across in block.spans for i in range(down) for j in range(across)
               if i or j}
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            if (r, c) in covered:
                continue
            cell = table.cell(r, c)
            cell.text = UNUSABLE.sub("", value or "")
            for run in cell.paragraphs[0].runs:
                if (r, c) in marks:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
                _set_script(run)
            if (r, c) in block.pictures:
                across = next(wide for row, column, _, wide in block.spans if (row, column) == (r, c))
                paragraph = cell.add_paragraph() if value else cell.paragraphs[0]
                paragraph.add_run().add_picture(io.BytesIO(block.pictures[r, c]), width=Pt(
                    max(sum(block.widths[c:c + across]) * scale - CELL_PADDING, CELL_PADDING)))


def _margin(margin, width):
    """Return the margin, reduced on a narrow page."""
    return min(margin, width * 0.15)


def _set_page(section, width, height, margin):
    section.page_width, section.page_height = Pt(width), Pt(height)
    section.left_margin = section.right_margin = Pt(margin)
    section.top_margin = section.bottom_margin = Pt(54)


def _add_page_number(paragraph):
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    run = OxmlElement("w:r")
    shown = OxmlElement("w:t")
    shown.text = "1"
    run.append(shown)
    field.append(run)
    paragraph._p.append(field)


def _add_running_lines(part, lines):
    """Write repeated lines into a header or footer."""
    for index, line in enumerate(lines):
        paragraph = part.paragraphs[0] if index == 0 else part.add_paragraph()
        paragraph.alignment = {"center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}.get(line.align)
        for words in line.parts:
            if words is None:
                _add_page_number(paragraph)
            else:
                run = paragraph.add_run(UNUSABLE.sub("", words))
                run.font.size = Pt(line.size)
                _set_script(run)


def _add_header_and_footer(section, header, footer):
    lines = [*header, *footer]
    section.different_first_page_header_footer = not all(line.on_first for line in lines)
    for part, first, wanted in ((section.header, section.first_page_header, header), (section.footer, section.first_page_footer, footer)):
        _add_running_lines(part, wanted)
        if section.different_first_page_header_footer:
            _add_running_lines(first, [line for line in wanted if line.on_first])
    start = next((line.start for line in lines if line.start is not None), None)
    if start is not None and start >= 0:
        number = OxmlElement("w:pgNumType")
        number.set(qn("w:start"), str(start))
        section._sectPr.find(qn("w:cols")).addprevious(number)


def _write(pages, out, header=(), footer=()):
    """Write (width, height, blocks) pages into a .docx file, with the repeated lines in its header and footer."""
    sizes = Counter()
    for _, _, blocks in pages:
        for block in blocks:
            if block.kind == "text":
                for text, style, *_ in block.data:
                    sizes[style[2]] += len(text)
    body_size = sizes.most_common(1)[0][0] if sizes else 11
    lefts = [block.box[0] for _, _, blocks in pages for block in blocks if block.kind == "text"]
    margin = min(max(min(lefts, default=72), 36), 90)

    document = Document()
    normal = document.styles["Normal"]
    normal.font.size = Pt(body_size)
    normal.paragraph_format.space_after = Pt(6)
    previous = None
    numbers = {}
    for width, height, blocks in pages:
        new_page = previous is not None
        if previous != (width, height):
            if new_page:
                document.add_section()
                new_page = False
            _set_page(document.sections[-1], width, height, _margin(margin, width))
            if previous is None and (header or footer):
                _add_header_and_footer(document.sections[0], header, footer)
        previous = (width, height)
        for block in blocks:
            if block.kind != "list":
                numbers.clear()
            if block.kind == "text":
                paragraph = _add_text(document, block, body_size, width)
            elif block.kind == "list":
                paragraph = _add_list_item(document, block, numbers)
            elif block.kind == "picture":
                document.add_picture(io.BytesIO(block.data),
                                     width=Pt(min(block.box[2] - block.box[0], width - 2 * _margin(margin, width))))
                paragraph = document.paragraphs[-1]
            else:
                paragraph = document.add_paragraph() if new_page else None
                _add_table(document, block, width - 2 * _margin(margin, width))
            if new_page:
                paragraph.paragraph_format.page_break_before = True
                new_page = False
    document.save(out)


def _line_runs(lines, style):
    """Return one run for each stretch of text that is alike in its style and in being doubtful or not."""
    runs = []
    for text, confidence, *more in lines:
        numbers, styles = [*more, (), ()][:2]
        text = UNUSABLE.sub("", text)
        words = text.split()
        if len(styles) == len(words) and any(map(any, styles)):
            stretches = [((" " if index else "") + word, (*own, style[2])) for index, (word, own) in enumerate(zip(words, styles))]
        else:
            stretches = [(text, style)]
        if runs and not runs[-1][0].endswith("-"):
            stretches[0] = (" " + stretches[0][0], stretches[0][1])
        numbers = list(numbers)
        for text, own in stretches:
            parts = []
            for number in list(numbers):
                if number in text:
                    before, found, text = text.partition(number)
                    parts += [(before, False), (found, True)]
                    numbers.remove(number)
            for part, marked in [*parts, (text, False)]:
                marked = marked or doubtful(confidence)
                if runs and runs[-1][1:] == [own, marked]:
                    runs[-1][0] += part
                elif part:
                    runs.append([part, own, marked])
    return runs


def _scan_blocks(items, width, height, points):
    """Return the parts read from a page picture as blocks in PDF coordinates."""
    blocks = []
    for item in items:
        left, top, right, bottom = item.box
        box = (left * points, height - bottom * points, right * points, height - top * points)
        hindi = len(DEVANAGARI.findall(item.text)) > len(item.text) / 2
        size = min(max(round(item.size * (DEVANAGARI_SIZE if hindi else 1) * 2) / 2, 6), 48)
        lines = [line[:3] for line in item.lines] if item.level and item.kind == "text" else item.lines
        runs = _line_runs(lines, (False, False, size)) or [[UNUSABLE.sub("", item.text), (False, False, size)]]
        if item.kind == "table":
            marks = frozenset((r, c) for r, row in enumerate(item.cells) for c, sure in enumerate(row)
                              if item.rows[r][c] and (doubtful(sure) or (r, c) in item.checks))
            blocks.append(Block("table", box, item.rows, marks, tuple(item.spans),
                                tuple(value * points for value in item.widths), pictures=item.covered))
        elif item.kind in ("picture", "formula"):
            blocks.append(Block("picture", box, item.data))
        elif item.kind == "text":
            blocks.append(Block("text", box, runs, level=item.level))
        else:
            blocks.append(Block("list", box, (item.kind, item.level, item.start, runs)))
    return blocks


def _page_picture(page, dpi):
    """Return (picture, DPI, whether it was enlarged) of a page for text recognition.

    A page that is mostly a scan of few dots is enlarged from the scan's own dots and sharpened.
    """
    largest = max(page.images, key=lambda picture: picture["width"] * picture["height"], default=None)
    if largest and largest["width"] * largest["height"] > SCAN_PICTURE * page.width * page.height:
        source = max(largest["srcsize"]) / max(largest["width"], largest["height"]) * 72
        if source < LOW_SCAN_DPI:
            target = min(ENLARGED_DPI, dpi)
            native = page.to_image(resolution=round(source), antialias=False).original.convert("RGB")
            size = (round(native.width * target / source), round(native.height * target / source))
            sharpen = ImageFilter.UnsharpMask(radius=3 * target / 300, percent=SHARPEN_PERCENT, threshold=0)
            return native.resize(size, Image.Resampling.LANCZOS).filter(sharpen), target, True
    return page.to_image(resolution=dpi).original, dpi, False


def _ocr_page(reader, page, languages):
    """Return (width, height, blocks, how the page was read) of a page read from its picture.

    Return None when no text is found on it.
    """
    from doculoom.engine import scan

    inches = page.width * page.height / 72 ** 2
    dpi = min(OCR_DPI, int((OCR_PIXELS / inches) ** 0.5))
    picture, dpi, enlarged = _page_picture(page, dpi)
    image, items, used, missed = scan.read_page(reader, picture, dpi, languages, enlarged)
    if not any(item.kind != "picture" and (item.text or any(map(any, item.rows))) for item in items):
        return None
    points = 72 / dpi
    width, height = image.width * points, image.height * points
    lines, count, numbers = [], 0, []
    for item in items:
        for text, level, *checks in item.lines:
            count += 1
            lines.append((text, level, f"line {count}"))
            numbers += [(number, f"line {count}") for number in (checks[0] if checks else ())]
        numbers += [(number, f"table row {r + 1}, column {c + 1}")
                    for (r, c), found in item.checks.items() for number in found]
        lines += [(text, item.cells[r][c], f"table row {r + 1}, column {c + 1}")
                  for r, row in enumerate(item.rows) for c, text in enumerate(row) if text]
    reading = PageReading(how="recognised", languages=used, enlarged=enlarged,
                          formulas=any(item.kind == "formula" for item in items), lines=lines,
                          tables=sum(item.kind == "table" for item in items), missed_table=missed, numbers=numbers,
                          covered=[f"table row {r + 1}, column {c + 1}" for item in items for r, c in item.covered])
    return width, height, _scan_blocks(items, width, height, points), reading


def _numbers(pages):
    return ", ".join(map(str, pages))


def pdf_to_docx(src, out, on_page=None, cancelled=lambda: False, languages="", force_ocr=False, report=None,
                 listed=frozenset(), kept=None):
    """Convert an unencrypted PDF and return a note about the result.

    languages holds Tesseract model codes joined with "+"; when empty they are chosen from each page's script.
    A report given is filled with the settings and how each page was read. The zero-based pages listed are always read
    from their picture. kept holds the pages that an earlier, stopped conversion has read, and takes the new ones.
    """
    report = report or Report()
    report.languages, report.forced = languages, force_ocr
    pages, recognised, unsure, failed, pictured, missed, covered = [], [], [], [], [], [], []
    reader = None
    try:
        with pdfplumber.open(src, laparams={"all_texts": True}) as pdf:
            for number, page in enumerate(pdf.pages, 1):
                if cancelled():
                    raise Cancelled()
                found, reading = None, PageReading(number)
                if force_ocr or number - 1 in listed or why_ocr(page):
                    found = kept.load(number, Block) if kept else MISSING
                    if found is MISSING:
                        reader = reader or ocr.Reader(ocr.model_folder())
                        try:
                            found = _ocr_page(reader, page, languages)
                            if kept:
                                kept.save(number, found)
                        except ConversionError:
                            found = None
                            failed.append(number)
                            reading.how = "failed"
                if found:
                    width, height, blocks, reading = found
                    reading.number = number
                    recognised.append(number)
                    if reading.formulas:
                        pictured.append(number)
                    if reading.flagged():
                        unsure.append(number)
                    if reading.missed_table:
                        missed.append(number)
                    if reading.covered:
                        covered.append(number)
                else:
                    width, height, blocks = page.width, page.height, _read_page(page)
                report.pages.append(reading)
                pages.append((width, height, blocks))
                page.close()
                if on_page:
                    on_page(number)
    finally:
        if reader:
            reader.close()
    kinds = {block.kind for _, _, blocks in pages for block in blocks}
    if not kinds:
        raise ConversionError("No text found in this PDF")
    report.header, report.footer = running.take(pages, [number - 1 for number in recognised])
    _write(pages, out, report.header, report.footer)
    if kinds == {"picture"} and not failed:
        return PICTURES_ONLY
    notes = [SIMPLIFIED]
    if recognised:
        notes.append(f"Text recognition read {len(recognised)} of {len(pages)} pages")
    if pictured:
        notes.append(f"Formulas kept as pictures on page {_numbers(pictured)}")
    if missed:
        notes.append(f"A table may not have been rebuilt on page {_numbers(missed)}")
    if covered:
        notes.append(f"Check the table cells under a stamp or signature on page {_numbers(covered)}")
    if unsure:
        notes.append(f"Check page {_numbers(unsure)}; doubtful text is highlighted in yellow")
    if failed:
        notes.append(f"Text recognition failed on page {_numbers(failed)}")
    return "; ".join(notes)
