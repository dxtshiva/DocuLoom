"""File kinds, shared types, and errors."""
import errno
from dataclasses import dataclass, field
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif"}
WORD_EXT = {".doc", ".docx", ".rtf"}
EXCEL_EXT = {".xls", ".xlsx"}
POWERPOINT_EXT = {".ppt", ".pptx"}
OFFICE_EXT = WORD_EXT | EXCEL_EXT | POWERPOINT_EXT
OOXML_EXT = {".docx", ".xlsx", ".pptx"}
TEXT_EXT = {".txt", ".md", ".html", ".htm", ".csv"}
SUPPORTED_EXT = {".pdf"} | IMAGE_EXT | OFFICE_EXT | TEXT_EXT
MAX_TIFF_PAGES = 500


class ConversionError(Exception):
    """A file could not be converted or read."""


class PasswordError(ConversionError):
    """A PDF is protected by a password."""


class Cancelled(Exception):
    """The merge was cancelled by the caller."""


@dataclass
class Source:
    path: Path
    pages: str = ""
    origin: Path | None = None
    password: str = field(default="", repr=False)
    new_password: str | None = field(default=None, repr=False)
    limits: frozenset = frozenset()
    owner_password: str = field(default="", repr=False)


@dataclass
class Compression:
    dpi: int
    quality: int
    target_bytes: int = 0
    image_output: str = "keep"


@dataclass
class Options:
    image_size: str = "A4"
    margin_mm: int = 10
    text_size: str = "A4"
    text_margin_mm: int = 15
    text_font: str = ""
    text_pt: int = 10
    text_page_numbers: bool = False
    bookmarks: bool = True
    ocr_languages: str = ""
    ocr_force: bool = False
    ocr_pages: str = ""


@dataclass
class PageSettings:
    """What the Pages tool does: the operation and the settings of each operation."""

    operation: str = "extract"
    split_mode: str = "every"
    split_every: int = 2
    split_ranges: str = ""
    angle: int = 90
    sensitivity: str = "Normal"
    blanks: int = 1
    paper: str = "A4"


@dataclass
class CompressResult:
    name: str
    original_size: int
    size: int = 0
    status: str = "unchanged"
    staged: Path | None = None
    destination: Path | None = None
    notes: list = field(default_factory=list)


@dataclass
class MergeResult:
    pages: int
    skipped: list = field(default_factory=list)


def classify(path):
    """Return the file kind: pdf, image, office, text, or None if unsupported."""
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXT:
        return "image"
    if ext in OFFICE_EXT:
        return "office"
    if ext in TEXT_EXT:
        return "text"
    return None


WINDOWS_NAME_ERRORS = {123, 206}
WINDOWS_SHARING_ERRORS = {32, 33}
WORK_FILE_START, WORK_FILE_END = ".doculoom-", ".part"


def describe_error(exc, folder=None, default="Unreadable file"):
    """Return the text shown for an exception raised while reading or saving a file.

    folder is the output folder, used to tell a failure to write there from a failure to read a source.
    """
    if isinstance(exc, UnicodeError):
        return "The text could not be read"
    if isinstance(exc, (ConversionError, ValueError)):
        return str(exc)
    if isinstance(exc, MemoryError):
        return "Not enough memory for this file"
    folder = None if folder is None else Path(folder)
    target = Path(exc.filename).name if isinstance(exc, OSError) and isinstance(exc.filename, str) else ""
    replacing = isinstance(exc, OSError) and isinstance(exc.filename2, str)
    writing = target.startswith(WORK_FILE_START) and target.endswith(WORK_FILE_END) and not replacing
    if isinstance(exc, FileNotFoundError):
        if folder and not folder.exists():
            return f"Output folder not found: {folder}"
        return "Cannot save in the output folder" if writing else "File not found"
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in WINDOWS_SHARING_ERRORS:
        if replacing:
            return f"Cannot replace {Path(exc.filename2).name}: it is read-only, open in another program, or a folder"
        if writing:
            return f"Cannot write to the output folder {folder.name or folder}" if folder else "Cannot write to the output folder"
        return "File is locked or access is denied"
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC:
            return "The disk is full"
        if getattr(exc, "winerror", None) in WINDOWS_NAME_ERRORS or exc.errno == errno.ENAMETOOLONG:
            return "The file name or folder path is too long or not allowed"
    return default
