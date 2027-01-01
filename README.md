# DocuLoom

A Windows document suite. **Merge** combines PDFs, images, Office documents, and text files into a single PDF. **Compress** makes smaller copies of them. **Convert** turns them into other formats. **Pages** splits, extracts, rotates, reorders, and trims the pages of PDFs. **Protect** locks PDFs with passwords and limits printing, copying, and editing.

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
2. Reorder with **Up** and **Down** or by dragging rows. To keep only some pages, click the **Pages** cell of a PDF, a TIFF with several pages, or a Word, Excel, or PowerPoint file, or select the row and click **Pages…**. Type page numbers and ranges, for example `1-3,5,8-`; `odd`, `even`, and `last` also work, as in `2-last`. A Word, Excel, or PowerPoint file is converted in the background the first time, to count its pages, and that PDF is used by the merge.
3. Hover a PDF or image row to see a preview of its first page.
4. Adjust image and text page settings in the right panel.
5. Click **Merge** once every file is checked, and choose where to save the PDF. A progress window names the current step, with one bar that fills once for the whole merge, then shows the result. With a target size it also shows the number of the attempt.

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

- PDF to images gives one picture per page, named `report_01.jpg`, at the chosen DPI. Click the **Pages** cell to convert only some pages.
- PDF to Word is done by DocuLoom itself. It keeps paragraphs, headings, bold and italic, pictures, filled form values, and tables that have drawn lines. Columns are read one after the other. Lists in a PDF's own text become ordinary lines, fonts are replaced, and drawings made of lines and shapes are not copied, so check the result.
- A page without usable text, such as a scan, is read with text recognition on this computer: Tesseract, with RapidOCR as a second reader for English pages Tesseract is not sure of, for numbers, and for short table cells without Hindi. English and Hindi are offered under **Language**; **Automatic** picks the model from the script on the page. Paragraphs, bulleted and numbered lists, and tables drawn with lines become Word text, lists, and tables. Merged cells and column widths are kept, also when a photograph shows the table slanted or bent. Where text touches the lines, two cells can still be joined or an extra narrow column can appear, and small Hindi text there can be misread, most often on poor photographs, so check such tables. Charts, diagrams, photographs, logos, stamps, and signatures longer than about 2 cm are kept as pictures; the words inside them are also written as text, but doubtful letters from a signature, stamp, or logo are left out. Text that cannot be read on a poor photograph can be kept as a picture too. A table cell under a stamp or signature shows a small picture of itself besides its text, and the report names it. Bold and italic words are kept where they clearly stand out, not on poor photographs. A line repeated at the top or bottom of at least three pages and two thirds of the file goes into the header or footer of the Word file, with real page numbers. Formulas on such pages are kept as pictures. **Scan every page** reads all pages this way, and **Always scan** only the pages typed there, such as `2-5`; the others stay automatic. Parts of a page that the first reading passes over are read again. Lines the reader is not sure of are highlighted in yellow in the Word file, and so is each number that the two readers read differently; the second reader's number is written, unless it did not see a number there. A page with a large share of doubtful text, or with hardly any text, is named in the result window as one to check. When text recognition was used, a report is saved next to the Word file as `name_report.txt`: the settings, how each page was read, the tables rebuilt, the pages to check, the numbers to check, and the doubtful lines. A page with ruled rows that could not be rebuilt as a table is named too. The highlight marks where to look; it does not mean the text is wrong, and some wrong text is not highlighted.
- Before a PDF to Word conversion with pages to scan, the line beside **Convert** shows how many there are and about how long they take. The time comes from the last conversion on this computer.
- When such a conversion is cancelled or interrupted, the pages already read are kept in `%LOCALAPPDATA%\DocuLoom\unfinished`. The next conversion of the same file with the same settings asks whether to continue. The kept pages are not encrypted; they are deleted when the conversion finishes, or when DocuLoom starts after 7 days. Nothing is kept of a PDF with a password.
- Excel to CSV gives one UTF-8 file per visible sheet, named `book_Sheet1.csv`. Numbers are written as stored, in full precision, and dates as year-month-day; hidden sheets are skipped and the result says so. With LibreOffice, a sheet name holding `< > " |` cannot be exported.
- PDF to text keeps Hindi, Arabic, Hebrew, and other complex scripts by reading the text layer of the PDF.
- A `.txt` file with Hindi, Arabic, Hebrew, or another complex script is drawn as shapes with a hidden text layer, so search and copy give the right letters. Markdown, HTML, and CSV files with these scripts look right, but search and copy in the PDF can lose letters.
- Cancel stops Word, Excel, and PowerPoint at once by ending the instance DocuLoom started; Office may offer to recover the file the next time it starts.
- Text files are read as UTF-8, UTF-16, or UTF-32 when a byte order mark or the zero bytes say so, otherwise as UTF-8, and last in the code page of the computer; the status then reads **Text read as ...**. Files over 60 MB are refused. Page numbers are printed only when **Page numbers** is ticked.
- A page range may leave out either end: `3-` is page 3 to the last, `-3` is pages 1 to 3, and `-` is every page.
- **Protect output** applies to PDF results only.

## Using Pages

1. Add PDFs. Other files are marked **Only PDFs** and skipped.
2. Pick an operation. The **Pages** column of each file then means what the note under the operation says, and a file that needs pages shows what to type.
3. Click **Pages** and choose a folder. Originals are not changed and existing files are not overwritten; a name already taken gets (2), (3), and so on.

| Operation | Pages column | Setting | Result |
|---|---|---|---|
| Extract pages | pages to keep (required) | | `name_extracted.pdf` |
| Delete pages | pages to remove (required) | | `name_trimmed.pdf` |
| Split | pages to split (empty is all) | every page, every N pages, or typed ranges such as `1-3,4-9` (the column is then left empty) | `name_part01.pdf`, `name_part02.pdf`, … |
| Rotate | pages to rotate (empty is all) | 90° right, 180°, 90° left | `name_rotated.pdf` |
| Reorder pages | the new order, such as `3,1,2` (required); pages not typed follow in their old order; a page typed twice is an error | | `name_reordered.pdf` |
| Reverse pages | pages to reverse among themselves (empty is all) | | `name_reversed.pdf` |
| Remove blank pages | pages to check (empty is all) | Strict, Normal, Loose | `name_no-blanks.pdf` |
| Insert blank pages | pages to insert after, or `end` (required) | how many per place | `name_with-blanks.pdf` |
| Resize | pages to resize (empty is all) | A4 or Letter | `name_a4.pdf`, `name_letter.pdf` |
| Two pages per sheet | pages to place, in the order typed (empty is all) | A4 or Letter | `name_2up.pdf` |

- Bookmarks, links, filled form fields, page labels, attached files, and the title and author stay with the pages that are kept. Resize keeps form fields fillable and links working; the scaled page content is cut to the old visible area, and bookmark and link positions inside a page are not moved.
- Two pages per sheet puts the pages on landscape sheets from left to right, the odd page last on its own. It does not keep bookmarks, links, or notes, and turns form fields into fixed text, so a warning comes first.
- A blank page is judged from its picture, not its text, with the outer 4% of the page ignored because scanners shade it. **Normal** ignores scanner speckle and edge shading but keeps a page with a page number or a few marks; **Strict** keeps a page with any mark; **Loose** also removes a page that has only a page number or a few words. A page with form fields or notes, or with 10 or more letters or digits of hidden text, is never counted as blank. No file is written when nothing is blank, and the summary names the pages removed.
- Insert blank pages makes each new page the size of the page before it.
- **Protect output** applies to every file written, and passwords, repair, and the signed and restricted warnings work as in the other tools. A signature does not survive any operation.

## Using Protect

1. Add PDFs. Other files are marked **Only PDFs**. A PDF that already has a password asks for it first.
2. Select one or more files, type a password twice, and click **Set for selected files**, or click **Set for all files**. Files with the same password are shown as a group, such as `Group 1 (3 files)`.
3. Click **Protect** and choose a folder. Locked files are saved as `name_protected.pdf`. Nothing is saved while any file in the list has no password, unless it is marked with **Only limits, no password**.

- **Make a strong password** fills in 16 random characters for a file or a group. **Strong password for each** gives every selected file its own, or every file when none is selected.
- **Remove password** saves the selected files without the password they were opened with, as `name_unlocked.pdf`. Setting a password on such a file changes it.
- **Make a list to fill in** saves an Excel list with the names of the files. Type the passwords in the second column, save the list, and click **Load a list**. Its cells are text, so Excel keeps a password such as `00123` as it is.
- **Load a list** also reads your own `.xlsx` and `.csv` lists: the file name in the first column, with or without `.pdf`, and the password in the second. A window shows every line before a password is set. Lines that Excel may have changed are not ticked and say why. Dates, files that are not in DocuLoom, and files listed twice cannot be used. Save an old `.xls` list as `.xlsx` first.
- **Limits** block printing, copying, or editing for the selected files; with editing blocked, filling in forms can stay allowed. Reading aloud always stays allowed. Limits are a request: many PDF readers follow them, but some programs ignore them, DocuLoom among them. Only a password keeps people out.
- **Only limits, no password** lets the selected files open without a password, but with the ticked limits.
- Limits are lifted by an owner password. DocuLoom makes a random one for each run and shows it with the other passwords in the result window.
- A PDF that already has limits is marked **Restricted**, also after it was opened with its password. Every tool warns before it writes a result without those limits.
- **Replace the originals** puts the result in place of each file instead of making a copy, after a warning. It is off each time DocuLoom starts. A repaired file can only be saved as a copy.
- Every result is opened again before it is saved, to check that it needs its password. PDFs are encrypted with AES-256.
- A hint appears for a password that is easy to guess: under 12 characters, digits only, or the name of the file.
- A forgotten password cannot be recovered. The result window can show the passwords and save them as a text file, which anyone can read, as they can a filled-in list.

## Passwords

A PDF that needs a password shows **Password needed**. After the files are checked, one window lists every such file with its own password box; **Use for all files** tries an accepted password on the others. Choose **Skip for now** to leave a file locked, and click its status to be asked again. Passwords are kept only while DocuLoom is open. Password-protected Office documents are not supported.

To protect the result of another tool, tick **Require a password** under **Protect output** on its page and type the password twice. PDFs are encrypted with AES-256, and in Compress they are saved even when not smaller. Images kept in their own format are not protected. Without this option, the result made from a protected file has no password.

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

- `src\doculoom\engine` converts, merges, compresses, and repairs files, and changes the pages of PDFs (`pageops.py`, with the copying shared with Merge in `copying.py`).
- `vendor\ghostscript` holds the Ghostscript files fetched by `fetch-ghostscript.ps1` (not committed).
- `vendor\ocr` holds the text recognition models fetched by `fetch-ocr-models.ps1` (not committed).
- `src\doculoom\ui` holds the window: file list, options panel, progress popup, workers, theme.
- `assets` holds the icon, file-type icons, and the Inter font. See `THIRD_PARTY_NOTICES.md`.

## Icon

`assets\icon.ico` is generated by `tools\make_icon.py`.

## Licence

GPL-3.0. See `LICENSE`.
