"""Compress PDFs, images, Office files, and documents."""
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

from doculoom.engine import ghostscript, ooxml, pdfimages
from doculoom.engine.images import _flatten
from doculoom.engine.kinds import OOXML_EXT, Cancelled, CompressResult, ConversionError, Options, classify
from doculoom.engine.merge import to_pdf
from doculoom.engine.pages import large_streams, open_pdf
from doculoom.engine.protect import save_new, save_output

# Each level is (image DPI, JPEG quality).
LEVELS = {"Light": (300, 90), "Balanced": (150, 75), "Strong": (120, 65)}
CUSTOM_DEFAULT = (150, 65)
TARGET_STEPS = ((300, 90), (150, 75), (100, 60), (85, 48), (72, 35))
FONT_SHARE = 0.25
A4_LONG_INCHES = 297 / 25.4
A4_SHORT_INCHES = 210 / 25.4
OUTPUT_SUFFIX = "_compressed"
MIN_SAVING = 0.01
LONG_PICTURE = 2
MAX_FRAME_BYTES = 1_500_000_000
KEPT_BY_VIEWERS = ("/StructTreeRoot", "/MarkInfo", "/Lang", "/ViewerPreferences")


def fit_scale(size, dpi):
    """Return the factor, at most 1, that fits a picture to the long side of an A4 page at dpi.

    A picture more than twice as long as it is wide is let through when it still fits an A4 page on its short side.
    """
    long_side, short_side = max(size), min(size)
    by_long = round(A4_LONG_INCHES * dpi) / long_side
    if long_side > LONG_PICTURE * short_side:
        by_long = max(by_long, A4_SHORT_INCHES * dpi / short_side)
    return min(1.0, by_long)


def steps(dpi, quality, has_target):
    """Return the settings to try, starting with the chosen one."""
    chosen = [(dpi, quality)]
    if has_target:
        chosen += [(d, q) for d, q in TARGET_STEPS if d <= dpi and q <= quality and (d, q) != (dpi, quality)]
    return chosen


def _attempts(settings, on_attempt):
    """Yield (index, DPI, quality) for each set of settings to try.

    With a target size, on_attempt(number, most) is called before each attempt, where most is how many there can be.
    """
    chosen = steps(settings.dpi, settings.quality, settings.target_bytes)
    for index, (dpi, quality) in enumerate(chosen):
        if on_attempt and settings.target_bytes:
            on_attempt(index + 1, len(chosen))
        yield index, dpi, quality


def _smallest(candidates, target):
    """Build candidates in turn and return the smallest, stopping once the target is met.

    Every other candidate file is deleted.
    """
    best = None
    for candidate in candidates:
        if best is None or candidate.stat().st_size < best.stat().st_size:
            if best is not None:
                best.unlink(missing_ok=True)
            best = candidate
        else:
            candidate.unlink(missing_ok=True)
        if not target or best.stat().st_size <= target:
            break
    return best


def _subset_fonts(path, work, cancelled):
    """Rewrite a PDF with Ghostscript when large fonts make up much of it, keeping the result if smaller.

    Ghostscript flattens forms and drops the tags and viewer settings of a file, so such a PDF is left as it is.
    """
    reader = PdfReader(path)
    root = reader.trailer["/Root"]
    if "/AcroForm" in root or any(key in root for key in KEPT_BY_VIEWERS):
        return
    if pdfimages.font_bytes(path) < FONT_SHARE * Path(path).stat().st_size:
        return
    out = Path(work) / "subset.pdf"
    try:
        ghostscript.run(["-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.6", "-dAutoRotatePages=/None",
                         *ghostscript.LOSSLESS_IMAGES, ghostscript.output_arg(out)], path, cancelled=cancelled)
        if out.stat().st_size < Path(path).stat().st_size:
            shutil.move(out, path)
    finally:
        out.unlink(missing_ok=True)


def compress_pdf(src, work, settings, on_page=None, cancelled=lambda: False, password="", notes=None,
                 on_attempt=None):
    """Write compressed versions of a PDF into work and return the best one."""
    def candidates():
        for index, dpi, quality in _attempts(settings, on_attempt):
            out = Path(work) / f"pass{index}.pdf"
            try:
                pdfimages.shrink_pictures(src, out, dpi, quality, password, on_page, cancelled,
                                          notes if index == 0 else None)
                try:
                    _subset_fonts(out, work, cancelled)
                except ConversionError:
                    pass
            except BaseException:
                out.unlink(missing_ok=True)
                raise
            yield out

    return _smallest(candidates(), settings.target_bytes)


def _shrunk(frame, scale):
    """Return the frame made smaller by the factor. A black and white frame is averaged as grey and set back to black and white."""
    if scale >= 1:
        return frame
    size = (max(round(frame.width * scale), 1), max(round(frame.height * scale), 1))
    if frame.mode == "1":
        return frame.convert("L").resize(size, Image.LANCZOS).point(lambda value: 255 if value >= 192 else 0, "1")
    if frame.mode == "P":
        frame = frame.convert("RGBA" if "transparency" in frame.info else "RGB")
    return frame.resize(size, Image.LANCZOS)


def _load_frames(src, dpi):
    """Return (format, frames, save options) with every frame fitted to an A4 page at the given DPI."""
    with Image.open(src) as img:
        kind = img.format
        source_dpi = img.info.get("dpi", (0, 0))[0]
        profile = img.info.get("icc_profile")
        frames, total, first_scale = [], 0, 1.0
        for index in range(getattr(img, "n_frames", 1)):
            img.seek(index)
            frame = ImageOps.exif_transpose(img.copy())
            scale = fit_scale(frame.size, dpi)
            first_scale = scale if index == 0 else first_scale
            frame = _shrunk(frame, scale)
            total += frame.width * frame.height * len(frame.getbands())
            if total > MAX_FRAME_BYTES:
                raise ConversionError("Too many pages to compress at once")
            frames.append(frame)
    extra = {}
    if source_dpi > 0:
        extra["dpi"] = (source_dpi * first_scale, source_dpi * first_scale)
    if profile:
        extra["icc_profile"] = profile
    if kind == "JPEG" and frames[0].info.get("exif"):
        extra["exif"] = frames[0].info["exif"]
    return kind, frames, extra


def _save_image(kind, frames, extra, out, quality):
    first = frames[0]
    options = dict(extra)
    if kind == "JPEG":
        first = first if first.mode in ("RGB", "L", "CMYK") else _flatten(first)
        options.update(quality=quality, optimize=True)
    elif kind == "TIFF":
        options.update(compression="jpeg", quality=quality) if all(f.mode in ("RGB", "L") for f in frames) \
            else options.update(compression="tiff_deflate")
        if len(frames) > 1:
            options.update(save_all=True, append_images=frames[1:])
    else:
        options.update(optimize=True)
    first.save(out, kind, **options)


def _pdf_pages(frames):
    """Return the frames in modes a PDF page keeps small: black and white pages stay as they are only when all are."""
    keep_bits = all(frame.mode == "1" for frame in frames)
    pages = []
    for frame in frames:
        if frame.mode == "L" or (frame.mode == "1" and keep_bits):
            pages.append(frame)
        elif frame.mode == "1":
            pages.append(frame.convert("L"))
        elif frame.mode.startswith("I") or frame.mode == "F":
            pages.append(frame.convert("I").point(lambda value: value * (1 / 256)).convert("L"))
        else:
            pages.append(_flatten(frame))
    return pages, keep_bits


def compress_image(src, work, settings, to_pdf_output=False, cancelled=lambda: False, on_attempt=None):
    """Write compressed versions of an image into work and return the best one, or None."""
    with Image.open(src) as img:
        if getattr(img, "is_animated", False) and img.format in ("GIF", "PNG") and not to_pdf_output:
            return None

    def candidates():
        for index, dpi, quality in _attempts(settings, on_attempt):
            if cancelled():
                raise Cancelled()
            kind, frames, extra = _load_frames(src, dpi)
            if to_pdf_output:
                out = Path(work) / f"pass{index}.pdf"
                pages, bits = _pdf_pages(frames if kind == "TIFF" else frames[:1])
                options = {} if bits else {"quality": quality}
                pages[0].save(out, "PDF", resolution=max(pages[0].size) / A4_LONG_INCHES, save_all=True,
                              append_images=pages[1:], **options)
            else:
                out = Path(work) / f"pass{index}{Path(src).suffix.lower()}"
                _save_image(kind, frames, extra, out, quality)
            yield out

    return _smallest(candidates(), settings.target_bytes)


def compress_office(src, work, settings, cancelled=lambda: False, on_attempt=None):
    """Write compressed versions of an Office file into work and return the best one."""
    def candidates():
        for index, dpi, quality in _attempts(settings, on_attempt):
            out = Path(work) / f"pass{index}{Path(src).suffix.lower()}"
            try:
                ooxml.rewrite(src, out, dpi, quality, cancelled)
            except BaseException:
                out.unlink(missing_ok=True)
                raise
            yield out

    return _smallest(candidates(), settings.target_bytes)


@large_streams
def compress_file(source, out_dir, settings, work, on_page=None, cancelled=lambda: False, output_password="",
                  on_attempt=None):
    """Compress one source into out_dir and describe the outcome.

    output_password protects a PDF result, which is then saved even when it is not smaller.
    """
    original = source.origin or source.path
    kind = classify(source.path)
    folder = Path(tempfile.mkdtemp(dir=work))
    pdf, notes = None, []
    if kind == "image":
        best = compress_image(source.path, folder, settings, settings.image_output == "pdf", cancelled, on_attempt)
    elif Path(source.path).suffix.lower() in OOXML_EXT and settings.image_output == "keep":
        best = compress_office(source.path, folder, settings, cancelled, on_attempt)
    else:
        pdf = source.path if kind == "pdf" else to_pdf(source.path, folder, Options(), cancelled)
        best = compress_pdf(Path(pdf).resolve(), folder, settings, on_page, cancelled, source.password, notes,
                            on_attempt)

    result = CompressResult(name=original.name, original_size=original.stat().st_size, notes=notes)
    if best is not None:
        _finish(result, best, original, out_dir, settings, folder, pdf, source.password, output_password)
    if result.status != "missed":
        shutil.rmtree(folder, ignore_errors=True)
    return result


def _finish(result, best, original, out_dir, settings, folder, pdf, password, output_password):
    """Save the best candidate, or hold it back when it misses the target."""
    protect = output_password if best.suffix.lower() == ".pdf" else ""
    result.size = best.stat().st_size
    keeps_kind = best.suffix.lower() == original.suffix.lower() or classify(original) == "image"
    if keeps_kind and result.size > (1 - MIN_SAVING) * result.original_size:
        if not protect:
            return
        if pdf is not None:
            best = folder / "original.pdf"
            PdfWriter(clone_from=open_pdf(pdf, password)).write(best)
            result.size = best.stat().st_size
    result.staged = best
    result.destination = Path(out_dir) / f"{original.stem}{OUTPUT_SUFFIX}{best.suffix.lower()}"
    if settings.target_bytes and result.size > settings.target_bytes:
        result.status = "missed"
        return
    keep(result, protect)


@large_streams
def compress_output(path, settings, work, on_page=None, cancelled=lambda: False, on_attempt=None):
    """Compress a merged PDF in place and describe the outcome."""
    path = Path(path)
    best = compress_pdf(path, work, settings, on_page, cancelled, on_attempt=on_attempt)
    result = CompressResult(name=path.name, original_size=path.stat().st_size, size=best.stat().st_size)
    if result.size > (1 - MIN_SAVING) * result.original_size:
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
    protect = password if result.destination.suffix.lower() == ".pdf" else ""
    result.destination = save_new(result.staged, result.destination, protect)
    result.size = result.destination.stat().st_size
    result.status = "saved"


def replace_output(result, password=""):
    """Move a staged file over its destination, encrypting it when a password is given."""
    save_output(result.staged, result.destination, password)
    result.size = result.destination.stat().st_size
    result.status = "saved"
