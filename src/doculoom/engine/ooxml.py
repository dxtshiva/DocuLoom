"""Shrink the pictures stored inside .docx, .xlsx, and .pptx files."""
import io
import zipfile

from PIL import Image

from doculoom.engine.kinds import Cancelled, ConversionError


def _shrink(data, limit, quality):
    """Return a picture resized to the limit and recompressed in its own format, when that is smaller."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            kind = image.format
            if kind not in ("JPEG", "PNG", "TIFF", "BMP") or getattr(image, "n_frames", 1) > 1:
                return data
            options = {key: image.info[key] for key in ("icc_profile", "exif") if image.info.get(key)}
            dpi = image.info.get("dpi", (0, 0))[0]
            scale = min(1.0, limit / max(image.size))
            picture = image
            if scale < 1:
                if picture.mode in ("P", "1"):
                    picture = picture.convert("RGBA" if "transparency" in picture.info else "RGB")
                size = (max(round(picture.width * scale), 1), max(round(picture.height * scale), 1))
                picture = picture.resize(size, Image.LANCZOS)
            if dpi > 0:
                options["dpi"] = (dpi * scale, dpi * scale)
            if kind == "JPEG":
                options.update(quality=quality, optimize=True)
            elif kind == "PNG":
                options.update(optimize=True)
            out = io.BytesIO()
            picture.save(out, kind, **options)
    except Exception:
        return data
    return out.getvalue() if out.tell() < len(data) else data


def rewrite(src, out, limit, quality, cancelled=lambda: False):
    """Write a copy of an Office file with its pictures shrunk and everything else unchanged."""
    try:
        with zipfile.ZipFile(src) as source:
            if any(name.startswith("_xmlsignatures/") for name in source.namelist()):
                raise ConversionError("Signed file, left unchanged")
            with zipfile.ZipFile(out, "w") as target:
                for info in source.infolist():
                    if cancelled():
                        raise Cancelled()
                    data = source.read(info)
                    if "/media/" in info.filename:
                        data = _shrink(data, limit, quality)
                    target.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    except zipfile.BadZipFile:
        raise ConversionError("Password protected or damaged file") from None
