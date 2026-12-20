# DocuLoom

A Windows document suite. **Merge** combines PDFs, images, Office documents, and text files into a single PDF. **Compress** makes smaller copies of them. **Convert** turns them into other formats.

## Supported files

| Kind | Extensions |
|---|---|
| PDF | `.pdf` |
| Images | `.jpg` `.jpeg` `.png` `.bmp` `.tif` `.tiff` `.gif` |
| Word | `.doc` `.docx` `.rtf` |
| Excel | `.xls` `.xlsx` |
| PowerPoint | `.ppt` `.pptx` |
| Text | `.txt` `.md` `.html` `.htm` `.csv` |

Word, Excel, and PowerPoint files are converted with Microsoft Office when it is installed, otherwise with LibreOffice.

## Using Merge

1. Add files with **Add files** or drag them into the list. Each file is checked in the background and shows its status when done.
2. Reorder with **Up** and **Down** or by dragging rows. Double-click the **Pages** cell of a PDF to keep only some pages, for example `1-3,5,8-`.
3. Hover a PDF or image row to see a preview of its first page.
4. Adjust image and text page settings in the right panel.
5. Click **Merge** once every file is checked, and choose where to save the PDF. A progress window shows the conversion and the pages being copied, then the result.

Unreadable files are flagged in the list and skipped. Signed and restricted PDFs are marked, with a warning before processing. The theme can be changed under **View > Theme**.

Filled form fields keep their values in the merged file. Where two files use the same field names, the later file's fields are grouped under a new name.

To shrink the merged file, choose a level under **Compression**.

## Using Compress

1. Add files.
2. Choose a level: **Light** (300 DPI), **Balanced** (150 DPI), **Strong** (120 DPI), or **Custom**. A target size is optional.
3. Under **Output**, choose **Keep format** or **Convert to PDF**. Keep format applies to images, `.docx`, `.xlsx`, and `.pptx`; `.doc`, `.xls`, `.ppt`, `.rtf`, and text files always become PDF.
4. Click **Compress** and pick a folder. Each file gets a `_compressed` copy; originals are not changed.

If a copy would not be smaller, nothing is saved. If the target size cannot be reached, you are asked whether to keep the result.

In a PDF, only the pictures are changed. Each picture is resized to the chosen DPI, judged from the size it is drawn at, and saved as a JPEG at the chosen quality. Text, forms, bookmarks, and links are untouched. Very thin or small pictures, 1-bit scans, and CMYK pictures are left as they are, and a picture already at or below the target is not re-encoded. When large embedded fonts make up much of a PDF that has no form, Ghostscript also trims them.

In a kept Office file only the pictures are resized and recompressed; text, video, audio, and vector drawings stay as they are. Signed Office files are left unchanged.

## Using Convert

1. Add files and pick the **Format**. Files that cannot become it are marked and skipped.
2. Click **Convert** and pick a folder. Originals are not changed and existing files are not overwritten.

| Input | Can become |
|---|---|
| PDF | JPG, PNG, TIFF, Word (`.docx`), text |
| Images | PDF, JPG, PNG, TIFF, BMP |
| `.doc` `.docx` `.rtf` | PDF, DOCX, DOC, RTF |
| `.xls` `.xlsx` | PDF, XLSX, XLS, CSV |
| `.ppt` `.pptx` | PDF, PPTX, PPT |
| Text files | PDF |

- PDF to images gives one picture per page, named `report_01.jpg`, at the chosen DPI. Double-click the **Pages** cell to convert only some pages.
- PDF to Word is done by DocuLoom itself. It keeps paragraphs, headings, bold and italic, pictures, filled form values, and tables that have drawn lines. Columns are read one after the other. Lists in a PDF's own text become ordinary lines, fonts are replaced, and drawings made of lines and shapes are not copied, so check the result.
- A page without usable text, such as a scan, is read with text recognition on this computer: Tesseract, with RapidOCR as a second reader for English pages Tesseract is not sure of. English and Hindi are offered under **Language**; **Automatic** picks the model from the script on the page. Paragraphs, bulleted and numbered lists, and tables drawn with lines become Word text, lists, and tables. Formulas on such pages are kept as pictures. **Scan every page** reads all pages this way.
- Excel to CSV gives one UTF-8 file per visible sheet, named `book_Sheet1.csv`. Numbers are written as stored, in full precision, and dates as year-month-day; hidden sheets are skipped and the result says so. With LibreOffice, a sheet name holding `< > " |` cannot be exported.
- PDF to text keeps Hindi, Arabic, Hebrew, and other complex scripts by reading the text layer of the PDF.
- A `.txt` file with Hindi, Arabic, Hebrew, or another complex script is drawn as shapes with a hidden text layer, so search and copy give the right letters. Markdown, HTML, and CSV files with these scripts look right, but search and copy in the PDF can lose letters.
- Cancel stops Word, Excel, and PowerPoint at once by ending the instance DocuLoom started; Office may offer to recover the file the next time it starts.
- Text files are read as UTF-8, UTF-16, or UTF-32 when a byte order mark or the zero bytes say so, otherwise as UTF-8, and last in the code page of the computer; the status then reads **Text read as ...**. Files over 60 MB are refused. Page numbers are printed only when **Page numbers** is ticked.
- A page range may leave out either end: `3-` is page 3 to the last, `-3` is pages 1 to 3, and `-` is every page.
- **Protect output** applies to PDF results only.

## Passwords

A PDF that needs a password shows **Password needed**. After the files are checked, one window lists every such file with its own password box; **Use for all files** tries an accepted password on the others. Choose **Skip for now** to leave a file locked, and click its status to be asked again. Passwords are kept only while DocuLoom is open. Password-protected Office documents are not supported.

To protect the result, tick **Require a password** under **Protect output** on either page and type the password twice. PDFs are encrypted with AES-256, and in Compress they are saved even when not smaller. Images kept in their own format are not protected. Without this option, the result made from a protected file has no password.

While repairing, compressing, or before encrypting, unprotected working copies are written to the Windows temporary folder. They are removed when the step or batch ends, whether it finished, failed, or was cancelled, and repaired copies when their row is removed or the app closes. If DocuLoom is ended by Windows or the Task Manager it cannot clean up, and its unpacked `_MEI` folder and working folders stay in the temporary folder until you delete them.

Word, Excel, PowerPoint, and LibreOffice files are opened with pictures, templates, and links that point outside the file turned into missing local files, and with web formulas replaced by their stored values, so converting a file makes no network request. Old `.doc`, `.xls`, `.ppt`, and `.rtf` files cannot be changed this way; Word and Excel are told not to update links when they open them, and this was not tested for those formats.

## Damaged files

Each PDF is read through when it is added. One that cannot be opened shows **Needs repair**; one that opens but reports errors shows **Damaged**. Repair works on a copy and never changes the original, and the status then says **Repaired**, **Partly repaired** (pages or content were lost), **Looks blank**, or **Could not be repaired**. A **Damaged** file you do not repair can still be used as it is. Damage inside an image cannot always be detected, so check important results.

## Run from source

Requires Windows 10 or 11 and Python 3.14.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.\fetch-ghostscript.ps1
.\fetch-ocr-models.ps1
.venv\Scripts\python -m doculoom
```

Run the tests with `.venv\Scripts\python -m pytest`.

`requirements.in` lists the packages DocuLoom needs. `requirements.txt` pins them and everything they pull in to exact versions and file hashes, and pip refuses a file that does not match. The build checks the bundled Ghostscript files against known hashes, and the release workflow uses actions pinned to commit hashes.

## Build the executable

```powershell
.\build.ps1
```

This writes `dist\DocuLoom.exe` and `dist\DocuLoom.exe.sha256`.

## Releases

```powershell
.\release.ps1 0.2.0
git push origin HEAD v0.2.0
```

`release.ps1` runs the tests, updates the version and `CHANGELOG.md`, commits, creates the tag `v0.2.0`, builds the executable, and saves it in `releases\v0.2.0\local` with its checksum and the release notes. Pushing the tag starts the GitHub Actions workflow, which builds the executable and publishes a GitHub Release with `DocuLoom.exe` and its checksum.

Once that workflow has finished, keep the GitHub-built copy too:

```powershell
.\fetch-release.ps1 0.2.0
```

This downloads the release files into `releases\v0.2.0\github` and checks them against the published checksum. The `releases` folder is not committed. Every GitHub Release keeps its files permanently.

## Source layout

- `src\doculoom\engine` converts, merges, compresses, and repairs files.
- `vendor\ghostscript` holds the Ghostscript files fetched by `fetch-ghostscript.ps1` (not committed).
- `vendor\ocr` holds the text recognition models fetched by `fetch-ocr-models.ps1` (not committed).
- `src\doculoom\ui` holds the window: file list, options panel, progress popup, workers, theme.
- `assets` holds the icon, file-type icons, and the Inter font. See `THIRD_PARTY_NOTICES.md`.

## Icon

`assets\icon.ico` is generated by `tools\make_icon.py`.

## Licence

GPL-3.0. See `LICENSE`.
