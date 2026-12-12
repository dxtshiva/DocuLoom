"""Convert image files to PDF."""
from PIL import Image, ImageOps

from doculoom.engine.kinds import MAX_TIFF_PAGES, ConversionError

PAGE_MM = {"A4": (210, 297), "Letter": (215.9, 279.4)}
IMAGE_DPI = 300
DEFAULT_DPI = 150


def _flatten(img):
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


def image_to_pdf(src, out, opts):
    with Image.open(src) as im:
        dpi = im.info.get("dpi", (0, 0))[0]
        resolution = dpi if dpi > 0 else DEFAULT_DPI
        frames = [im.copy()]
        if im.format == "TIFF":
            count = getattr(im, "n_frames", 1)
            if count > MAX_TIFF_PAGES:
                raise ConversionError(f"TIFF has more than {MAX_TIFF_PAGES} pages")
            frames = []
            for index in range(count):
                im.seek(index)
                frames.append(im.copy())
    pages = [_flatten(ImageOps.exif_transpose(f)) for f in frames]
    if opts.image_size != "original":
        pages = [_fit(p, opts.image_size, opts.margin_mm) for p in pages]
        resolution = IMAGE_DPI
    pages[0].save(out, "PDF", resolution=resolution, save_all=True, append_images=pages[1:])
