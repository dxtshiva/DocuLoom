"""Convert Word, Excel, and PowerPoint files to PDF, other Office formats, and CSV."""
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
# Save format numbers used by Office. CSV is the UTF-8 form.
SAVE_FORMATS = {"docx": 16, "doc": 0, "rtf": 6, "xlsx": 51, "xls": 56, "csv": 62, "pptx": 24, "ppt": 1}
LIBREOFFICE_FILTERS = {
    "docx": "docx:MS Word 2007 XML", "doc": "doc:MS Word 97", "xlsx": "xlsx:Calc MS Excel 2007 XML",
    "xls": "xls:MS Excel 97", "pptx": "pptx:Impress MS PowerPoint 2007 XML", "ppt": "ppt:MS PowerPoint 97",
    "csv": "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1",
}
UTF8_MARK = b"\xef\xbb\xbf"


def _pids(image):
    """Return the process ids currently running the given executable."""
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    return {int(row[1]) for row in csv.reader(out.splitlines()) if len(row) > 1 and row[0].upper() == image}


def _save_sheets(book, workdir):
    """Save every worksheet as a CSV file and return (file, sheet name) pairs."""
    saved = []
    for number in range(1, book.Worksheets.Count + 1):
        sheet = book.Worksheets(number)
        name = sheet.Name
        sheet.Visible = -1
        path = workdir / f"export-{number}.csv"
        sheet.SaveAs(str(path), SAVE_FORMATS["csv"])
        saved.append((path, name))
    return saved


def _office_com(src, workdir, target):
    """Convert with Microsoft Office and return (file, sheet name or None) pairs."""
    import pythoncom
    import win32com.client

    ext = src.suffix.lower()
    app_name, kind = (
        ("Word.Application", "word") if ext in WORD_EXT
        else ("Excel.Application", "excel") if ext in EXCEL_EXT
        else ("PowerPoint.Application", "powerpoint")
    )
    out = workdir / f"{src.stem}.{target}"
    saved = [(out, None)]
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
            doc = app.Documents.Open(str(src), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False)
            try:
                if target == "pdf":
                    doc.ExportAsFixedFormat(str(out), 17)
                else:
                    doc.SaveAs2(str(out), SAVE_FORMATS[target])
            finally:
                doc.Close(False)
        elif kind == "excel":
            app.Visible = False
            app.DisplayAlerts = False
            book = app.Workbooks.Open(str(src), 0, True)
            try:
                if target == "pdf":
                    book.ExportAsFixedFormat(0, str(out))
                elif target == "csv":
                    saved = _save_sheets(book, workdir)
                else:
                    book.SaveAs(str(out), SAVE_FORMATS[target])
            finally:
                book.Close(False)
        else:
            deck = app.Presentations.Open(str(src), True, False, False)
            try:
                deck.SaveAs(str(out), 32 if target == "pdf" else SAVE_FORMATS[target])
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
    return saved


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


def _office_libreoffice(src, workdir, target):
    """Convert with LibreOffice and return (file, sheet name or None) pairs."""
    exe = _find_soffice()
    if exe is None:
        raise ConversionError("LibreOffice is not installed")
    profile = (workdir / "lo-profile").as_uri()
    subprocess.run(
        [exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
         LIBREOFFICE_FILTERS.get(target, target),
         "--outdir", str(workdir), str(src)],
        check=True, capture_output=True, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if target == "csv":
        saved = []
        for path in sorted(workdir.glob("*.csv"), key=lambda item: item.stat().st_mtime_ns):
            data = path.read_bytes()
            if not data.startswith(UTF8_MARK):
                path.write_bytes(UTF8_MARK + data)
            saved.append((path, path.stem.removeprefix(f"{src.stem}-")))
    else:
        out = workdir / f"{src.stem}.{target}"
        saved = [(out, None)] if out.exists() else []
    if not saved:
        raise ConversionError("LibreOffice produced no output")
    return saved


def convert_office(src, workdir, target):
    """Convert with Microsoft Office when available, otherwise LibreOffice.

    Return (file, sheet name or None) pairs; CSV gives one per worksheet.
    """
    errors = []
    try:
        saved = _office_com(src, workdir, target)
        if all(path.exists() for path, _ in saved):
            return saved
        errors.append("Office produced no output")
    except ConversionError:
        raise
    except Exception as exc:
        errors.append(f"Office: {exc}")
    for path in workdir.glob(f"*.{target}"):
        path.unlink()
    try:
        return _office_libreoffice(src, workdir, target)
    except Exception as exc:
        errors.append(f"LibreOffice: {exc}")
    raise ConversionError("Needs Microsoft Office or LibreOffice. " + "; ".join(errors))


def office_to_pdf(src, workdir):
    """Convert an Office file to PDF and return its path."""
    return convert_office(src, workdir, "pdf")[0][0]
