"""Convert sources to PDF and merge them into one file."""
import itertools
import os
import tempfile
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject

from doculoom.engine.images import image_to_pdf
from doculoom.engine.mergeparts import copy_attachments, labels_of, open_action, prefix_destinations
from doculoom.engine.kinds import Cancelled, ConversionError, MergeResult, Options, classify, describe_error
from doculoom.engine.office import office_to_pdf
from doculoom.engine.pages import large_streams, open_pdf, parse_pages
from doculoom.engine.protect import encrypt, part_file
from doculoom.engine.text import text_to_pdf


def to_pdf(src, workdir, opts, cancelled=lambda: False):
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
        image_to_pdf(src, out, opts, cancelled)
    elif kind == "text":
        text_to_pdf(src, out, opts)
    else:
        return office_to_pdf(src, sub, cancelled)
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


def _nothing_merged(skipped):
    """Return the error for a merge with no pages, naming why each file was left out."""
    return ConversionError("\n".join(["No pages to merge"] + [f"{name}: {reason}" for name, reason in skipped]))


def _drop_pages(writer, start):
    """Remove the pages after the first start pages, and what only they used."""
    while len(writer.pages) > start:
        writer.remove_page(len(writer.pages) - 1)
    writer.compress_identical_objects(remove_duplicates=False, remove_unreferenced=True)


@large_streams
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
                pdf = to_pdf(source.path, Path(tmp), opts, cancelled)
                pages = parse_pages(source.pages, len(open_pdf(pdf, source.password).pages))
                plan.append((pdf, pages, original, source.password))
            except Cancelled:
                raise
            except Exception as exc:
                skipped.append((original.name, describe_error(exc)))
        report("convert", len(sources), len(sources), "")

        total = sum(len(pages) for _, pages, _, _ in plan)
        if not total:
            raise _nothing_merged(skipped)
        writer = _Writer()
        names, redraw = set(), False

        def page_added():
            if cancelled():
                raise Cancelled()
            report("copy", len(writer.pages), total, original.name)

        writer.on_page = page_added
        labels, labelled, attached, jump = [], False, set(), None
        for index, (pdf, pages, original, source_password) in enumerate(plan):
            start = len(writer.pages)
            try:
                for run in _runs(pages):
                    reader = open_pdf(pdf, source_password)
                    redraw = _prepare_form(reader, names) or redraw
                    try:
                        prefix_destinations(reader, f"f{index}-")
                    except Exception:
                        pass
                    writer.append(reader, pages=run, import_outline=False)
                    given = labels_of(reader, run)
                    labelled = labelled or given is not None
                    labels.extend(given if given is not None else [str(page + 1) for page in run])
            except Cancelled:
                raise
            except Exception as exc:
                _drop_pages(writer, start)
                del labels[start:]
                skipped.append((original.name, describe_error(exc, default="Could not be copied")))
                continue
            if opts.bookmarks and pages:
                writer.add_outline_item(title=original.stem, page_number=start)
            copy_attachments(reader, writer, attached)
            jump = jump or open_action(open_pdf(pdf, source_password), pages, writer, start)
        if not writer.pages:
            raise _nothing_merged(skipped)
        if redraw:
            writer.set_need_appearances_writer(True)
        if jump is not None:
            writer.root_object[NameObject("/OpenAction")] = jump
        if labelled:
            for number, label in enumerate(labels):
                writer.set_page_label(number, number, prefix=label)

        merged = len(writer.pages)
        report("write", merged, merged, out_path.name)
        if password:
            encrypt(writer, password)
        part = part_file(out_path)
        try:
            with open(part, "wb") as handle:
                writer.write(handle)
            os.replace(part, out_path)
        finally:
            part.unlink(missing_ok=True)
    return MergeResult(pages=merged, skipped=skipped)
