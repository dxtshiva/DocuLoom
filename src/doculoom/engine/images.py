"""Convert image files to PDF."""
import io

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

from doculoom.engine.kinds import MAX_TIFF_PAGES, Cancelled, ConversionError

PAGE_MM = {"A4": (210, 297), "Letter": (215.9, 279.4)}
IMAGE_DPI = 300
DEFAULT_DPI = 150


def wide_grey(frame, depth):
    """Return a 16 or 32 bit or floating point grey frame as 8 bit ("L") or 16 bit ("I;16") grey, in proportion."""
    top = 255 if depth == 8 else 65535
    frame = frame.convert("F") if frame.mode != "F" else frame
    low, high = frame.getextrema()
    ceiling = next((limit for limit in (1, 255, 1023, 4095, 16383, 65535) if high <= limit), None)
    if low >= 0 and ceiling:
        scale, offset = top / ceiling, 0.0
    else:
        scale, offset = top / max(high - low, 1), float(low)
    scaled = frame.point(lambda value: (value - offset) * scale)
    return scaled.convert("L") if depth == 8 else scaled.convert("I").convert("I;16")


def _flatten(img):
    if img.mode == "F" or img.mode.startswith("I"):
        return wide_grey(img, 8).convert("RGB")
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


def _page_of(frame, opts):
    """Return one image frame as a page-ready picture."""
    page = _flatten(ImageOps.exif_transpose(frame))
    return page if opts.image_size == "original" else _fit(page, opts.image_size, opts.margin_mm)


def image_to_pdf(src, out, opts, cancelled=lambda: False):
    """Write an image as a PDF. A multi-page TIFF is added one page at a time to keep memory low."""
    with Image.open(src) as im:
        dpi = im.info.get("dpi", (0, 0))[0]
        resolution = IMAGE_DPI if opts.image_size != "original" else (dpi if dpi > 0 else DEFAULT_DPI)
        count = getattr(im, "n_frames", 1) if im.format == "TIFF" else 1
        if count > MAX_TIFF_PAGES:
            raise ConversionError(f"TIFF has more than {MAX_TIFF_PAGES} pages")
        if count == 1:
            _page_of(im.copy(), opts).save(out, "PDF", resolution=resolution)
            return
        writer = PdfWriter()
        for index in range(count):
            if cancelled():
                raise Cancelled()
            im.seek(index)
            page = io.BytesIO()
            _page_of(im.copy(), opts).save(page, "PDF", resolution=resolution)
            writer.append(PdfReader(page))
    with open(out, "wb") as handle:
        writer.write(handle)
