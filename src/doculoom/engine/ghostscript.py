"""Locate and run Ghostscript."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from doculoom.engine.kinds import Cancelled, ConversionError, PasswordError

TIMEOUT = 600
PREVIEW_TIMEOUT = 30
CHECK_TIMEOUT = 60
MAX_PATH = 260
PAGE_LINE = re.compile(r"^Page (\d+)")
PAGE_RANGE = re.compile(r"^Processing pages \d+ through (\d+)")
TROUBLE = (
    "page not found", "Couldn't get page info", "page will be missing", "Could not draw",
    "error executing PDF token", "error reading", "Page drawing error", "unable to read",
)
HARMLESS_ERRORS = ("circular reference to indirect object",)
LOSSLESS_IMAGES = [
    "-dDownsampleColorImages=false", "-dDownsampleGrayImages=false", "-dDownsampleMonoImages=false",
    "-dAutoFilterColorImages=false", "-dColorImageFilter=/FlateEncode",
    "-dAutoFilterGrayImages=false", "-dGrayImageFilter=/FlateEncode",
]


def _duration(seconds):
    """Return a time limit in minutes when it is a whole number of minutes, else in seconds."""
    if seconds % 60:
        return f"{seconds} seconds"
    minutes = seconds // 60
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def output_arg(path):
    """Return the Ghostscript option that writes to one file, with % in its path made literal."""
    return f"-sOutputFile={str(path).replace('%', '%%')}"


def executable():
    """Return the path of the bundled Ghostscript console program."""
    bundle = getattr(sys, "_MEIPASS", None)
    folder = Path(bundle) / "ghostscript" if bundle else Path(__file__).resolve().parents[3] / "vendor" / "ghostscript"
    exe = folder / "gswin64c.exe"
    if not exe.exists():
        raise ConversionError("Ghostscript is missing")
    return str(exe)


class TimedOut(ConversionError):
    """Ghostscript did not finish within its time limit."""


class Reading:
    """Collects what Ghostscript reports while reading a PDF."""

    def __init__(self):
        self.drawn = self.expected = 0
        self.trouble = self.unreadable = self.faults = False
        self._listing_errors = False

    def damaged(self):
        return self.trouble or self.unreadable or self.faults

    def __call__(self, line):
        if self._listing_errors and line.startswith("\t"):
            self.faults = self.faults or line.strip() not in HARMLESS_ERRORS
            return
        self._listing_errors = "errors were encountered" in line
        match = PAGE_RANGE.match(line)
        if match:
            self.expected = int(match.group(1))
        elif PAGE_LINE.match(line):
            self.drawn += 1
        elif "Couldn't initialise file" in line:
            self.unreadable = True
        elif any(text in line for text in TROUBLE):
            self.trouble = True
        elif "recoverable image error" in line:
            self.faults = True


def run(args, src, password="", on_page=None, cancelled=lambda: False, timeout=TIMEOUT, on_line=None):
    """Run Ghostscript on src, reporting each page or line and stopping on cancel or timeout."""
    with _openable(src) as path:
        secret = _password_bytes(path, password, cancelled) if password else b""
        _execute(args, path, secret, on_page, cancelled, timeout, on_line)


@contextmanager
def _openable(src):
    """Yield src, or a temporary copy under a plain name when Ghostscript cannot open its path.

    Ghostscript fails on non-ASCII and over-long paths, reads ; and , as list separators, and treats % as a device prefix.
    """
    path = Path(src).resolve()
    text = str(path)
    if text.isascii() and len(text) < MAX_PATH and not set(text) & set(";,*?%"):
        yield path
        return
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "input.pdf"
        shutil.copyfile(path, copy)
        yield copy


def _password_bytes(src, password, cancelled):
    """Return the password in the encoding, UTF-8 or Latin-1, that Ghostscript accepts for src."""
    utf8 = password.encode()
    try:
        latin = password.encode("latin-1")
    except UnicodeEncodeError:
        return utf8
    if latin == utf8:
        return utf8
    try:
        _execute(["-sDEVICE=nullpage", "-dLastPage=1"], src, utf8, None, cancelled, CHECK_TIMEOUT, None)
    except PasswordError:
        return latin
    return utf8


def _execute(args, src, secret, on_page, cancelled, timeout, on_line):
    """Run one Ghostscript process in its own scratch folder, which is removed afterwards.

    A password is passed with the job on standard input.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        _launch(args, src, secret, on_page, cancelled, timeout, on_line, scratch)


def _launch(args, src, secret, on_page, cancelled, timeout, on_line, scratch):
    command = [executable(), "-dSAFER", "-dBATCH", "-dNOPAUSE"]
    job = None
    if secret:
        path = Path(src).as_posix()
        command += [f"--permit-file-read={path}", *args, "-"]
        job = f"/PDFPassword <{secret.hex()}> def\n<{path.encode().hex()}> run\nquit\n"
    else:
        command += [*args, str(src)]
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE if job else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW, env={**os.environ, "TEMP": scratch, "TMP": scratch},
    )
    if job:
        process.stdin.write(job)
        process.stdin.close()
    finished = threading.Event()
    stopped = []

    def watch():
        deadline = time.monotonic() + timeout
        while not finished.wait(0.2):
            if cancelled():
                stopped.append("cancelled")
            elif time.monotonic() > deadline:
                stopped.append("timeout")
            else:
                continue
            process.kill()
            return

    threading.Thread(target=watch, daemon=True).start()
    needs_password = False
    wrong_password = False
    try:
        for line in process.stdout:
            if on_line:
                on_line(line)
            match = PAGE_LINE.match(line)
            if match and on_page:
                on_page(int(match.group(1)))
            elif "requires a password" in line:
                needs_password = True
            elif "Password did not work" in line:
                wrong_password = True
        process.wait()
    finally:
        finished.set()
        process.stdout.close()
    if "cancelled" in stopped:
        raise Cancelled()
    if "timeout" in stopped:
        raise TimedOut(f"Timed out after {_duration(timeout)}")
    if wrong_password or (needs_password and secret):
        raise PasswordError("Wrong password")
    if needs_password:
        raise PasswordError("File is password protected")
    if process.returncode != 0:
        raise ConversionError("Ghostscript could not process this file")


def looks_damaged(src, cancelled=lambda: False, password=""):
    """Read every page of a PDF without writing output and return whether problems were reported.

    Return None when the time limit ran out before the whole file was read.
    """
    reading = Reading()
    try:
        run(["-sDEVICE=nullpage"], src, password, cancelled=cancelled, timeout=CHECK_TIMEOUT, on_line=reading)
    except TimedOut:
        return None
    except ConversionError:
        pass
    return reading.damaged()


def has_ink(src, cancelled=lambda: False):
    """Return whether any page of a PDF puts ink on paper."""
    found = []

    def read(line):
        if "CMYK" in line and any(float(value) > 0 for value in line.split()[:4]):
            found.append(True)

    run(["-dQUIET", "-sDEVICE=inkcov", "-o", "-"], src, cancelled=cancelled, on_line=read)
    return bool(found)


def repair_pdf(src, out, cancelled=lambda: False, password=""):
    """Rewrite a damaged or restricted PDF into a clean copy.

    Return "repaired", "partial" when pages or content were lost, or "blank" when
    the copy shows nothing.
    """
    reading = Reading()
    try:
        run(["-sDEVICE=pdfwrite", *LOSSLESS_IMAGES, output_arg(out)], src, password,
            cancelled=cancelled, on_line=reading)
        if reading.unreadable or not reading.drawn or not Path(out).exists() or not Path(out).stat().st_size:
            raise ConversionError("Could not be repaired")
        if not has_ink(out, cancelled):
            return "blank"
    except BaseException:
        Path(out).unlink(missing_ok=True)
        raise
    return "partial" if reading.trouble or reading.drawn < reading.expected else "repaired"


def render_first_page(src, out, width, height, password="", cancelled=lambda: False):
    """Render page one of a PDF to a PNG of the given pixel size."""
    run(
        ["-sDEVICE=png16m", "-dFirstPage=1", "-dLastPage=1", f"-g{width}x{height}", "-dFIXEDMEDIA",
         "-dPDFFitPage", "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4", output_arg(out)],
        src, password, timeout=PREVIEW_TIMEOUT, cancelled=cancelled,
    )
