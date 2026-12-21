"""The operations of the Pages tool: extract, delete, split, rotate, reorder, reverse, blank pages, resize, two per sheet."""
import re
import shutil
import tempfile
from pathlib import Path

import numpy
import pypdfium2
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import ArrayObject, DecodedStreamObject, FloatObject, NameObject

from doculoom.engine.convert import flattened
from doculoom.engine.copying import copy_pages, set_labels
from doculoom.engine.kinds import Cancelled, ConversionError
from doculoom.engine.pages import large_streams, open_pdf, parse_pages
from doculoom.engine.protect import save_new

OPERATIONS = {
    "extract": "Extract pages", "delete": "Delete pages", "split": "Split", "rotate": "Rotate",
    "reorder": "Reorder pages", "reverse": "Reverse pages", "blanks": "Remove blank pages",
    "insert": "Insert blank pages", "resize": "Resize", "twoup": "Two pages per sheet",
}
PAPER = {"A4": (595.276, 841.89), "Letter": (612.0, 792.0)}
PAPER_SUFFIX = {"A4": "a4", "Letter": "letter"}
# For each sensitivity: how much darker than the paper a pixel must be, how many dark pixels the densest block must
# hold, and how many dark pixels the page must hold, for the page to count as having content.
SENSITIVITY = {"Strict": (40, 1, 1), "Normal": (70, 10, 10), "Loose": (70, 10, 600)}
BLANK_SCALE = 1.0
BLANK_BLOCK = 24
BLANK_EDGE = 0.04
BLANK_TEXT_CHARACTERS = 10
QUIET_NOTES = ("/Link", "/Popup")
ANNOTATION_POINTS = ("/Rect", "/QuadPoints", "/InkList", "/Vertices", "/L")
BOXES = ("/CropBox", "/TrimBox", "/BleedBox", "/ArtBox")
MAX_PARTS = 5000


def _required(spec, message):
    if not spec.strip():
        raise ConversionError(message)


def parse_insert(spec, total):
    """Return the zero-based pages after which a blank page goes; "end" is after the last page."""
    spec = spec.strip()
    if not spec:
        raise ConversionError("Type the pages to insert after, or end")
    places = set()
    for part in spec.split(","):
        if part.strip().lower() == "end":
            places.add(total - 1)
        else:
            places.update(parse_pages(part, total))
    return sorted(places)


def new_order(spec, total):
    """Return the zero-based pages in the order typed, followed by the pages that were not typed."""
    _required(spec, "Type the new page order")
    listed = parse_pages(spec, total)
    seen = set()
    for page in listed:
        if page in seen:
            raise ConversionError(f"Page {page + 1} is listed twice")
        seen.add(page)
    return listed + [page for page in range(total) if page not in seen]


def spec_problem(settings, spec, total):
    """Return why the Pages column cannot be used for the operation, or an empty string."""
    try:
        operation = settings.operation
        if operation == "extract":
            _required(spec, "Type the pages to keep")
        elif operation == "delete":
            _required(spec, "Type the pages to remove")
        elif operation == "insert":
            parse_insert(spec, total)
            return ""
        elif operation == "reorder":
            new_order(spec, total)
            return ""
        elif operation == "split" and settings.split_mode == "ranges" and spec.strip():
            raise ConversionError("Typed ranges replace the Pages column; clear it")
        if spec.strip():
            parse_pages(spec, total)
    except (ConversionError, ValueError) as exc:
        return str(exc)
    return ""


class _Job:
    """What one operation needs to know about the file it works on."""

    def __init__(self, source, total, settings, folder, on_page, cancelled):
        self.source, self.total, self.settings, self.folder = source, total, settings, folder
        self.on_page, self.cancelled = on_page, cancelled

    @property
    def spec(self):
        return self.source.pages

    def open_reader(self):
        return open_pdf(self.source.path, self.source.password)

    def copy(self, order):
        """Return a writer with the pages in this order, and their labels."""
        def progress(count):
            if self.cancelled():
                raise Cancelled()
            if self.on_page:
                self.on_page(count)

        return copy_pages(self.open_reader, order, progress)

    def tick(self, count):
        if self.cancelled():
            raise Cancelled()
        if self.on_page:
            self.on_page(count)


def _finished(writer, labels):
    set_labels(writer, labels)
    return writer


def _extract(job):
    _required(job.spec, "Type the pages to keep")
    writer, labels = job.copy(parse_pages(job.spec, job.total))
    return [(_finished(writer, labels), "extracted")], ""


def _delete(job):
    _required(job.spec, "Type the pages to remove")
    gone = set(parse_pages(job.spec, job.total))
    keep = [page for page in range(job.total) if page not in gone]
    if not keep:
        raise ConversionError("Every page would be deleted")
    writer, labels = job.copy(keep)
    return [(_finished(writer, labels), "trimmed")], ""


def _groups(job):
    settings = job.settings
    if settings.split_mode == "ranges":
        if job.spec.strip():
            raise ConversionError("Typed ranges replace the Pages column; clear it")
        parts = [part for part in settings.split_ranges.split(",") if part.strip()]
        if not parts:
            raise ConversionError("Type the ranges to split at, such as 1-3,4-9")
        return [parse_pages(part, job.total) for part in parts]
    pages = parse_pages(job.spec, job.total)
    size = 1 if settings.split_mode == "every" else max(settings.split_every, 1)
    return [pages[start:start + size] for start in range(0, len(pages), size)]


def _split(job):
    groups = _groups(job)
    if len(groups) > MAX_PARTS:
        raise ConversionError(f"That would make more than {MAX_PARTS} files")
    width = max(2, len(str(len(groups))))
    built = []
    for number, group in enumerate(groups, 1):
        writer, labels = job.copy(group)
        built.append((_finished(writer, labels), f"part{number:0{width}d}"))
        job.tick(number)
    return built, f"Split into {len(built)} file(s)"


def _rotate(job):
    writer, labels = job.copy(list(range(job.total)))
    angle = job.settings.angle % 360
    for page in parse_pages(job.spec, job.total):
        writer.pages[page].rotation = (writer.pages[page].rotation + angle) % 360
    return [(_finished(writer, labels), "rotated")], ""


def _reorder(job):
    writer, labels = job.copy(new_order(job.spec, job.total))
    return [(_finished(writer, labels), "reordered")], ""


def _reverse(job):
    places = sorted(set(parse_pages(job.spec, job.total)))
    order = list(range(job.total))
    for place, page in zip(places, reversed(places)):
        order[place] = page
    writer, labels = job.copy(order)
    return [(_finished(writer, labels), "reversed")], ""


def _is_blank(page, tolerance, block_least, total_least):
    """Return whether the rendered page has no mark that is dark, dense, and large enough to be content.

    The edges of the page are left out, because scanners shade them.
    """
    grey = numpy.asarray(page.render(scale=BLANK_SCALE, may_draw_forms=False, grayscale=True).to_pil().convert("L"))
    height, width = grey.shape
    top, side = round(height * BLANK_EDGE), round(width * BLANK_EDGE)
    inner = grey[top:height - top, side:width - side]
    paper = int(numpy.bincount(inner.ravel(), minlength=256).argmax())
    dark = inner < paper - tolerance
    if int(dark.sum()) >= total_least:
        rows, columns = dark.shape[0] // BLANK_BLOCK * BLANK_BLOCK, dark.shape[1] // BLANK_BLOCK * BLANK_BLOCK
        blocks = dark[:rows, :columns].reshape(rows // BLANK_BLOCK, BLANK_BLOCK, columns // BLANK_BLOCK, BLANK_BLOCK)
        if blocks.size and int(blocks.sum(axis=(1, 3)).max()) >= block_least:
            return False
    text = page.get_textpage().get_text_range()
    return sum(char.isalnum() for char in text) < BLANK_TEXT_CHARACTERS


def _has_notes(page):
    """Return whether a page carries form fields or notes, which are not drawn into the picture of the page."""
    notes = page.get("/Annots")
    return any(note.get_object().get("/Subtype") not in QUIET_NOTES for note in (notes.get_object() if notes is not None else []))


def blank_pages(path, password, pages, sensitivity, on_page=None, cancelled=lambda: False):
    """Return which of the zero-based pages look blank."""
    setting = SENSITIVITY[sensitivity]
    reader = open_pdf(path, password)
    document = pypdfium2.PdfDocument(str(path), password=password or None)
    try:
        found = []
        for count, number in enumerate(pages, 1):
            if cancelled():
                raise Cancelled()
            page = document[number]
            try:
                if not _has_notes(reader.pages[number]) and _is_blank(page, *setting):
                    found.append(number)
            finally:
                page.close()
            if on_page:
                on_page(count)
        return found
    finally:
        document.close()


def _listed(pages):
    """Return zero-based pages as text such as 1-3, 7."""
    pages, parts, start = sorted(pages), [], None
    for index, page in enumerate(pages):
        if start is None:
            start = page
        if index + 1 == len(pages) or pages[index + 1] != page + 1:
            parts.append(str(start + 1) if start == page else f"{start + 1}-{page + 1}")
            start = None
    return ", ".join(parts)


def _blanks(job):
    chosen = parse_pages(job.spec, job.total)
    found = set(blank_pages(job.source.path, job.source.password, chosen, job.settings.sensitivity,
                            job.on_page, job.cancelled))
    if not found:
        return [], "No blank pages found"
    keep = [page for page in range(job.total) if page not in found]
    if not keep:
        raise ConversionError("Every page looks blank")
    writer, labels = job.copy(keep)
    return [(_finished(writer, labels), "no-blanks")], f"Removed page(s) {_listed(found)}"


def _visible_size(page):
    box = page.cropbox
    width, height = float(box.width), float(box.height)
    return (height, width) if page.rotation % 180 else (width, height)


def _insert(job):
    places = parse_insert(job.spec, job.total)
    writer, labels = job.copy(list(range(job.total)))
    sizes = [_visible_size(page) for page in writer.pages]
    for place in reversed(places):
        for _ in range(job.settings.blanks):
            writer.insert_blank_page(*sizes[place], index=place + 1)
        if labels is not None:
            labels[place + 1:place + 1] = [""] * job.settings.blanks
    return [(_finished(writer, labels), "with-blanks")], f"Added {len(places) * job.settings.blanks} blank page(s)"


def _moved(values, scale, shift_x, shift_y):
    """Return a list of coordinates, or a list of such lists, after scaling and shifting them."""
    result = ArrayObject()
    for index, value in enumerate(values):
        value = value.get_object()
        if isinstance(value, ArrayObject):
            result.append(_moved(value, scale, shift_x, shift_y))
        else:
            result.append(FloatObject(float(value) * scale + (shift_x if index % 2 == 0 else shift_y)))
    return result


def _fit_page(writer, page, size):
    """Scale a page to fit in the size without stretching it, centre it, and move its notes with it."""
    box = page.cropbox
    left, bottom = float(box.left), float(box.bottom)
    width, height = float(box.width), float(box.height)
    turned = page.rotation % 180
    visible_wide = (height if turned else width) > (width if turned else height)
    target_width, target_height = size if not visible_wide else (size[1], size[0])
    new_width, new_height = (target_height, target_width) if turned else (target_width, target_height)
    scale = min(new_width / width, new_height / height)
    shift_x = (new_width - width * scale) / 2 - left * scale
    shift_y = (new_height - height * scale) / 2 - bottom * scale
    data = page.get_contents().get_data() if page.get_contents() is not None else b""
    content = DecodedStreamObject()
    content.set_data(
        f"q {scale:.6f} 0 0 {scale:.6f} {shift_x:.4f} {shift_y:.4f} cm {left:.4f} {bottom:.4f} {width:.4f} {height:.4f} re W n\n"
        .encode() + data + b"\nQ")
    page[NameObject("/Contents")] = writer._add_object(content)
    for name in BOXES:
        page.pop(name, None)
    page.mediabox.lower_left = (0, 0)
    page.mediabox.upper_right = (new_width, new_height)
    notes = page.get("/Annots")
    for note in notes.get_object() if notes is not None else []:
        note = note.get_object()
        for key in ANNOTATION_POINTS:
            if key in note:
                note[NameObject(key)] = _moved(note[key], scale, shift_x, shift_y)


def _resize(job):
    paper = job.settings.paper
    writer, labels = job.copy(list(range(job.total)))
    for count, page in enumerate(parse_pages(job.spec, job.total), 1):
        _fit_page(writer, writer.pages[page], PAPER[paper])
        job.tick(count)
    return [(_finished(writer, labels), PAPER_SUFFIX[paper])], ""


def _two_up(job):
    pages = parse_pages(job.spec, job.total)
    chosen, _ = job.copy(pages)
    subset = job.folder / "chosen.pdf"
    with open(subset, "wb") as handle:
        chosen.write(handle)
    flat = flattened(subset, job.folder, job.cancelled)
    source = PdfWriter(clone_from=str(flat))
    sheet_width, sheet_height = (max(PAPER[job.settings.paper]), min(PAPER[job.settings.paper]))
    writer = PdfWriter()
    cell = sheet_width / 2
    for first in range(0, len(source.pages), 2):
        sheet = writer.add_blank_page(sheet_width, sheet_height)
        for side, page in enumerate(source.pages[first:first + 2]):
            page.transfer_rotation_to_content()
            box = page.cropbox
            width, height = float(box.width), float(box.height)
            scale = min(cell / width, sheet_height / height)
            shift_x = side * cell + (cell - width * scale) / 2 - float(box.left) * scale
            shift_y = (sheet_height - height * scale) / 2 - float(box.bottom) * scale
            sheet.merge_transformed_page(page, Transformation().scale(scale, scale).translate(shift_x, shift_y))
        sheet.pop("/Annots", None)
        job.tick(min(first + 2, len(source.pages)))
    if source.metadata:
        writer.add_metadata({key: str(value) for key, value in source.metadata.items() if isinstance(value, str)})
    note = "Bookmarks, links, and notes are not kept"
    if flat != subset:
        note += "; form fields became fixed text"
    return [(writer, "2up")], note


_OPERATIONS = {
    "extract": _extract, "delete": _delete, "split": _split, "rotate": _rotate, "reorder": _reorder,
    "reverse": _reverse, "blanks": _blanks, "insert": _insert, "resize": _resize, "twoup": _two_up,
}


@large_streams
def pages_file(source, out_dir, work, settings, output_password="", on_page=None, cancelled=lambda: False):
    """Apply the operation to one PDF and return the files written into out_dir and a note about them.

    output_password protects every file written.
    """
    original = source.origin or source.path
    folder = Path(tempfile.mkdtemp(dir=work))
    try:
        total = len(open_pdf(source.path, source.password).pages)
        if not total:
            raise ConversionError("The file has no pages")
        problem = spec_problem(settings, source.pages, total)
        if problem:
            raise ConversionError(problem)
        built, note = _OPERATIONS[settings.operation](_Job(source, total, settings, folder, on_page, cancelled))
        written = []
        for number, (writer, suffix) in enumerate(built):
            staged = folder / f"result{number}.pdf"
            with open(staged, "wb") as handle:
                writer.write(handle)
            written.append(save_new(staged, Path(out_dir) / f"{original.stem}_{suffix}.pdf", output_password))
        return written, note
    finally:
        shutil.rmtree(folder, ignore_errors=True)
