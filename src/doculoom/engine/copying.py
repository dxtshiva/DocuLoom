"""Copy pages from PDFs onto a writer, keeping forms, bookmarks, links, labels, attachments, and the open action."""
import itertools

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject

from doculoom.engine.mergeparts import copy_attachments, labels_of, open_action, prefix_destinations


class Writer(PdfWriter):
    """PdfWriter that calls on_page after each page it adds."""

    on_page = None

    def add_page(self, page, excluded_keys=()):
        added = super().add_page(page, excluded_keys)
        if self.on_page:
            self.on_page()
        return added


def runs(pages):
    """Split a page list into runs that hold each page only once."""
    run = []
    for page in pages:
        if page in run:
            yield run
            run = []
        run.append(page)
    if run:
        yield run


def prepare_form(reader, names):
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


def drop_pages(writer, start):
    """Remove the pages after the first start pages, and what only they used."""
    while len(writer.pages) > start:
        writer.remove_page(len(writer.pages) - 1)
    writer.compress_identical_objects(remove_duplicates=False, remove_unreferenced=True)


def append_pages(writer, open_reader, pages, names, prefix="", outline=False):
    """Copy zero-based pages of the PDF that open_reader() opens onto the writer.

    A prefix renames the destinations of the file, and outline copies the bookmarks of the pages. Return the last
    reader opened (None when pages is empty), whether viewers must redraw the form fields, the page label of each page,
    and whether the file has page labels.
    """
    reader, redraw, labels, labelled = None, False, [], False
    for run in runs(pages):
        reader = open_reader()
        redraw = prepare_form(reader, names) or redraw
        if prefix:
            try:
                prefix_destinations(reader, prefix)
            except Exception:
                pass
        writer.append(reader, pages=run, import_outline=outline)
        given = labels_of(reader, run)
        labelled = labelled or given is not None
        labels.extend(given if given is not None else [str(page + 1) for page in run])
    return reader, redraw, labels, labelled


def copy_pages(open_reader, pages, on_page=None):
    """Return a Writer holding the zero-based pages of one PDF with everything that belongs to them.

    That is its form fields, bookmarks, links, labels, attached files, open action, and document information. The
    labels are returned too, so that a caller who adds pages can change them before calling set_labels.
    """
    writer = Writer()
    writer.on_page = (lambda: on_page(len(writer.pages))) if on_page else None
    reader, redraw, labels, labelled = append_pages(writer, open_reader, pages, set(), outline=True)
    if reader is not None:
        copy_attachments(reader, writer, set())
        jump = open_action(open_reader(), pages, writer, 0)
        if jump is not None:
            writer.root_object[NameObject("/OpenAction")] = jump
        if reader.metadata:
            writer.add_metadata({key: str(value) for key, value in reader.metadata.items() if isinstance(value, str)})
    if redraw:
        writer.set_need_appearances_writer(True)
    return writer, (labels if labelled else None)


def set_labels(writer, labels):
    """Give each page of the writer its label, when the labels are not None."""
    for number, label in enumerate(labels or []):
        writer.set_page_label(number, number, prefix=label)
