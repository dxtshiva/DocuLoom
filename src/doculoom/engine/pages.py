"""Page ranges, PDF opening, and file inspection."""
import functools
from pathlib import Path

from PIL import Image
from pypdf import PdfReader, apply_configuration
from pypdf.constants import UserAccessPermissions as Rights

from doculoom.engine import office, text
from doculoom.engine.kinds import MAX_TIFF_PAGES, ConversionError, PasswordError, classify


MAX_STREAM_BYTES = 2_000_000_000
LIMITS = {
    "print": Rights.PRINT | Rights.PRINT_TO_REPRESENTATION,
    "copy": Rights.EXTRACT,
    "edit": Rights.MODIFY | Rights.ADD_OR_MODIFY | Rights.ASSEMBLE_DOC,
    "forms": Rights.FILL_FORM_FIELDS,
}


def large_streams(function):
    """Let the function copy PDFs that hold a stream over 75 MB, which pypdf refuses to read by default."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        with apply_configuration(maximum_declared_stream_length=MAX_STREAM_BYTES):
            return function(*args, **kwargs)
    return wrapper


def _number(text, total):
    """Return a page number written with the digits 0 to 9 only, or the last page for "last"."""
    text = text.strip()
    if text.lower() == "last":
        return total
    if not (text.isascii() and text.isdigit()):
        raise ValueError
    return int(text)


def parse_pages(spec, total, clip=False):
    """Turn a spec such as '1-3,5,8-' into zero-based page indexes.

    A missing first page means page 1 and a missing last page means the last page, so '-' is every page and '-3' is 1-3.
    "last" is the last page, and "odd" and "even" are every odd or even page. With clip, pages that the file does not
    have are passed over instead of being an error.
    """
    if not spec.strip():
        return list(range(total))
    pages = []
    if not all(map(str.strip, spec.split(","))):
        raise ValueError(f"Page range '{spec.strip()}' is incomplete")
    for part in spec.split(","):
        part = part.strip()
        if part.lower() in ("odd", "even"):
            chosen = range(0 if part.lower() == "odd" else 1, total, 2)
            if not chosen and not clip:
                raise ValueError(f"Page range '{part}' is outside 1-{total}")
            pages.extend(chosen)
            continue
        lo, sep, hi = part.partition("-")
        try:
            first = _number(lo, total) if lo.strip() else 1
            last = (_number(hi, total) if hi.strip() else total) if sep else first
        except ValueError:
            raise ValueError(f"Invalid page range '{part}'") from None
        if clip and first > total and (last >= first or not hi.strip()):
            continue
        if clip and last >= first:
            last = min(last, total)
        if first < 1 or last > total or first > last:
            raise ValueError(f"Page range '{part}' is outside 1-{total}")
        pages.extend(range(first - 1, last))
    return pages


def listed_pages(spec, total):
    """Return the set of zero-based pages of a spec that a file has. An empty spec lists none."""
    return set(parse_pages(spec, total, clip=True)) if spec.strip() else set()


def open_pdf(path, password=""):
    """Open a PDF, decrypting it with the password when it is encrypted."""
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(password):
        raise PasswordError("Wrong password" if password else "File is password protected")
    return reader


def accepts_password(path, password):
    """Return False only when the PDF can be read and the password is wrong for it."""
    try:
        open_pdf(path, password)
    except PasswordError:
        return False
    except Exception:
        return True
    return True


def pdf_features(path, password=""):
    """Return which of "signed", "form", and "restricted" apply to a PDF."""
    reader = open_pdf(path, password)
    features = set()
    if reader.is_encrypted:
        allowed = reader.user_access_permissions
        if not password or any(allowed & rights != rights for rights in LIMITS.values()):
            features.add("restricted")
    acro = reader.trailer["/Root"].get("/AcroForm")
    if acro is None:
        return features
    if int(acro.get_object().get("/SigFlags", 0)) & 1:
        features.add("signed")
    for item in (reader.get_fields() or {}).values():
        if item.get("/FT") != "/Sig":
            features.add("form")
        elif item.get("/V"):
            features.add("signed")
    return features


def inspect(path, password=""):
    """Validate a file and return its page count, or None when it is only known after conversion."""
    kind = classify(path)
    if kind is None:
        raise ConversionError("Unsupported file type")
    if kind == "pdf":
        return len(open_pdf(path, password).pages)
    if kind == "image":
        with Image.open(Path(path)) as img:
            frames = getattr(img, "n_frames", 1) if img.format == "TIFF" else 1
        if frames > MAX_TIFF_PAGES:
            raise ConversionError(f"TIFF has more than {MAX_TIFF_PAGES} pages")
        return frames
    if kind == "office":
        office.check(path)
    elif kind == "text":
        text.check(path)
    return None
