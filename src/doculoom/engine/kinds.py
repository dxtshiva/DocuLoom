"""File kinds, shared types, and errors."""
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
    bookmarks: bool = True


@dataclass
class CompressResult:
    name: str
    original_size: int
    size: int = 0
    status: str = "unchanged"
    staged: Path | None = None
    destination: Path | None = None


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
