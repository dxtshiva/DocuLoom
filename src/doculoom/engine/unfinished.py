"""Keep the pages read by an unfinished PDF to Word conversion, so that it can go on later."""
import base64
import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from doculoom import __version__
from doculoom.engine.report import PageReading

KEEP_DAYS = 7
MISSING = object()


def root():
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "DocuLoom" / "unfinished"


def _pack(value):
    """Return a value of the page parts as something JSON can hold."""
    if isinstance(value, bytes):
        return {"bytes": base64.b64encode(value).decode()}
    if isinstance(value, (tuple, frozenset)):
        return {type(value).__name__: [_pack(item) for item in value]}
    if isinstance(value, list):
        return [_pack(item) for item in value]
    if isinstance(value, dict):
        return {"dict": [[_pack(key), _pack(item)] for key, item in value.items()]}
    return value.item() if hasattr(value, "item") else value


def _unpack(value):
    if isinstance(value, list):
        return [_unpack(item) for item in value]
    if not isinstance(value, dict):
        return value
    (kind, content), = value.items()
    if kind == "bytes":
        return base64.b64decode(content)
    if kind == "dict":
        return {_unpack(key): _unpack(item) for key, item in content}
    return {"tuple": tuple, "frozenset": frozenset}[kind](_unpack(content))


class KeptPages:
    """The pages of one conversion that are read already, each in a file of its folder."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def _path(self, number):
        return self.folder / f"page_{number:05}.json"

    def numbers(self):
        return sorted(int(path.stem[5:]) for path in self.folder.glob("page_*.json"))

    def load(self, number, block):
        """Return (width, height, blocks, reading) of a page, None for a page without text, or MISSING."""
        try:
            page = _unpack(json.loads(self._path(number).read_text(encoding="utf-8")))
            if page is None:
                return None
            width, height, blocks, reading = page
            return width, height, [block(**part) for part in blocks], PageReading(**reading)
        except (OSError, ValueError, TypeError, KeyError):
            return MISSING

    def save(self, number, page):
        """Keep a page. A page that cannot be written is read again next time."""
        if page is not None:
            width, height, blocks, reading = page
            page = width, height, [dict(vars(part)) for part in blocks], dict(vars(reading))
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = self._path(number).with_suffix(".part")
            part.write_text(json.dumps(_pack(page)), encoding="utf-8")
            os.replace(part, self._path(number))
        except OSError:
            pass

    def clear(self):
        shutil.rmtree(self.folder, ignore_errors=True)


def kept_pages(source, opts):
    """Return the KeptPages of a file with these settings, or None for a file with a password."""
    if source.password:
        return None
    digest = hashlib.sha256()
    with open(source.path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    settings = [source.pages.replace(" ", ""), opts.ocr_languages, opts.ocr_force, opts.ocr_pages, __version__]
    digest.update(json.dumps(settings).encode())
    return KeptPages(root() / digest.hexdigest()[:32])


def sweep():
    """Delete the pages of conversions that nobody went on with for KEEP_DAYS days."""
    oldest = time.time() - KEEP_DAYS * 86400
    for folder in root().glob("*"):
        try:
            if folder.stat().st_mtime < oldest:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            continue
