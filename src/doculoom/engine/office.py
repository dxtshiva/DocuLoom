"""Convert Word, Excel, and PowerPoint files to PDF, other Office formats, and CSV."""
import csv
import datetime
import gc
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import suppress
from pathlib import Path
from xml.etree import ElementTree

from doculoom.engine.kinds import EXCEL_EXT, OOXML_EXT, WORD_EXT, Cancelled, ConversionError

OFFICE_TIMEOUT = 300
LIBREOFFICE_TIMEOUT = 600
MAX_PART_BYTES = 50_000_000
EMPTY_RELATIONSHIPS = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
HTML_PARTS = (".htm", ".html", ".mht", ".mhtml", ".xhtml")
REMOTE_ADDRESS = re.compile(rb"(?i)(?:https?|ftp|file)://[^\s\"'<>)]+|\\\\[^\s\"'<>]+")
CHAR_REFERENCE = re.compile(rb"&#(x[0-9a-fA-F]+|[0-9]+);")
FORMULA_ELEMENT = re.compile(rb"<(?:\w+:)?f\b(?:[^>/]|/(?!>))*>.*?</(?:\w+:)?f>", re.DOTALL)
WEB_FUNCTION = re.compile(rb"(?i)WEBSERVICE")
RTF_TEMPLATE = re.compile(rb"\{\\\*\\template[^}]*\}", re.IGNORECASE)
RTF_FIELD = re.compile(rb"(?i)\b(?:INCLUDEPICTURE|INCLUDETEXT|LINK|DDEAUTO|DDE|IMPORT)\b")
RTF_LINK = re.compile(rb"\\objlink\b", re.IGNORECASE)
RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
LOCAL_TARGET = "unavailable"
UPDATE_FIELDS = re.compile(rb"<w:updateFields\b[^>]*/>")
FULL_CALCULATION = re.compile(rb'\sfullCalcOnLoad="(?:1|true)"')
PROCESS_IMAGES = {"word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE"}
# Save format numbers used by Office. CSV is the UTF-8 form.
SAVE_FORMATS = {"docx": 16, "doc": 0, "rtf": 6, "xlsx": 51, "xls": 56, "csv": 62, "pptx": 24, "ppt": 1}
LIBREOFFICE_FILTERS = {
    "docx": "docx:MS Word 2007 XML", "doc": "doc:MS Word 97", "xlsx": "xlsx:Calc MS Excel 2007 XML",
    "xls": "xls:MS Excel 97", "pptx": "pptx:Impress MS PowerPoint 2007 XML", "ppt": "ppt:MS PowerPoint 97",
    "csv": "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1",
}
UTF8_MARK = b"\xef\xbb\xbf"
OLE_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")
ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
ENCRYPTION_SCAN = 2_000_000
PACKAGE_FOLDERS = {"word": "word/", "excel": "xl/", "powerpoint": "ppt/"}
KIND_NAMES = {"word": "a Word", "excel": "an Excel", "powerpoint": "a PowerPoint"}
ROWS_PER_READ = 5000
EXCEL_ERRORS = {
    -2146826281: "#DIV/0!", -2146826246: "#N/A", -2146826259: "#NAME?", -2146826288: "#NULL!",
    -2146826252: "#NUM!", -2146826265: "#REF!", -2146826273: "#VALUE!",
}
SAFE_FOLDER_ROOTS = ("PUBLIC", "ProgramData")


class NoOffice(Exception):
    """Microsoft Office, or LibreOffice, is not installed."""

    needs = "Needs Microsoft Office or LibreOffice"


class NoPdfPart(NoOffice):
    """The installed Microsoft Office is the 2007 version and cannot save PDF files."""

    needs = "Office 2007 needs Service Pack 2, or Microsoft's Save as PDF add-in, to make PDFs"


def _kind(path):
    ext = Path(path).suffix.lower()
    return "word" if ext in WORD_EXT else "excel" if ext in EXCEL_EXT else "powerpoint"


def _text_like(head):
    """Return whether the start of a file reads as text: a byte order mark, or hardly any control characters."""
    if head.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return True
    controls = sum(1 for byte in head if byte < 32 and byte not in (9, 10, 12, 13))
    return controls <= 2 or controls * 50 < len(head)


def check(path):
    """Raise ConversionError when a file cannot be what its extension says, before Office or LibreOffice sees it."""
    path = Path(path)
    if path.stat().st_size == 0:
        raise ConversionError("Empty file")
    ext, kind = path.suffix.lower(), _kind(path)
    with open(path, "rb") as handle:
        head = handle.read(ENCRYPTION_SCAN)
    wrong = ConversionError(f"Not {KIND_NAMES[kind]} file")
    ole, package, rich = head.startswith(OLE_SIGNATURE), head.startswith(b"PK"), head.lstrip(b"\xef\xbb\xbf \t\r\n\0").startswith(b"{\\rtf")
    if ext in OOXML_EXT:
        if ole:
            if ENCRYPTED_PACKAGE in head:
                raise ConversionError("Password protected file")
            return
        if rich:
            return
        if not package:
            raise wrong
        try:
            with zipfile.ZipFile(path) as archive:
                if not any(name.lower().startswith(PACKAGE_FOLDERS[kind]) for name in archive.namelist()):
                    raise wrong
        except zipfile.BadZipFile:
            raise ConversionError("The file is damaged") from None
    elif not (ole or package or rich or _text_like(head[:4096])):
        raise wrong


def _owner_name(rels_name):
    """Return the name of the part that a relationships part belongs to."""
    folder, _, file = rels_name.rpartition("/_rels/") if "/_rels/" in rels_name else ("", "", rels_name.removeprefix("_rels/"))
    return (folder + "/" if folder else "") + file.removesuffix(".rels").removesuffix(".RELS")


def _is_hyperlink(identifier, owner):
    """Return whether a relationship id is used by a link that is clicked, not by a picture or other content."""
    if not owner:
        return False
    pattern = rb"<[^>]*(?:hyperlink|hlink)[^>]*\bid\s*=\s*[\"']" + re.escape(identifier.encode()) + rb"[\"']"
    return re.search(pattern, owner, re.IGNORECASE) is not None


def _localised(data, owner):
    """Return relationship XML in which every external target except a clicked hyperlink is a missing local file.

    Return None when nothing changed. A part that cannot be read is replaced by an empty one.
    """
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return EMPTY_RELATIONSHIPS
    changed = False
    for relation in root:
        if relation.get("TargetMode", "").lower() != "external":
            continue
        if relation.get("Type", "").lower().endswith("/hyperlink") and _is_hyperlink(relation.get("Id", ""), owner):
            continue
        relation.set("Target", LOCAL_TARGET)
        changed = True
    if not changed:
        return None
    ElementTree.register_namespace("", RELATIONSHIPS)
    return ElementTree.tostring(root, encoding="UTF-8", xml_declaration=True)


def _plain_letters(data):
    """Write the letters and digits that are given as character references as themselves."""
    def put(match):
        text = match.group(1)
        code = int(text[1:], 16) if text[:1] in b"xX" else int(text)
        return bytes([code]) if 32 <= code < 127 and chr(code) not in "<>&\"'" else match.group(0)
    return CHAR_REFERENCE.sub(put, data)


def _without_web_formulas(data):
    """Take web formulas out of a spreadsheet part, keeping their stored values."""
    data = _plain_letters(data)
    data = FORMULA_ELEMENT.sub(lambda match: b"" if b"webservice" in match.group(0).lower() else match.group(0), data)
    return WEB_FUNCTION.sub(b"WEBSERVICX", data)


def _cleaned_part(name, data, owner):
    """Return the part's data without anything that fetches from the network, or None when unchanged."""
    lower = name.lower()
    if lower.endswith(".rels"):
        return _localised(data, owner)
    if lower == "word/settings.xml":
        cleaned = UPDATE_FIELDS.sub(b"", data)
    elif lower == "xl/workbook.xml":
        cleaned = _without_web_formulas(FULL_CALCULATION.sub(b"", data))
    elif lower.startswith("xl/") and lower.endswith(".xml"):
        cleaned = _without_web_formulas(data)
    elif lower.endswith(HTML_PARTS):
        cleaned = REMOTE_ADDRESS.sub(LOCAL_TARGET.encode(), data)
    else:
        return None
    return None if cleaned == data else cleaned


def _neutral_rtf(src, workdir):
    """Return an RTF file without templates, linked objects, and fields that load from elsewhere, or src."""
    data = Path(src).read_bytes()
    cleaned = RTF_TEMPLATE.sub(b"", data)
    cleaned = RTF_FIELD.sub(lambda match: match.group(0) + b"X", cleaned)
    cleaned = RTF_LINK.sub(b"\\\\objlinx", cleaned)
    if cleaned == data:
        return src
    out = Path(workdir) / "local" / Path(src).name
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(cleaned)
    return out


def neutralise(src, workdir):
    """Return src, or a copy in workdir that cannot fetch linked pictures, templates, or web formulas.

    External targets other than clicked hyperlinks point at a missing local file in the copy.
    """
    src = Path(src)
    if src.suffix.lower() == ".rtf":
        return _neutral_rtf(src, workdir)
    if src.suffix.lower() not in OOXML_EXT:
        return src
    try:
        with zipfile.ZipFile(src) as archive:
            edits = {}
            for info in archive.infolist():
                lower = info.filename.lower()
                if lower.endswith(".rels") and info.file_size > MAX_PART_BYTES:
                    edits[info.filename] = EMPTY_RELATIONSHIPS
                elif lower.endswith((".rels", ".xml") + HTML_PARTS) and info.file_size <= MAX_PART_BYTES:
                    owner = None
                    if lower.endswith(".rels"):
                        try:
                            owner = archive.read(_owner_name(info.filename))
                        except (KeyError, RuntimeError):
                            owner = None
                    cleaned = _cleaned_part(info.filename, archive.read(info), owner)
                    if cleaned is not None:
                        edits[info.filename] = cleaned
            if not edits:
                return src
            out = Path(workdir) / "local" / src.name
            out.parent.mkdir(exist_ok=True)
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
                for info in archive.infolist():
                    entry = zipfile.ZipInfo(info.filename, info.date_time)
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    if info.filename in edits:
                        target.writestr(entry, edits[info.filename])
                    else:
                        with archive.open(info) as reader, target.open(entry, "w", force_zip64=info.file_size >= 2**31) as writer:
                            shutil.copyfileobj(reader, writer)
    except zipfile.BadZipFile:
        return src
    return out


def _pids(image):
    """Return the process ids currently running the given executable."""
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    return {int(row[1]) for row in csv.reader(out.splitlines()) if len(row) > 1 and row[0].upper() == image}


def _text_of(value):
    """Return a cell value as CSV text: numbers in full precision, dates and times in year-month-day form."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int) and value in EXCEL_ERRORS:
        return EXCEL_ERRORS[value]
    if isinstance(value, datetime.datetime):
        if (value.year, value.month, value.day) == (1899, 12, 30):
            return value.strftime("%H:%M:%S")
        return value.strftime("%Y-%m-%d" if value.time() == datetime.time(0) else "%Y-%m-%d %H:%M:%S")
    if isinstance(value, (int, float)):
        return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(float(value))
    return str(value)


def _last_used(sheet, order):
    """Return the last row (order 1) or column (order 2) that holds anything, or 0 for an empty sheet."""
    found = sheet.Cells.Find("*", sheet.Cells(1, 1), -4123, 2, order, 2)
    return 0 if found is None else (found.Row if order == 1 else found.Column)


def _write_sheet(sheet, path):
    """Write a worksheet as UTF-8 CSV with the value of every cell, hidden rows and columns included."""
    with suppress(Exception):
        if sheet.FilterMode:
            sheet.ShowAllData()
        sheet.Rows.Hidden = False
        sheet.Columns.Hidden = False
    rows, columns = _last_used(sheet, 1), _last_used(sheet, 2)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        for first in range(1, rows + 1, ROWS_PER_READ):
            last = min(first + ROWS_PER_READ - 1, rows)
            values = sheet.Range(sheet.Cells(first, 1), sheet.Cells(last, columns)).Value
            values = values if isinstance(values, tuple) else ((values,),)
            for row in values:
                writer.writerow([_text_of(value) for value in row])


def _save_sheets(book, workdir, notes):
    """Save every visible worksheet as a CSV file and return (file, sheet name) pairs."""
    saved, hidden = [], []
    for number in range(1, book.Worksheets.Count + 1):
        sheet = book.Worksheets(number)
        if sheet.Visible != -1:
            hidden.append(sheet.Name)
            continue
        path = workdir / f"export-{number}.csv"
        _write_sheet(sheet, path)
        saved.append((path, sheet.Name))
    _note_csv(notes, hidden, "Numbers are written as stored, in full, and dates as year-month-day")
    return saved


def _note_csv(notes, hidden, how):
    """Add what the CSV files hold that a reader would not expect."""
    if notes is not None:
        notes.append(how)
        if hidden:
            notes.append("Hidden sheets were not exported: " + ", ".join(hidden))


def _office_com(src, workdir, target, notes=None, cancelled=lambda: False):
    """Convert with Microsoft Office and return (file, sheet name or None) pairs."""
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise NoOffice() from None

    kind = _kind(src)
    app_name = {"word": "Word.Application", "excel": "Excel.Application", "powerpoint": "PowerPoint.Application"}[kind]
    out = workdir / f"{src.stem}.{target}"
    saved = [(out, None)]
    pythoncom.CoInitialize()
    app = document = None
    timed_out, stop_watching, stopped = threading.Event(), threading.Event(), []
    timer = None
    try:
        before = _pids(PROCESS_IMAGES[kind])
        try:
            app = win32com.client.DispatchEx(app_name)
        except Exception:
            raise NoOffice() from None
        spawned = _pids(PROCESS_IMAGES[kind]) - before

        def expire():
            timed_out.set()
            for pid in spawned:
                with suppress(OSError):
                    os.kill(pid, signal.SIGTERM)

        timer = threading.Timer(OFFICE_TIMEOUT, expire)
        timer.start()

        def watch():
            while not stop_watching.wait(0.2):
                if cancelled():
                    stopped.append(True)
                    for pid in spawned:
                        with suppress(OSError):
                            os.kill(pid, signal.SIGTERM)
                    return

        threading.Thread(target=watch, daemon=True).start()
        app.AutomationSecurity = 3
        if kind == "word":
            app.Visible = False
            app.DisplayAlerts = 0
            app.Options.UpdateLinksAtOpen = False
            app.Options.UpdateFieldsAtPrint = False
            app.Options.UpdateLinksAtPrint = False
            document = app.Documents.Open(str(src), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False)
            if target == "pdf":
                document.ExportAsFixedFormat(str(out), 17)
            else:
                document.SaveAs(str(out), SAVE_FORMATS[target])
        elif kind == "excel":
            app.Visible = False
            app.DisplayAlerts = False
            document = app.Workbooks.Open(str(src), 0, True)
            if target == "pdf":
                document.ExportAsFixedFormat(0, str(out))
            elif target == "csv":
                saved = _save_sheets(document, workdir, notes)
            else:
                document.SaveAs(str(out), SAVE_FORMATS[target])
        else:
            document = app.Presentations.Open(str(src), True, False, False)
            document.SaveAs(str(out), 32 if target == "pdf" else SAVE_FORMATS[target])
    except Exception:
        if stopped:
            raise Cancelled() from None
        if timed_out.is_set():
            raise ConversionError(f"Timed out after {OFFICE_TIMEOUT} seconds") from None
        if document is not None and target == "pdf" and str(getattr(app, "Version", "")).startswith("12."):
            raise NoPdfPart() from None
        raise
    finally:
        stop_watching.set()
        if timer is not None:
            timer.cancel()
        if document is not None:
            with suppress(Exception):
                document.Close(False) if kind != "powerpoint" else document.Close()
        document = None
        if app is not None:
            with suppress(Exception):
                app.Quit()
        app = None
        gc.collect()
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


def _run_libreoffice(command, cancelled):
    """Run LibreOffice, stopping it on cancel or timeout."""
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    deadline = time.monotonic() + LIBREOFFICE_TIMEOUT
    while True:
        try:
            process.wait(0.2)
            break
        except subprocess.TimeoutExpired:
            stopped = "cancelled" if cancelled() else "timeout" if time.monotonic() > deadline else ""
            if stopped:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                process.wait()
                if stopped == "cancelled":
                    raise Cancelled() from None
                raise ConversionError(f"Timed out after {LIBREOFFICE_TIMEOUT // 60} minutes") from None
    if process.returncode:
        raise ConversionError("LibreOffice could not convert this file")


def _hidden_sheets(src):
    """Return the names of the hidden sheets of an .xlsx file."""
    try:
        with zipfile.ZipFile(src) as archive:
            root = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return set()
    return {sheet.get("name") for sheet in root.iter()
            if sheet.tag.endswith("}sheet") and sheet.get("state") in ("hidden", "veryHidden")}


def _plain_folder():
    """Return a new folder whose path holds no ; or %, which LibreOffice cannot use."""
    for root in (tempfile.gettempdir(), *(os.environ.get(name) for name in SAFE_FOLDER_ROOTS)):
        if root and not set(root) & set(";%") and os.path.isdir(root):
            return Path(tempfile.mkdtemp(prefix="dl_", dir=root))
    raise ConversionError("No folder LibreOffice can use")


def _office_libreoffice(src, workdir, target, cancelled=lambda: False, notes=None):
    """Convert with LibreOffice and return (file, sheet name or None) pairs."""
    exe = _find_soffice()
    if exe is None:
        raise NoOffice()
    if not set(str(workdir)) & set(";%"):
        return _libreoffice_in(exe, src, workdir, target, cancelled, notes)
    plain = _plain_folder()
    try:
        saved = _libreoffice_in(exe, src, plain, target, cancelled, notes)
        moved = []
        for path, sheet in saved:
            shutil.move(path, workdir / path.name)
            moved.append((workdir / path.name, sheet))
        return moved
    finally:
        shutil.rmtree(plain, ignore_errors=True)


def _libreoffice_in(exe, src, folder, target, cancelled, notes):
    profile = (folder / "lo-profile").as_uri()
    _run_libreoffice(
        [exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
         LIBREOFFICE_FILTERS.get(target, target), "--outdir", str(folder), str(src)],
        cancelled,
    )
    if target == "csv":
        saved, hidden = [], []
        skip = _hidden_sheets(src) if src.suffix.lower() == ".xlsx" else set()
        for path in sorted(folder.glob("*.csv"), key=lambda item: item.stat().st_mtime_ns):
            sheet = path.stem.removeprefix(f"{src.stem}-")
            if sheet in skip:
                path.unlink()
                hidden.append(sheet)
                continue
            data = path.read_bytes()
            if not data.startswith(UTF8_MARK):
                path.write_bytes(UTF8_MARK + data)
            saved.append((path, sheet))
        _note_csv(notes, hidden, "Cells are written as LibreOffice shows them")
    else:
        out = folder / f"{src.stem}.{target}"
        saved = [(out, None)] if out.exists() else []
    if not saved:
        raise ConversionError("LibreOffice produced no output")
    return saved


def convert_office(src, workdir, target, cancelled=lambda: False, notes=None):
    """Convert with Microsoft Office when available, otherwise LibreOffice.

    Return (file, sheet name or None) pairs; CSV gives one per worksheet. notes, when given, collects
    remarks about what the files hold.
    """
    check(src)
    src = neutralise(src, workdir)
    office_there = libre_there = True
    try:
        saved = _office_com(src, workdir, target, notes, cancelled)
        if cancelled():
            raise Cancelled()
        if all(path.exists() for path, _ in saved):
            return saved
    except (ConversionError, Cancelled):
        raise
    except NoOffice as exc:
        office_there, needs = False, exc.needs
    except Exception:
        pass
    for path in workdir.glob(f"*.{target}"):
        path.unlink()
    if notes is not None:
        notes.clear()
    try:
        return _office_libreoffice(src, workdir, target, cancelled, notes)
    except Cancelled:
        raise
    except NoOffice:
        libre_there = False
    except Exception:
        pass
    if not office_there and not libre_there:
        raise ConversionError(needs)
    raise ConversionError("The file is damaged or cannot be opened")


def office_to_pdf(src, workdir, cancelled=lambda: False):
    """Convert an Office file to PDF and return its path."""
    return convert_office(src, workdir, "pdf", cancelled)[0][0]
