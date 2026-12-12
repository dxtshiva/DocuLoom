"""Convert sources to PDF and merge them into one file."""
import os
import tempfile
from pathlib import Path

from pypdf import PdfWriter

from doculoom.engine.images import image_to_pdf
from doculoom.engine.kinds import Cancelled, ConversionError, MergeResult, Options, classify
from doculoom.engine.office import office_to_pdf
from doculoom.engine.pages import open_pdf, parse_pages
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


def merge(sources, out_path, opts=None, progress=None, cancelled=lambda: False):
    """Merge sources into out_path and return a MergeResult.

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
            report("convert", index, len(sources), source.path.name)
            try:
                pdf = to_pdf(source.path, Path(tmp), opts)
                pages = parse_pages(source.pages, len(open_pdf(pdf).pages))
                plan.append((pdf, pages, source.path))
            except (ConversionError, ValueError) as exc:
                skipped.append((source.path.name, str(exc)))
            except Exception:
                skipped.append((source.path.name, "Unreadable file"))
        report("convert", len(sources), len(sources), "")

        total = sum(len(pages) for _, pages, _ in plan)
        if not total:
            raise ConversionError("No pages to merge")
        writer = PdfWriter()
        for pdf, pages, original in plan:
            reader = open_pdf(pdf)
            start = len(writer.pages)
            for page in pages:
                if cancelled():
                    raise Cancelled()
                writer.add_page(reader.pages[page])
                report("copy", len(writer.pages), total, original.name)
            if opts.bookmarks and pages:
                writer.add_outline_item(title=original.stem, page_number=start)

        report("write", total, total, out_path.name)
        part = out_path.with_name(out_path.name + ".part")
        try:
            with open(part, "wb") as handle:
                writer.write(handle)
            os.replace(part, out_path)
        finally:
            part.unlink(missing_ok=True)
    return MergeResult(pages=total, skipped=skipped)
