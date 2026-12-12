"""Display names and icon keys for file extensions."""
from pathlib import Path

from doculoom import engine

_NAMES = {
    ".pdf": ("PDF", "pdf"),
    ".doc": ("Word", "word"), ".docx": ("Word", "word"), ".rtf": ("Word", "word"),
    ".xls": ("Excel", "excel"), ".xlsx": ("Excel", "excel"),
    ".ppt": ("PowerPoint", "powerpoint"), ".pptx": ("PowerPoint", "powerpoint"),
    ".txt": ("Text", "text"), ".md": ("Markdown", "text"), ".html": ("HTML", "text"),
    ".htm": ("HTML", "text"), ".csv": ("CSV", "text"),
}


def describe(path):
    """Return (display name, icon key) for a file."""
    ext = Path(path).suffix.lower()
    if ext in engine.IMAGE_EXT:
        return "Image", "image"
    return _NAMES.get(ext, ("File", "text"))
