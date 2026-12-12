"""Convert Word, Excel, and PowerPoint files to PDF."""
import csv
import os
import shutil
import signal
import subprocess
import threading
from contextlib import suppress
from pathlib import Path

from doculoom.engine.kinds import EXCEL_EXT, WORD_EXT, ConversionError

OFFICE_TIMEOUT = 300
PROCESS_IMAGES = {"word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE"}


def _pids(image):
    """Return the process ids currently running the given executable."""
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    return {int(row[1]) for row in csv.reader(out.splitlines()) if len(row) > 1 and row[0].upper() == image}


def _office_com(src, out):
    import pythoncom
    import win32com.client

    ext = src.suffix.lower()
    app_name, kind = (
        ("Word.Application", "word") if ext in WORD_EXT
        else ("Excel.Application", "excel") if ext in EXCEL_EXT
        else ("PowerPoint.Application", "powerpoint")
    )
    pythoncom.CoInitialize()
    app = None
    timed_out = threading.Event()
    timer = None
    try:
        before = _pids(PROCESS_IMAGES[kind])
        app = win32com.client.DispatchEx(app_name)
        spawned = _pids(PROCESS_IMAGES[kind]) - before

        def expire():
            timed_out.set()
            for pid in spawned:
                with suppress(OSError):
                    os.kill(pid, signal.SIGTERM)

        timer = threading.Timer(OFFICE_TIMEOUT, expire)
        timer.start()
        app.AutomationSecurity = 3
        if kind == "word":
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(str(src), ReadOnly=True, AddToRecentFiles=False)
            try:
                doc.ExportAsFixedFormat(str(out), 17)
            finally:
                doc.Close(False)
        elif kind == "excel":
            app.Visible = False
            app.DisplayAlerts = False
            book = app.Workbooks.Open(str(src), 0, True)
            try:
                book.ExportAsFixedFormat(0, str(out))
            finally:
                book.Close(False)
        else:
            deck = app.Presentations.Open(str(src), True, False, False)
            try:
                deck.SaveAs(str(out), 32)
            finally:
                deck.Close()
    except Exception:
        if timed_out.is_set():
            raise ConversionError(f"Timed out after {OFFICE_TIMEOUT} seconds") from None
        raise
    finally:
        if timer is not None:
            timer.cancel()
        if app is not None:
            with suppress(Exception):
                app.Quit()
        pythoncom.CoUninitialize()


def _find_soffice():
    found = shutil.which("soffice")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            exe = Path(base) / "LibreOffice" / "program" / "soffice.exe"
            if exe.exists():
                return str(exe)
    return None


def _office_libreoffice(src, workdir):
    exe = _find_soffice()
    if exe is None:
        raise ConversionError("LibreOffice is not installed")
    profile = (workdir / "lo-profile").as_uri()
    subprocess.run(
        [exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
         "--outdir", str(workdir), str(src)],
        check=True, capture_output=True, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    out = workdir / (src.stem + ".pdf")
    if not out.exists():
        raise ConversionError("LibreOffice produced no output")
    return out


def office_to_pdf(src, workdir):
    """Convert with Microsoft Office when available, otherwise LibreOffice."""
    out = workdir / (src.stem + ".pdf")
    errors = []
    try:
        _office_com(src, out)
        if out.exists():
            return out
        errors.append("Office produced no output")
    except ConversionError:
        raise
    except Exception as exc:
        errors.append(f"Office: {exc}")
    out.unlink(missing_ok=True)
    try:
        return _office_libreoffice(src, workdir)
    except Exception as exc:
        errors.append(f"LibreOffice: {exc}")
    raise ConversionError("Needs Microsoft Office or LibreOffice. " + "; ".join(errors))
