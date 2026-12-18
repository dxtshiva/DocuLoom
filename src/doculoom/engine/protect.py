"""Write finished files to their destination, encrypting PDFs when a password is given."""
import os
import shutil
import tempfile
from pathlib import Path

from pypdf import PdfWriter

from doculoom.engine.kinds import WORK_FILE_END, WORK_FILE_START
from doculoom.engine.pages import large_streams


def encrypt(writer, password):
    """Set AES-256 password protection on a PdfWriter."""
    writer.encrypt(password, algorithm="AES-256")


def reserve_path(path):
    """Create an empty file at the path, or at the first free name with (2), (3) and so on, and return that name."""
    candidate, number = Path(path), 2
    while True:
        try:
            with open(candidate, "xb"):
                return candidate
        except FileExistsError:
            candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
            number += 1


def part_file(destination):
    """Create an empty working file in the destination's folder and return its path."""
    handle, name = tempfile.mkstemp(dir=Path(destination).parent, prefix=WORK_FILE_START, suffix=WORK_FILE_END)
    os.close(handle)
    return Path(name)


@large_streams
def save_output(staged, destination, password=""):
    """Move a staged file over destination. With a password, the PDF is encrypted on the way."""
    staged, destination = Path(staged), Path(destination)
    part = part_file(destination)
    try:
        if password:
            writer = PdfWriter(clone_from=staged)
            encrypt(writer, password)
            with open(part, "wb") as handle:
                writer.write(handle)
        else:
            try:
                os.replace(staged, part)
            except OSError:
                shutil.copyfile(staged, part)
        os.replace(part, destination)
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            pass
    except BaseException:
        if not password and not staged.exists() and part.exists():
            os.replace(part, staged)
        raise
    finally:
        part.unlink(missing_ok=True)


def save_new(staged, path, password=""):
    """Save a staged file under a name that no other file has and return that name."""
    destination = reserve_path(path)
    try:
        save_output(staged, destination, password)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return destination
