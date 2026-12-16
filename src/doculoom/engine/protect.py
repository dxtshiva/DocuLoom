"""Write finished files to their destination, encrypting PDFs when a password is given."""
import os
import shutil
from pathlib import Path

from pypdf import PdfWriter


def encrypt(writer, password):
    """Set AES-256 password protection on a PdfWriter."""
    writer.encrypt(password, algorithm="AES-256")


def unique_path(path):
    """Return the path, adding (2), (3) and so on while it already exists."""
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    return candidate


def save_output(staged, destination, password=""):
    """Move a staged file over destination. With a password, the PDF is encrypted on the way."""
    staged, destination = Path(staged), Path(destination)
    part = destination.with_name(destination.name + ".part")
    try:
        if password:
            writer = PdfWriter(clone_from=staged)
            encrypt(writer, password)
            with open(part, "wb") as handle:
                writer.write(handle)
        else:
            shutil.move(staged, part)
        os.replace(part, destination)
        staged.unlink(missing_ok=True)
    finally:
        part.unlink(missing_ok=True)
