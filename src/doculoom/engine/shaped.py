"""Write a plain text with complex scripts to PDF, drawing the letters as shapes and keeping the text in a hidden layer."""
import re
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject, TextStringObject,
)

COMPLEX_SCRIPTS = re.compile("[\u0590-\u08ff\u0900-\u0dff\u0e00-\u0fff\u1000-\u109f\u1780-\u17ff\ufb1d-\ufdff\ufe70-\ufeff]")
POINTS_PER_MM = 72 / 25.4
TAB_SPACES = 8
FONT_WIDTH = 500
LAYER_FONT = "/DLText"


def has_complex_script(text):
    return COMPLEX_SCRIPTS.search(text) is not None


def _draw_lines(text, opts, out):
    """Draw the text onto pages of a PDF at out as outlines. Return each page's lines as (text, x, baseline, width)."""
    from PySide6.QtCore import QMarginsF, QPointF, Qt
    from PySide6.QtGui import (
        QColor, QFont, QFontMetricsF, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextLayout, QTextOption,
    )

    writer = QPdfWriter(str(out))
    writer.setResolution(72)
    page_id = QPageSize.PageSizeId.A4 if opts.text_size == "A4" else QPageSize.PageSizeId.Letter
    writer.setPageSize(QPageSize(page_id))
    margin = opts.text_margin_mm
    writer.setPageMargins(QMarginsF(margin, margin, margin, margin), QPageLayout.Unit.Millimeter)
    body = writer.pageLayout().paintRectPixels(72)
    font = QFont(opts.text_font) if opts.text_font else QFont()
    font.setPixelSize(opts.text_pt)
    metrics = QFontMetricsF(font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    option.setTabStopDistance(metrics.horizontalAdvance(" ") * TAB_SPACES)
    painter = QPainter(writer)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("black"))
    pages, lines, top = [], [], 0.0
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        layout = QTextLayout(paragraph, font)
        layout.setTextOption(option)
        layout.beginLayout()
        made = False
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            made = True
            line.setLineWidth(body.width())
            if top + line.height() > body.height() and lines:
                pages.append(lines)
                lines, top = [], 0.0
                writer.newPage()
            line.setPosition(QPointF(0, top))
            for run in line.glyphRuns():
                raw = run.rawFont()
                for glyph, position in zip(run.glyphIndexes(), run.positions()):
                    path = raw.pathForGlyph(glyph)
                    path.translate(position)
                    painter.drawPath(path)
            shown = paragraph[line.textStart():line.textStart() + line.textLength()].rstrip()
            if shown:
                lines.append((shown, body.left(), body.top() + top + line.ascent(), line.naturalTextWidth()))
            top += line.height()
        layout.endLayout()
        if not made:
            top += metrics.height()
    pages.append(lines)
    painter.end()
    return pages


def _to_unicode(codes):
    pairs = "\n".join(f"<{cid:04x}> <{chr(code).encode('utf-16-be').hex()}>" for code, cid in codes.items())
    return (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <0000> <ffff> endcodespacerange\n"
        f"{len(codes)} beginbfchar\n{pairs}\nendbfchar\nendcmap CMapName currentdict /CMap defineresource pop end end"
    ).encode()


def _hidden_layer(source, pages, size):
    """Return the PDF with each line of text added as invisible text that maps to its real letters."""
    writer = PdfWriter(clone_from=PdfReader(source))
    codes = {}
    for lines in pages:
        for shown, *_ in lines:
            for char in shown:
                codes.setdefault(ord(char), len(codes) + 1)
    unicode_map = StreamObject()
    unicode_map.set_data(_to_unicode(codes))
    descriptor = DictionaryObject({
        NameObject("/Type"): NameObject("/FontDescriptor"), NameObject("/FontName"): NameObject("/DocuLoomText"),
        NameObject("/Flags"): NumberObject(4),
        NameObject("/FontBBox"): ArrayObject([NumberObject(0), NumberObject(-200), NumberObject(FONT_WIDTH * 2), NumberObject(800)]),
        NameObject("/ItalicAngle"): NumberObject(0), NameObject("/Ascent"): NumberObject(800),
        NameObject("/Descent"): NumberObject(-200), NameObject("/CapHeight"): NumberObject(700),
        NameObject("/StemV"): NumberObject(80)})
    descendant = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/CIDFontType2"),
        NameObject("/BaseFont"): NameObject("/DocuLoomText"),
        NameObject("/CIDSystemInfo"): DictionaryObject({
            NameObject("/Registry"): TextStringObject("Adobe"), NameObject("/Ordering"): TextStringObject("Identity"),
            NameObject("/Supplement"): NumberObject(0)}),
        NameObject("/FontDescriptor"): writer._add_object(descriptor), NameObject("/DW"): NumberObject(FONT_WIDTH),
        NameObject("/CIDToGIDMap"): NameObject("/Identity")})
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type0"),
        NameObject("/BaseFont"): NameObject("/DocuLoomText"), NameObject("/Encoding"): NameObject("/Identity-H"),
        NameObject("/DescendantFonts"): ArrayObject([writer._add_object(descendant)]),
        NameObject("/ToUnicode"): writer._add_object(unicode_map)}))
    for page, lines in zip(writer.pages, pages):
        height = float(page.mediabox.height)
        commands = []
        for shown, x, baseline, width in lines:
            scale = 100 * max(width, 1) / (len(shown) * FONT_WIDTH / 1000 * size)
            hexed = "".join(f"{codes[ord(char)]:04x}" for char in shown)
            commands.append(f"BT 3 Tr {LAYER_FONT} {size} Tf {scale:.2f} Tz {x:.2f} {height - baseline:.2f} Td <{hexed}> Tj ET")
        layer = StreamObject()
        layer.set_data("\n".join(commands).encode())
        resources = page.get("/Resources")
        resources = resources.get_object() if resources is not None else DictionaryObject()
        fonts = resources.get("/Font")
        fonts = fonts.get_object() if fonts is not None else DictionaryObject()
        fonts[NameObject(LAYER_FONT)] = font
        resources[NameObject("/Font")] = fonts
        page[NameObject("/Resources")] = resources
        existing = page.get_contents()
        combined = StreamObject()
        combined.set_data((existing.get_data() if existing is not None else b"") + b"\nq\n" + layer.get_data() + b"\nQ\n")
        page[NameObject("/Contents")] = writer._add_object(combined)
    return writer


def shaped_text_to_pdf(text, out, opts):
    """Write text to a PDF at out: the letters drawn as shapes, and the text as an invisible layer."""
    drawn = Path(out).with_name(Path(out).name + ".draw")
    try:
        pages = _draw_lines(text, opts, drawn)
        writer = _hidden_layer(drawn, pages, opts.text_pt)
        with open(out, "wb") as handle:
            writer.write(handle)
    finally:
        drawn.unlink(missing_ok=True)
