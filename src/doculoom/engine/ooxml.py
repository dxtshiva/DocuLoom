"""Shrink the pictures stored inside .docx, .xlsx, and .pptx files."""
import copy
import io
import zipfile

from PIL import Image

from doculoom.engine.kinds import Cancelled, ConversionError

A4_LONG_INCHES = 297 / 25.4
A4_SHORT_INCHES = 210 / 25.4
MAX_PICTURE_BYTES = 150_000_000
MAX_ENTRY_BYTES = 2_000_000_000
MAX_TOTAL_BYTES = 8_000_000_000
PICTURE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")
CHUNK = 1 << 20
ENCRYPTED_FLAG = 0x1
LONG_PICTURE = 2


def _fit_scale(size, dpi):
    """Return the factor, at most 1, that fits a picture to an A4 page at dpi; a very long picture keeps its short side."""
    by_long = round(A4_LONG_INCHES * dpi) / max(size)
    if max(size) > LONG_PICTURE * min(size):
        by_long = max(by_long, A4_SHORT_INCHES * dpi / min(size))
    return min(1.0, by_long)


def _shrink(data, dpi, quality):
    """Return a picture resized to fit an A4 page at dpi and recompressed in its own format, when that is smaller."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            kind = image.format
            if kind not in ("JPEG", "PNG", "TIFF", "BMP") or getattr(image, "n_frames", 1) > 1:
                return data
            options = {key: image.info[key] for key in ("icc_profile", "exif") if image.info.get(key)}
            source_dpi = image.info.get("dpi", (0, 0))[0]
            scale = _fit_scale(image.size, dpi)
            picture = image
            if scale < 1:
                if picture.mode in ("P", "1"):
                    picture = picture.convert("RGBA" if "transparency" in picture.info else "RGB")
                size = (max(round(picture.width * scale), 1), max(round(picture.height * scale), 1))
                picture = picture.resize(size, Image.LANCZOS)
            if source_dpi > 0:
                options["dpi"] = (source_dpi * scale, source_dpi * scale)
            if kind == "JPEG":
                options.update(quality=quality, optimize=True)
            elif kind == "PNG":
                options.update(optimize=True)
            out = io.BytesIO()
            picture.save(out, kind, **options)
    except Exception:
        return data
    return out.getvalue() if out.tell() < len(data) else data


def _is_picture(name):
    lower = name.lower()
    return "/media/" in lower and lower.endswith(PICTURE_EXTENSIONS)


def rewrite(src, out, dpi, quality, cancelled=lambda: False):
    """Write a copy of an Office file with its pictures shrunk and everything else unchanged.

    Entries are copied in pieces, and a picture over 150 MB is copied as it is.
    """
    try:
        with zipfile.ZipFile(src) as source:
            if any(name.lower().startswith("_xmlsignatures/") for name in source.namelist()):
                raise ConversionError("Signed file, left unchanged")
            if sum(info.file_size for info in source.infolist()) > MAX_TOTAL_BYTES:
                raise ConversionError(f"File is too large to compress (over {MAX_TOTAL_BYTES // 10**9} GB inside)")
            for info in source.infolist():
                if info.flag_bits & ENCRYPTED_FLAG:
                    raise ConversionError("Password protected file")
                if info.file_size > MAX_ENTRY_BYTES:
                    raise ConversionError(f"{info.filename} is too large to compress (over {MAX_ENTRY_BYTES // 10**9} GB)")
            with zipfile.ZipFile(out, "w") as target:
                target.comment = source.comment
                for info in source.infolist():
                    if cancelled():
                        raise Cancelled()
                    entry = copy.copy(info)
                    entry.compress_type = info.compress_type if info.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED
                    entry._compresslevel = 9 if info.file_size < 20_000_000 else 6
                    if _is_picture(info.filename) and info.file_size <= MAX_PICTURE_BYTES:
                        target.writestr(entry, _shrink(source.read(info), dpi, quality))
                    else:
                        with source.open(info) as reader, target.open(
                                entry, "w", force_zip64=info.file_size >= 2**31) as writer:
                            while chunk := reader.read(CHUNK):
                                if cancelled():
                                    raise Cancelled()
                                writer.write(chunk)
    except zipfile.BadZipFile:
        raise ConversionError("Password protected or damaged file") from None
