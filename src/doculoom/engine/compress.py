"""Compress PDFs, images, Office files, and documents."""
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

from doculoom.engine import ghostscript, ooxml, pdfimages
from doculoom.engine.images import _flatten
from doculoom.engine.kinds import OOXML_EXT, Cancelled, CompressResult, Options, classify
from doculoom.engine.merge import to_pdf
from doculoom.engine.pages import open_pdf
from doculoom.engine.protect import save_output, unique_path

# Each level is (image DPI, JPEG quality).
LEVELS = {"Light": (300, 90), "Balanced": (150, 75), "Strong": (120, 65)}
CUSTOM_DEFAULT = (150, 65)
TARGET_STEPS = ((300, 90), (150, 75), (100, 60), (85, 48), (72, 35))
FONT_SHARE = 0.25
A4_LONG_INCHES = 297 / 25.4
OUTPUT_SUFFIX = "_compressed"


def steps(dpi, quality, has_target):
    """Return the settings to try, starting with the chosen one."""
    chosen = [(dpi, quality)]
    if has_target:
        chosen += [(d, q) for d, q in TARGET_STEPS if d <= dpi and q <= quality and (d, q) != (dpi, quality)]
    return chosen


def _smallest(candidates, target):
    """Build candidates in turn and return the smallest, stopping once the target is met."""
    best = None
    for candidate in candidates:
        if best is None or candidate.stat().st_size < best.stat().st_size:
            best = candidate
        if not target or best.stat().st_size <= target:
            break
    return best


def _subset_fonts(path, work, cancelled):
    """Rewrite a PDF with Ghostscript when large fonts make up much of it, keeping the result if smaller.

    Ghostscript flattens forms, so a PDF with a form is left as it is.
    """
    reader = PdfReader(path)
    if "/AcroForm" in reader.trailer["/Root"] or pdfimages.font_bytes(path) < FONT_SHARE * Path(path).stat().st_size:
        return
    out = Path(work) / "subset.pdf"
    ghostscript.run(["-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.6", *ghostscript.LOSSLESS_IMAGES,
                     f"-sOutputFile={out}"], path, cancelled=cancelled)
    if out.stat().st_size < Path(path).stat().st_size:
        shutil.move(out, path)
    else:
        out.unlink()


def compress_pdf(src, work, settings, on_page=None, cancelled=lambda: False, password=""):
    """Write compressed versions of a PDF into work and return the best one."""
    def candidates():
        for index, (dpi, quality) in enumerate(steps(settings.dpi, settings.quality, settings.target_bytes)):
            out = Path(work) / f"pass{index}.pdf"
            pdfimages.shrink_pictures(src, out, dpi, quality, password, on_page, cancelled)
            _subset_fonts(out, work, cancelled)
            yield out

    return _smallest(candidates(), settings.target_bytes)


def _load_frames(src, dpi):
    """Return (format, frames, save options) with frames fitted to an A4 page at the given DPI."""
    limit = round(A4_LONG_INCHES * dpi)
    with Image.open(src) as img:
        kind = img.format
        source_dpi = img.info.get("dpi", (0, 0))[0]
        profile = img.info.get("icc_profile")
        frames = []
        for index in range(getattr(img, "n_frames", 1)):
            img.seek(index)
            frames.append(ImageOps.exif_transpose(img.copy()))
    scale = min(1.0, limit / max(frames[0].size))
    if scale < 1:
        frames = [f.convert("RGBA" if "transparency" in f.info else "RGB") if f.mode == "P" else f for f in frames]
        frames = [f.resize((max(round(f.width * scale), 1), max(round(f.height * scale), 1)), Image.LANCZOS)
                  for f in frames]
    extra = {}
    if source_dpi > 0:
        extra["dpi"] = (source_dpi * scale, source_dpi * scale)
    if profile:
        extra["icc_profile"] = profile
    return kind, frames, extra


def _save_image(kind, frames, extra, out, quality):
    first = frames[0]
    options = dict(extra)
    if kind == "JPEG":
        first = first if first.mode in ("RGB", "L", "CMYK") else _flatten(first)
        options.update(quality=quality, optimize=True)
    elif kind == "TIFF":
        options.update(compression="jpeg", quality=quality) if first.mode in ("RGB", "L") \
            else options.update(compression="tiff_deflate")
        if len(frames) > 1:
            options.update(save_all=True, append_images=frames[1:])
    else:
        options.update(optimize=True)
    first.save(out, kind, **options)


def compress_image(src, work, settings, to_pdf_output=False, cancelled=lambda: False):
    """Write compressed versions of an image into work and return the best one, or None."""
    with Image.open(src) as img:
        if img.format == "GIF" and getattr(img, "n_frames", 1) > 1 and not to_pdf_output:
            return None

    def candidates():
        for index, (dpi, quality) in enumerate(steps(settings.dpi, settings.quality, settings.target_bytes)):
            if cancelled():
                raise Cancelled()
            kind, frames, extra = _load_frames(src, dpi)
            if to_pdf_output:
                out = Path(work) / f"pass{index}.pdf"
                pages = [_flatten(f) for f in (frames if kind == "TIFF" else frames[:1])]
                pages[0].save(out, "PDF", resolution=max(pages[0].size) / A4_LONG_INCHES, quality=quality,
                              save_all=True, append_images=pages[1:])
            else:
                out = Path(work) / f"pass{index}{Path(src).suffix.lower()}"
                _save_image(kind, frames, extra, out, quality)
            yield out

    return _smallest(candidates(), settings.target_bytes)


def compress_office(src, work, settings, cancelled=lambda: False):
    """Write compressed versions of an Office file into work and return the best one."""
    def candidates():
        for index, (dpi, quality) in enumerate(steps(settings.dpi, settings.quality, settings.target_bytes)):
            out = Path(work) / f"pass{index}{Path(src).suffix.lower()}"
            ooxml.rewrite(src, out, round(A4_LONG_INCHES * dpi), quality, cancelled)
            yield out

    return _smallest(candidates(), settings.target_bytes)


def compress_file(source, out_dir, settings, work, on_page=None, cancelled=lambda: False, output_password=""):
    """Compress one source into out_dir and describe the outcome.

    output_password protects a PDF result, which is then saved even when it is not smaller.
    """
    original = source.origin or source.path
    kind = classify(source.path)
    folder = Path(tempfile.mkdtemp(dir=work))
    pdf = None
    if kind == "image":
        best = compress_image(source.path, folder, settings, settings.image_output == "pdf", cancelled)
    elif Path(source.path).suffix.lower() in OOXML_EXT and settings.image_output == "keep":
        best = compress_office(source.path, folder, settings, cancelled)
    else:
        pdf = source.path if kind == "pdf" else to_pdf(source.path, folder, Options())
        best = compress_pdf(Path(pdf).resolve(), folder, settings, on_page, cancelled, source.password)

    result = CompressResult(name=original.name, original_size=original.stat().st_size)
    if best is not None:
        _finish(result, best, original, out_dir, settings, folder, pdf, source.password, output_password)
    if result.status != "missed":
        shutil.rmtree(folder, ignore_errors=True)
    return result


def _finish(result, best, original, out_dir, settings, folder, pdf, password, output_password):
    """Save the best candidate, or hold it back when it misses the target."""
    protect = output_password if best.suffix.lower() == ".pdf" else ""
    result.size = best.stat().st_size
    if best.suffix.lower() == original.suffix.lower() and result.size >= result.original_size:
        if not protect:
            return
        best = folder / "original.pdf"
        PdfWriter(clone_from=open_pdf(pdf, password)).write(best)
        result.size = best.stat().st_size
    result.staged = best
    result.destination = Path(out_dir) / f"{original.stem}{OUTPUT_SUFFIX}{best.suffix.lower()}"
    if settings.target_bytes and result.size > settings.target_bytes:
        result.status = "missed"
        return
    keep(result, protect)


def compress_output(path, settings, work, on_page=None, cancelled=lambda: False):
    """Compress a merged PDF in place and describe the outcome."""
    path = Path(path)
    best = compress_pdf(path, work, settings, on_page, cancelled)
    result = CompressResult(name=path.name, original_size=path.stat().st_size, size=best.stat().st_size)
    if result.size >= result.original_size:
        return result
    result.staged = best
    result.destination = path
    if settings.target_bytes and result.size > settings.target_bytes:
        result.status = "missed"
        return result
    replace_output(result)
    return result


def keep(result, password=""):
    """Move a staged file to a destination that does not overwrite anything."""
    result.destination = unique_path(result.destination)
    replace_output(result, password if result.destination.suffix.lower() == ".pdf" else "")


def replace_output(result, password=""):
    """Move a staged file over its destination, encrypting it when a password is given."""
    save_output(result.staged, result.destination, password)
    result.size = result.destination.stat().st_size
    result.status = "saved"
