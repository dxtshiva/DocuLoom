"""Write finished files to their destination, encrypting PDFs when a password is given."""
import os
import secrets
import shutil
import string
import tempfile
from pathlib import Path

from pypdf import PasswordType, PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions as Rights

from doculoom.engine.kinds import WORK_FILE_END, WORK_FILE_START, Cancelled, ConversionError
from doculoom.engine.pages import LIMITS, large_streams, open_pdf

STRONG_LENGTH = 16
STRONG_LETTERS = "".join(sorted(set(string.ascii_letters + string.digits) - set("0Oo1lI")))


def _rights(limits):
    """Return what readers may do with a PDF that has these limits."""
    rights = Rights.all()
    for limit in limits:
        rights &= ~LIMITS[limit]
    return rights


def encrypt(writer, password, owner=None, limits=()):
    """Set AES-256 protection on a PdfWriter. The limits hold for everyone who does not open it with the owner password."""
    writer.encrypt(password, owner, permissions_flag=_rights(limits), algorithm="AES-256")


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


def strong_password():
    """Return a random password without letters and digits that look alike."""
    return "".join(secrets.choice(STRONG_LETTERS) for _ in range(STRONG_LENGTH))


def _check_lock(path, source, pages):
    """Raise ConversionError unless the PDF has the new password and limits of the source, and this many pages."""
    password, limits = source.new_password, source.limits
    reader = PdfReader(path)
    sound = reader.is_encrypted == bool(password or limits)
    if sound and password:
        sound = not reader.decrypt("") and bool(reader.decrypt(password))
    if sound and limits:
        sound = (reader.decrypt(source.owner_password) == PasswordType.OWNER_PASSWORD
                 and reader.decrypt(password) == PasswordType.USER_PASSWORD
                 and reader.user_access_permissions == _rights(limits))
    if not sound or len(reader.pages) != pages:
        raise ConversionError("The result did not pass its check, so nothing was saved")


@large_streams
def protect_file(source, out_dir, cancelled=lambda: False):
    """Write a PDF with its new password and limits, or unlocked when it has neither, and return the file written.

    The result gets a new name in out_dir, or replaces the original when out_dir is None. It is opened again before
    it takes its place.
    """
    original, password = Path(source.origin or source.path), source.new_password
    if out_dir is None and source.origin:
        raise ConversionError("This file was repaired, so it can only be saved as a copy")
    if source.limits and source.owner_password in ("", password):
        raise ConversionError("Limits need an owner password that differs from the opening password")
    reader = open_pdf(source.path, source.password)
    pages = len(reader.pages)
    writer = PdfWriter(clone_from=reader)
    if password or source.limits:
        encrypt(writer, password, source.owner_password or None, source.limits)
    if cancelled():
        raise Cancelled()
    if out_dir is None:
        destination = original
    else:
        ending = "protected" if password or source.limits else "unlocked"
        destination = reserve_path(Path(out_dir) / f"{original.stem}_{ending}.pdf")
    part = None
    try:
        part = part_file(destination)
        with open(part, "wb") as handle:
            writer.write(handle)
        _check_lock(part, source, pages)
        if cancelled():
            raise Cancelled()
        os.replace(part, destination)
    except BaseException:
        if out_dir is not None:
            destination.unlink(missing_ok=True)
        raise
    finally:
        if part is not None:
            part.unlink(missing_ok=True)
    return destination
