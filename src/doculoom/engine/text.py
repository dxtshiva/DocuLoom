"""Convert text, Markdown, HTML, and CSV files to PDF."""
import csv
import html
import io
from pathlib import Path


def _read_text(path):
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _csv_html(text):
    rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>"
        for row in csv.reader(io.StringIO(text))
    )
    return f'<table border="1" cellspacing="0" cellpadding="3">{rows}</table>'


def text_to_pdf(src, out, opts):
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QFont, QGuiApplication, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    if QGuiApplication.instance() is None:
        QGuiApplication([])
    ext = Path(src).suffix.lower()
    text = _read_text(src)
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
    doc.print_(writer)
