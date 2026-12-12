"""Page ranges, PDF opening, and file inspection."""
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

from doculoom.engine.kinds import MAX_TIFF_PAGES, ConversionError, PasswordError, classify


def parse_pages(spec, total):
    """Turn a spec such as '1-3,5,8-' into zero-based page indexes."""
    if not spec.strip():
        return list(range(total))
    pages = []
    for part in spec.split(","):
        part = part.strip()
        lo, sep, hi = part.partition("-")
        try:
            if not part:
                raise ValueError
            first = int(lo) if lo.strip() else 1
            last = (int(hi) if hi.strip() else total) if sep else first
        except ValueError:
            raise ValueError(f"Invalid page range '{part}'") from None
        if first < 1 or last > total or first > last:
            raise ValueError(f"Page range '{part}' is outside 1-{total}")
        pages.extend(range(first - 1, last))
    return pages


def open_pdf(path):
    """Open a PDF, decrypting it when it has no password."""
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(""):
        raise PasswordError("File is password protected")
    return reader


def inspect(path):
    """Validate a file and return its page count, or None when it is only known after conversion."""
    kind = classify(path)
    if kind is None:
        raise ConversionError("Unsupported file type")
    if kind == "pdf":
        return len(open_pdf(path).pages)
    if kind == "image":
        with Image.open(Path(path)) as img:
            frames = getattr(img, "n_frames", 1) if img.format == "TIFF" else 1
        if frames > MAX_TIFF_PAGES:
            raise ConversionError(f"TIFF has more than {MAX_TIFF_PAGES} pages")
        return frames
    return None
