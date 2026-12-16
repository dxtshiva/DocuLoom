# Convert tool, and Office files that keep their format in Compress

## Convert tool

A third entry in the side rail, beside Merge and Compress. Add files, pick one output format, click **Convert**, and choose a folder. Originals are not changed, and existing files are not overwritten.

| Input | Can become |
|---|---|
| PDF | JPG, PNG, TIFF, Word (`.docx`), text (`.txt`) |
| Image (`.jpg` `.png` `.bmp` `.tif` `.gif`) | PDF, JPG, PNG, TIFF, BMP |
| `.doc` `.docx` `.rtf` | PDF, DOCX, DOC, RTF |
| `.xls` `.xlsx` | PDF, XLSX, XLS, CSV |
| `.ppt` `.pptx` | PDF, PPTX, PPT |
| `.txt` `.md` `.html` `.csv` | PDF |

- A file that cannot become the chosen format is marked and skipped.
- PDF to images: one picture per page, all in the chosen folder, named `report_01.jpg`. The DPI box starts at 150 (36 to 600).
- PDF to Word: done by DocuLoom itself, with a note that the layout is simplified.
- Excel to CSV: one file per sheet, named `book_Sheet1.csv`.
- PDF inputs take a page range, and the password, repair, and signed or restricted warnings work as in Merge.
- **Protect output** applies to PDF results.
- Image and text page settings from Merge are shown when the output is PDF.

## Compress keeps Office formats

- **Output: Keep format** covers images, `.docx`, `.xlsx`, and `.pptx`. Pictures inside an Office file are resized and recompressed at the chosen level; text, video, audio, and vector drawings are left as they are.
- A copy is saved only when it is smaller. A target size steps through stronger settings as it does for PDFs.
- `.doc`, `.xls`, `.ppt`, `.rtf`, and text files still become PDF.
- Kept Office files are not password protected.

## Proposed details to confirm

- JPG quality is fixed at 90 in Convert.
- Transparent images become white-backed in JPG and BMP.
- A multi-page TIFF converted to another image format gives one file per page. An animated GIF gives its first frame.
- CSV files are written as UTF-8, so non-English text opens correctly in Excel.

## Tasks

- [x] 1. Compress keeps `.docx`, `.xlsx`, `.pptx`. Verify: each result opens in Office and is smaller.
- [x] 2. Convert page with "to PDF" for every input. Verify: one PDF per file, with and without protection.
- [x] 3. PDF to JPG, PNG, TIFF, and text, with page range and DPI. Verify: page count and pixel size.
- [x] 4. Image to image. Verify: every pair, transparency, multi-page TIFF.
- [x] 5. Office to Office and Excel to CSV. Verify: with Office and with LibreOffice.
- [x] 6. PDF to Word. Built into DocuLoom with pdfplumber and python-docx; Microsoft Word is not used because it hung when automated.
- [x] 7. README, roadmap, build, review.

## Risks

| Risk | Handling |
|---|---|
| Rewriting an Office file could damage it | Open every test result in Office |
| Password-protected Office files stall until the 300 s limit | Unchanged; reported as timed out |
| LibreOffice export of each sheet to CSV is not tried yet | Check in task 5 |
