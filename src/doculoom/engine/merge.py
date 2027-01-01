"""Convert sources to PDF and merge them into one file."""
import os
import tempfile
from pathlib import Path

from pypdf.generic import NameObject

from doculoom.engine.copying import Writer, append_pages, drop_pages
from doculoom.engine.images import image_to_pdf
from doculoom.engine.mergeparts import copy_attachments, open_action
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


def _nothing_merged(skipped):
    """Return the error for a merge with no pages, naming why each file was left out."""
    return ConversionError("\n".join(["No pages to merge"] + [f"{name}: {reason}" for name, reason in skipped]))


@large_streams
def merge(sources, out_path, opts=None, progress=None, cancelled=lambda: False, password=""):
    """Merge sources into out_path and return a MergeResult. A password encrypts the output.

    progress(stage, done, total, label) is called with stage "read" (PDF files), "convert" (other files),
    "copy" (pages), and "write" (saving the output).
    """
    opts = opts or Options()
    out_path = Path(out_path)
    report = progress or (lambda *args: None)
    skipped = []
    plan = []
    stage = "read"
    with tempfile.TemporaryDirectory() as tmp:
        for index, source in enumerate(sources):
            if cancelled():
                raise Cancelled()
            original = source.origin or source.path
            stage = "read" if classify(source.path) == "pdf" else "convert"
            report(stage, index, len(sources), original.name)
            try:
                pdf = to_pdf(source.path, Path(tmp), opts, cancelled)
                pages = parse_pages(source.pages, len(open_pdf(pdf, source.password).pages))
                plan.append((pdf, pages, original, source.password))
            except Cancelled:
                raise
            except Exception as exc:
                skipped.append((original.name, describe_error(exc)))
        report(stage, len(sources), len(sources), "")

        total = sum(len(pages) for _, pages, _, _ in plan)
        if not total:
            raise _nothing_merged(skipped)
        writer = Writer()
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
                reader, drawn, given, has_labels = append_pages(
                    writer, lambda: open_pdf(pdf, source_password), pages, names, f"f{index}-")
                redraw = drawn or redraw
                labelled = labelled or has_labels
                labels.extend(given)
            except Cancelled:
                raise
            except Exception as exc:
                drop_pages(writer, start)
                del labels[start:]
                skipped.append((original.name, describe_error(exc, default="Could not be copied")))
                continue
            if opts.bookmarks and pages:
                writer.add_outline_item(title=original.stem, page_number=start)
            if reader is not None:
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
