"""Convert sources to PDF and merge them into one file."""
import itertools
import os
import tempfile
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject

from doculoom.engine.images import image_to_pdf
from doculoom.engine.kinds import Cancelled, ConversionError, MergeResult, Options, classify
from doculoom.engine.office import office_to_pdf
from doculoom.engine.pages import open_pdf, parse_pages
from doculoom.engine.protect import encrypt
from doculoom.engine.text import text_to_pdf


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


class _Writer(PdfWriter):
    """PdfWriter that calls on_page after each page it adds."""

    on_page = None

    def add_page(self, page, excluded_keys=()):
        added = super().add_page(page, excluded_keys)
        if self.on_page:
            self.on_page()
        return added


def _runs(pages):
    """Split a page list into runs that hold each page only once."""
    run = []
    for page in pages:
        if page in run:
            yield run
            run = []
        run.append(page)
    if run:
        yield run


def _prepare_form(reader, names):
    """Ready a file's form for copying and return whether viewers must redraw its fields.

    Signature and XFA entries are left out. A form whose field names are already
    in names is grouped under a new name, and names is updated.
    """
    acro = reader.root_object.get("/AcroForm")
    acro = None if acro is None else acro.get_object()
    if not isinstance(acro, DictionaryObject):
        return False
    for key in ("/SigFlags", "/XFA"):
        acro.pop(key, None)
    listed = acro.get("/Fields", ArrayObject()).get_object()
    fields = ArrayObject(
        field for field in (listed if isinstance(listed, ArrayObject) else [])
        if isinstance(field.get_object(), DictionaryObject) and field.get_object().get("/FT") != "/Sig"
    )
    acro[NameObject("/Fields")] = fields
    own = {str(field.get_object().get("/T")) for field in fields}
    if own & names:
        label = next(f"file{n}" for n in itertools.count(2) if f"file{n}" not in names)
        reader.add_form_topname(label)
        own = {label}
    names |= own
    return bool(acro.get("/NeedAppearances"))


def merge(sources, out_path, opts=None, progress=None, cancelled=lambda: False, password=""):
    """Merge sources into out_path and return a MergeResult. A password encrypts the output.

    progress(stage, done, total, label) is called with stage "convert" (files),
    "copy" (pages), and "write" (saving the output).
    """
    opts = opts or Options()
    out_path = Path(out_path)
    report = progress or (lambda *args: None)
    skipped = []
    plan = []
    with tempfile.TemporaryDirectory() as tmp:
        for index, source in enumerate(sources):
            if cancelled():
                raise Cancelled()
            original = source.origin or source.path
            report("convert", index, len(sources), original.name)
            try:
                pdf = to_pdf(source.path, Path(tmp), opts)
                pages = parse_pages(source.pages, len(open_pdf(pdf, source.password).pages))
                plan.append((pdf, pages, original, source.password))
            except (ConversionError, ValueError) as exc:
                skipped.append((original.name, str(exc)))
            except Exception:
                skipped.append((original.name, "Unreadable file"))
        report("convert", len(sources), len(sources), "")

        total = sum(len(pages) for _, pages, _, _ in plan)
        if not total:
            raise ConversionError("No pages to merge")
        writer = _Writer()
        names, redraw = set(), False

        def page_added():
            if cancelled():
                raise Cancelled()
            report("copy", len(writer.pages), total, original.name)

        writer.on_page = page_added
        for pdf, pages, original, source_password in plan:
            start = len(writer.pages)
            for run in _runs(pages):
                reader = open_pdf(pdf, source_password)
                redraw = _prepare_form(reader, names) or redraw
                writer.append(reader, pages=run, import_outline=False)
            if opts.bookmarks and pages:
                writer.add_outline_item(title=original.stem, page_number=start)
        if redraw:
            writer.set_need_appearances_writer(True)

        report("write", total, total, out_path.name)
        if password:
            encrypt(writer, password)
        part = out_path.with_name(out_path.name + ".part")
        try:
            with open(part, "wb") as handle:
                writer.write(handle)
            os.replace(part, out_path)
        finally:
            part.unlink(missing_ok=True)
    return MergeResult(pages=total, skipped=skipped)
