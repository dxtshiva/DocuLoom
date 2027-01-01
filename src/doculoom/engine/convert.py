"""Convert a file into another format."""
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from doculoom.engine import ghostscript
from doculoom.engine.images import _flatten, wide_grey
from doculoom.engine.kinds import (
    EXCEL_EXT, MAX_TIFF_PAGES, POWERPOINT_EXT, WORD_EXT, ConversionError, Options, Source, classify,
)
from doculoom.engine.merge import merge, to_pdf
from doculoom.engine.office import convert_office
from doculoom.engine.shaped import COMPLEX_SCRIPTS
from doculoom.engine.pages import large_streams, listed_pages, open_pdf, parse_pages
from doculoom.engine.protect import save_new
from doculoom.engine.report import Report
from doculoom.engine.report import text as report_text
from doculoom.engine.unfinished import kept_pages
from doculoom.engine.word import pdf_to_docx

MAX_PAGE_PIXELS = 250_000_000
IMAGE_TARGETS = ("jpg", "png", "tiff", "bmp")
SAME_FORMAT = {"jpeg": "jpg", "tif": "tiff", "htm": "html"}
# Each entry is (file extension, Ghostscript options).
PAGE_DEVICES = {
    "jpg": ("jpg", ["-sDEVICE=jpeg", "-dJPEGQ=90"]),
    "png": ("png", ["-sDEVICE=png16m"]),
    "tiff": ("tif", ["-sDEVICE=tiff24nc", "-sCompression=lzw"]),
}


# Each entry is (file extension, Pillow format, save options).
IMAGE_SAVES = {
    "jpg": ("jpg", "JPEG", {"quality": 90, "optimize": True}),
    "png": ("png", "PNG", {"optimize": True}),
    "tiff": ("tif", "TIFF", {"compression": "tiff_lzw"}),
    "bmp": ("bmp", "BMP", {}),
}


def targets(path):
    """Return the formats a file can be converted to."""
    path = Path(path)
    ext = path.suffix.lower()
    kind = classify(path)
    if kind == "pdf":
        return {"jpg", "png", "tiff", "docx", "txt"}
    if kind == "image":
        return {"pdf", *IMAGE_TARGETS}
    if ext in WORD_EXT:
        return {"pdf", "docx", "doc", "rtf"}
    if ext in EXCEL_EXT:
        return {"pdf", "xlsx", "xls", "csv"}
    if ext in POWERPOINT_EXT:
        return {"pdf", "pptx", "ppt"}
    return {"pdf"} if kind == "text" else set()


def why_not(path, target):
    """Return why a file cannot be converted to the target, or an empty string."""
    ext = Path(path).suffix.lower()[1:]
    if SAME_FORMAT.get(ext, ext) == target:
        return f"Already {target.upper()}"
    return "" if target in targets(path) else f"Cannot become {target.upper()}"


def _chosen_pages(source, folder, cancelled):
    """Return a PDF to read and the zero-based page numbers it holds.

    A page range or encryption is applied to a plain copy in folder.
    """
    reader = open_pdf(source.path, source.password)
    pages = parse_pages(source.pages, len(reader.pages))
    if not source.pages.strip() and not reader.is_encrypted:
        return Path(source.path), pages
    copy = folder / "pages.pdf"
    merge([Source(source.path, source.pages, password=source.password)], copy, Options(bookmarks=False),
          cancelled=cancelled)
    return copy, pages


def _check_page_sizes(pdf, dpi):
    """Raise ConversionError when a page would need more pixels than can be drawn at this resolution."""
    for number, page in enumerate(open_pdf(pdf).pages, 1):
        try:
            unit = float(page.get("/UserUnit", 1.0) or 1.0)
        except (TypeError, ValueError):
            unit = 1.0
        pixels = float(page.cropbox.width) * float(page.cropbox.height) * (unit * dpi / 72) ** 2
        if pixels > MAX_PAGE_PIXELS:
            raise ConversionError(f"Page {number} is too large to draw at {dpi} DPI")


def _page_pictures(source, stem, target, folder, dpi, on_page, cancelled):
    """Render each chosen page and return (file, name) pairs."""
    pdf, pages = _chosen_pages(source, folder, cancelled)
    _check_page_sizes(pdf, dpi)
    suffix, device = PAGE_DEVICES[target]
    pattern = str(folder).replace("%", "%%")
    ghostscript.run(
        [*device, f"-r{dpi}", "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4", "-dUseCropBox",
         f"-sOutputFile={pattern}\\page%d.{suffix}"], pdf, on_page=on_page, cancelled=cancelled)
    width = max(2, len(str(max(pages) + 1)))
    return [(folder / f"page{index}.{suffix}", f"{stem}_{page + 1:0{width}d}.{suffix}")
            for index, page in enumerate(pages, 1)]


def _text(source, stem, folder, on_page, cancelled):
    """Extract the text of the chosen pages."""
    pdf, _ = _chosen_pages(source, folder, cancelled)
    out = folder / "text.txt"
    ghostscript.run(["-sDEVICE=txtwrite", ghostscript.output_arg(out)], pdf, on_page=on_page, cancelled=cancelled)
    shaped = _complex_text(pdf)
    if shaped:
        out.write_text(shaped, encoding="utf-8")
    if not out.read_bytes().strip():
        raise ConversionError("No text found in this PDF")
    return [(out, f"{stem}.txt")]


def _complex_text(pdf):
    """Return the text of a PDF read from its text layer when it holds Indic, Arabic, or Hebrew script, else None.

    Ghostscript mixes up the letters of such scripts, so the text layer is read instead.
    """
    try:
        pages = [page.extract_text() for page in open_pdf(pdf).pages]
    except Exception:
        return None
    return "\n\f".join(pages) if any(COMPLEX_SCRIPTS.search(text) for text in pages) else None


def _for_target(frame, target):
    """Return the frame in a colour mode the target format can hold."""
    wide = frame.mode == "F" or frame.mode.startswith("I")
    if target in ("jpg", "bmp") and frame.mode not in ("RGB", "L"):
        return wide_grey(frame, 8) if wide else _flatten(frame)
    if target == "png" and wide and frame.mode != "I;16":
        return wide_grey(frame, 16)
    if target == "png" and frame.mode == "CMYK":
        return frame.convert("RGB")
    return frame


def _picture(source, stem, target, folder):
    """Save an image in another format, one file per TIFF page."""
    with Image.open(source.path) as image:
        count = getattr(image, "n_frames", 1) if image.format == "TIFF" else 1
        if count > MAX_TIFF_PAGES:
            raise ConversionError(f"TIFF has more than {MAX_TIFF_PAGES} pages")
        info = {key: image.info[key] for key in ("dpi", "icc_profile") if image.info.get(key)}
        frames = []
        for index in range(count):
            image.seek(index)
            frames.append(ImageOps.exif_transpose(image.copy()))
    suffix, kind, options = IMAGE_SAVES[target]
    staged = []
    for number, frame in enumerate(frames, 1):
        converted = _for_target(frame, target)
        extra = dict(info, **options)
        if frame.mode == "CMYK" and converted.mode != "CMYK":
            extra.pop("icc_profile", None)
        out = folder / f"picture{number}.{suffix}"
        converted.save(out, kind, **extra)
        width = max(2, len(str(count)))
        staged.append((out, f"{stem}.{suffix}" if count == 1 else f"{stem}_{number:0{width}d}.{suffix}"))
    return staged


def flattened(pdf, folder, cancelled):
    """Return a PDF with form values, stamps, and text notes drawn into the page content."""
    drawn = ("/Widget", "/FreeText", "/Stamp")
    if not any(note.get_object().get("/Subtype") in drawn
               for page in open_pdf(pdf).pages for note in page.get("/Annots", [])):
        return pdf
    out = folder / "flat.pdf"
    ghostscript.run(["-sDEVICE=pdfwrite", "-dPreserveAnnots=false", *ghostscript.LOSSLESS_IMAGES,
                     ghostscript.output_arg(out)], pdf, cancelled=cancelled)
    return out


def _word_document(source, stem, folder, opts, on_page, cancelled, kept):
    """Make a .docx from a PDF and return (file, name) pairs and a note."""
    pdf, pages = _chosen_pages(source, folder, cancelled)
    listed = listed_pages(opts.ocr_pages, len(open_pdf(source.path, source.password).pages)) if opts.ocr_pages else set()
    out = folder / "layout.docx"
    report = Report()
    note = pdf_to_docx(flattened(pdf, folder, cancelled), out, on_page, cancelled, opts.ocr_languages, opts.ocr_force,
                       report, {place for place, page in enumerate(pages) if page in listed}, kept)
    report.listed = opts.ocr_pages
    staged = [(out, f"{stem}.docx")]
    if any(page.how != "text layer" for page in report.pages):
        written = folder / "report.txt"
        written.write_text(report_text(report, f"{stem}.pdf", datetime.now()), encoding="utf-8")
        staged.append((written, f"{stem}_report.txt"))
        note = "; ".join([note, "A result report was saved next to the Word file"])
    return staged, note


def _office(source, stem, target, folder, cancelled, notes):
    """Save an Office file in another format."""
    staged = []
    for path, sheet in convert_office(Path(source.path).resolve(), folder, target, cancelled, notes):
        suffix = "" if sheet is None else "_" + re.sub(r'[<>:"/\\|?*]', "_", sheet)
        staged.append((path, f"{stem}{suffix}.{target}"))
    return staged


@large_streams
def convert_file(source, out_dir, target, work, opts=None, output_password="", dpi=150, on_page=None,
                 cancelled=lambda: False):
    """Convert one source into out_dir and return the files written and a note about them.

    output_password protects a PDF result. dpi applies to pictures of PDF pages.
    """
    original = source.origin or source.path
    folder = Path(tempfile.mkdtemp(dir=work))
    note, notes, kept = "", [], None
    try:
        if target == "pdf":
            staged = [(to_pdf(source.path, folder, opts or Options(), cancelled), f"{original.stem}.pdf")]
        elif classify(source.path) == "office":
            staged = _office(source, original.stem, target, folder, cancelled, notes)
        elif classify(source.path) == "image":
            staged = _picture(source, original.stem, target, folder)
        elif target == "docx":
            kept = kept_pages(source, opts or Options())
            staged, note = _word_document(source, original.stem, folder, opts or Options(), on_page, cancelled, kept)
        elif target in PAGE_DEVICES:
            staged = _page_pictures(source, original.stem, target, folder, dpi, on_page, cancelled)
        else:
            staged = _text(source, original.stem, folder, on_page, cancelled)
        written = []
        for path, name in staged:
            written.append(save_new(path, Path(out_dir) / name, output_password if target == "pdf" else ""))
        if kept:
            kept.clear()
        return written, "; ".join(filter(None, [note, *notes]))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
