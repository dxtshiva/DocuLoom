"""Convert supported documents to PDF and merge them into one file."""
import csv
import html
import io
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif"}
WORD_EXT = {".doc", ".docx", ".rtf"}
EXCEL_EXT = {".xls", ".xlsx"}
POWERPOINT_EXT = {".ppt", ".pptx"}
OFFICE_EXT = WORD_EXT | EXCEL_EXT | POWERPOINT_EXT
TEXT_EXT = {".txt", ".md", ".html", ".htm", ".csv"}
SUPPORTED_EXT = {".pdf"} | IMAGE_EXT | OFFICE_EXT | TEXT_EXT

PAGE_MM = {"A4": (210, 297), "Letter": (215.9, 279.4)}
IMAGE_DPI = 300
DEFAULT_DPI = 150


class ConversionError(Exception):
    """A file could not be converted or read."""


class Cancelled(Exception):
    """The merge was cancelled by the caller."""


@dataclass
class Source:
    path: Path
    pages: str = ""


@dataclass
class Options:
    image_size: str = "A4"
    margin_mm: int = 10
    text_size: str = "A4"
    text_margin_mm: int = 15
    text_font: str = ""
    text_pt: int = 10
    bookmarks: bool = True


def classify(path):
    """Return the file kind: pdf, image, office, text, or None if unsupported."""
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXT:
        return "image"
    if ext in OFFICE_EXT:
        return "office"
    if ext in TEXT_EXT:
        return "text"
    return None


def parse_pages(spec, total):
    """Turn a spec such as '1-3,5,8-' into zero-based page indexes."""
    if not spec.strip():
        return list(range(total))
    pages = []
    for part in spec.split(","):
        part = part.strip()
        lo, sep, hi = part.partition("-")
        try:
            if not part:
                raise ValueError
            first = int(lo) if lo.strip() else 1
            last = (int(hi) if hi.strip() else total) if sep else first
        except ValueError:
            raise ValueError(f"Invalid page range '{part}'") from None
        if first < 1 or last > total or first > last:
            raise ValueError(f"Page range '{part}' is outside 1-{total}")
        pages.extend(range(first - 1, last))
    return pages


def open_pdf(path):
    """Open a PDF, decrypting it when it has no password."""
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ConversionError("File is password protected")
    return reader


def inspect(path):
    """Validate a file and return its page count for PDFs, otherwise None."""
    kind = classify(path)
    if kind is None:
        raise ConversionError("Unsupported file type")
    if kind == "pdf":
        return len(open_pdf(path).pages)
    return None


def _flatten(img):
    if img.mode in ("RGBA", "LA", "P") and (img.mode != "P" or "transparency" in img.info):
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, "white")
        background.paste(img, mask=img.getchannel("A"))
        return background
    return img.convert("RGB")


def _fit(img, size, margin_mm):
    w_mm, h_mm = PAGE_MM[size]
    if img.width > img.height:
        w_mm, h_mm = h_mm, w_mm
    page_w = round(w_mm / 25.4 * IMAGE_DPI)
    page_h = round(h_mm / 25.4 * IMAGE_DPI)
    margin = round(margin_mm / 25.4 * IMAGE_DPI)
    scale = min(max(page_w - 2 * margin, 1) / img.width, max(page_h - 2 * margin, 1) / img.height)
    new_size = (max(round(img.width * scale), 1), max(round(img.height * scale), 1))
    page = Image.new("RGB", (page_w, page_h), "white")
    page.paste(img.resize(new_size, Image.LANCZOS), ((page_w - new_size[0]) // 2, (page_h - new_size[1]) // 2))
    return page


def image_to_pdf(src, out, opts):
    with Image.open(src) as im:
        dpi = im.info.get("dpi", (0, 0))[0]
        resolution = dpi if dpi > 0 else DEFAULT_DPI
        frames = [im.copy()]
        if im.format == "TIFF":
            frames = []
            for index in range(getattr(im, "n_frames", 1)):
                im.seek(index)
                frames.append(im.copy())
    pages = [_flatten(ImageOps.exif_transpose(f)) for f in frames]
    if opts.image_size != "original":
        pages = [_fit(p, opts.image_size, opts.margin_mm) for p in pages]
        resolution = IMAGE_DPI
    pages[0].save(out, "PDF", resolution=resolution, save_all=True, append_images=pages[1:])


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


def _office_com(src, out):
    import pythoncom
    import win32com.client

    ext = src.suffix.lower()
    pythoncom.CoInitialize()
    app = None
    try:
        if ext in WORD_EXT:
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3
            doc = app.Documents.Open(str(src), ReadOnly=True, AddToRecentFiles=False)
            try:
                doc.ExportAsFixedFormat(str(out), 17)
            finally:
                doc.Close(False)
        elif ext in EXCEL_EXT:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            app.AutomationSecurity = 3
            book = app.Workbooks.Open(str(src), 0, True)
            try:
                book.ExportAsFixedFormat(0, str(out))
            finally:
                book.Close(False)
        else:
            app = win32com.client.DispatchEx("PowerPoint.Application")
            app.AutomationSecurity = 3
            deck = app.Presentations.Open(str(src), True, False, False)
            try:
                deck.SaveAs(str(out), 32)
            finally:
                deck.Close()
    finally:
        if app is not None:
            app.Quit()
        pythoncom.CoUninitialize()


def _find_soffice():
    found = shutil.which("soffice")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            exe = Path(base) / "LibreOffice" / "program" / "soffice.exe"
            if exe.exists():
                return str(exe)
    return None


def _office_libreoffice(src, workdir):
    exe = _find_soffice()
    if exe is None:
        raise ConversionError("LibreOffice is not installed")
    profile = (workdir / "lo-profile").as_uri()
    subprocess.run(
        [exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
         "--outdir", str(workdir), str(src)],
        check=True, capture_output=True, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    out = workdir / (src.stem + ".pdf")
    if not out.exists():
        raise ConversionError("LibreOffice produced no output")
    return out


def office_to_pdf(src, workdir):
    """Convert with Microsoft Office when available, otherwise LibreOffice."""
    out = workdir / (src.stem + ".pdf")
    errors = []
    try:
        _office_com(src, out)
        if out.exists():
            return out
        errors.append("Office produced no output")
    except Exception as exc:
        errors.append(f"Office: {exc}")
    out.unlink(missing_ok=True)
    try:
        return _office_libreoffice(src, workdir)
    except Exception as exc:
        errors.append(f"LibreOffice: {exc}")
    raise ConversionError("Needs Microsoft Office or LibreOffice. " + "; ".join(errors))


def to_pdf(src, workdir, opts):
    """Return a PDF path for the source, converting it into workdir if needed."""
    src = Path(src).resolve()
    kind = classify(src)
    if kind == "pdf":
        return src
    if kind is None:
        raise ConversionError("Unsupported file type")
    sub = Path(tempfile.mkdtemp(dir=workdir))
    out = sub / (src.stem + ".pdf")
    if kind == "image":
        image_to_pdf(src, out, opts)
    elif kind == "text":
        text_to_pdf(src, out, opts)
    else:
        return office_to_pdf(src, sub)
    return out


def merge(sources, out_path, opts=None, progress=None, cancelled=lambda: False):
    """Merge sources into out_path and return a list of (name, error) for skipped files."""
    opts = opts or Options()
    out_path = Path(out_path)
    writer = PdfWriter()
    skipped = []
    with tempfile.TemporaryDirectory() as tmp:
        for index, source in enumerate(sources):
            if cancelled():
                raise Cancelled()
            if progress:
                progress(index, len(sources), source.path.name)
            try:
                reader = open_pdf(to_pdf(source.path, Path(tmp), opts))
                pages = parse_pages(source.pages, len(reader.pages))
                start = len(writer.pages)
                for page in pages:
                    writer.add_page(reader.pages[page])
                if opts.bookmarks and pages:
                    writer.add_outline_item(title=source.path.stem, page_number=start)
            except Exception as exc:
                skipped.append((source.path.name, str(exc) or type(exc).__name__))
        if not writer.pages:
            raise ConversionError("No pages to merge")
        part = out_path.with_name(out_path.name + ".part")
        try:
            with open(part, "wb") as handle:
                writer.write(handle)
            os.replace(part, out_path)
        finally:
            part.unlink(missing_ok=True)
    if progress:
        progress(len(sources), len(sources), "")
    return skipped
