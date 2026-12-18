"""Convert text, Markdown, HTML, and CSV files to PDF."""
import csv
import html
import io
import locale
from pathlib import Path

from doculoom.engine.kinds import ConversionError
from doculoom.engine.shaped import has_complex_script, shaped_text_to_pdf

MAX_TEXT_BYTES = 3_000_000
MAX_TEXT_PAGES = 600
SAMPLE_BYTES = 4096
BYTE_ORDER_MARKS = (
    (b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"), (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"),
)
LABELS = {"utf-8": "UTF-8", "utf-8-sig": "UTF-8", "utf-16": "UTF-16", "utf-16-le": "UTF-16", "utf-16-be": "UTF-16",
          "utf-32": "UTF-32", "utf-32-le": "UTF-32", "utf-32-be": "UTF-32"}


ZERO_BYTES = (("utf-32-le", 4, (1, 2, 3)), ("utf-32-be", 4, (0, 1, 2)), ("utf-16-le", 2, (1,)), ("utf-16-be", 2, (0,)))


def _without_mark(sample):
    """Return the encoding a text without a byte order mark is written in, judging by where its zero bytes fall."""
    if len(sample) < 4 or sample.count(0) * 4 < len(sample):
        return None
    for encoding, width, positions in ZERO_BYTES:
        if all(sample[at::width].count(0) * 10 >= 9 * len(sample[at::width]) for at in positions):
            return encoding
    return None


def _label(encoding):
    return LABELS.get(encoding) or encoding.upper().replace("CP", "Windows-")


def read_text(path):
    """Return (text, encoding name, guessed) for a text file.

    A byte order mark decides the encoding. Without one the text is read as UTF-16 or UTF-32 when its zero
    bytes say so, then as UTF-8, then in the code page of the computer, which makes it a guess.
    """
    data = Path(path).read_bytes()
    for mark, encoding in BYTE_ORDER_MARKS:
        if data.startswith(mark):
            try:
                return data.decode(encoding), _label(encoding), False
            except UnicodeDecodeError:
                if encoding != "utf-8-sig":
                    return data.decode(encoding, errors="replace"), _label(encoding), True
                data = data[len(mark):]
                break
    guess = _without_mark(data[:SAMPLE_BYTES])
    if guess:
        try:
            return data.decode(guess), _label(guess), True
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8"), "UTF-8", False
    except UnicodeDecodeError:
        pass
    system = locale.getencoding()
    try:
        return data.decode(system), _label(system), True
    except (UnicodeDecodeError, LookupError):
        return data.decode("cp1252", errors="replace"), _label("cp1252"), True


def check(path):
    """Raise ConversionError when a text file is too large to convert."""
    if Path(path).stat().st_size > MAX_TEXT_BYTES:
        raise ConversionError(f"Text file is too large (over {MAX_TEXT_BYTES // 1_000_000} MB)")


def encoding_of(path):
    """Return (encoding name, guessed) for a text file."""
    _, encoding, guessed = read_text(path)
    return encoding, guessed


def _csv_html(text):
    rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>"
        for row in csv.reader(io.StringIO(text))
    )
    return f'<table border="1" cellspacing="0" cellpadding="3">{rows}</table>'


def text_to_pdf(src, out, opts):
    from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
    from PySide6.QtGui import (
        QAbstractTextDocumentLayout, QColor, QFont, QFontMetricsF, QGuiApplication, QPageLayout, QPageSize, QPainter,
        QPalette, QPdfWriter, QTextDocument,
    )

    if QGuiApplication.instance() is None:
        QGuiApplication([])
    check(src)
    ext = Path(src).suffix.lower()
    text, _, _ = read_text(src)
    if ext == ".txt" and has_complex_script(text):
        shaped_text_to_pdf(text, out, opts)
        return
    doc = QTextDocument()
    font = QFont(opts.text_font) if opts.text_font else QFont()
    font.setPointSize(opts.text_pt)
    doc.setDefaultFont(font)
    if ext == ".md":
        doc.setMarkdown(text)
    elif ext in (".html", ".htm"):
        doc.setHtml(text)
    elif ext == ".csv":
        doc.setHtml(_csv_html(text))
    else:
        doc.setPlainText(text)
    writer = QPdfWriter(str(out))
    page_id = QPageSize.PageSizeId.A4 if opts.text_size == "A4" else QPageSize.PageSizeId.Letter
    writer.setPageSize(QPageSize(page_id))
    margin = opts.text_margin_mm
    writer.setPageMargins(QMarginsF(margin, margin, margin, margin), QPageLayout.Unit.Millimeter)
    body = writer.pageLayout().paintRectPixels(writer.resolution())
    doc.documentLayout().setPaintDevice(writer)
    doc.setPageSize(QSizeF(body.width(), body.height()))
    pages = max(doc.pageCount(), 1)
    if pages > MAX_TEXT_PAGES:
        raise ConversionError(f"Text is too long for one PDF (over {MAX_TEXT_PAGES} pages)")
    painter = QPainter(writer)
    height = float(body.height())
    context = QAbstractTextDocumentLayout.PaintContext()
    context.palette = QPalette(QColor("black"), QColor("white"))
    painter.setPen(QColor("black"))
    for index in range(pages):
        if index:
            writer.newPage()
        painter.save()
        painter.translate(0, -index * height)
        context.clip = QRectF(0, index * height, body.width(), height)
        doc.documentLayout().draw(painter, context)
        painter.restore()
        if opts.text_page_numbers:
            metrics = QFontMetricsF(font, writer)
            label = str(index + 1)
            painter.drawText(QPointF(body.width() - metrics.horizontalAdvance(label),
                                     height + metrics.ascent() + metrics.height() / 2), label)
    painter.end()
