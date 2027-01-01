# DocuLoom roadmap

Capabilities are based on trials with Ghostscript 10.08.1 (official Windows files) on sample documents.

## Stage 1: Compress (built)

- Compress tool in the side rail, and a compression setting in Merge.
- Levels: Light (300 DPI), Balanced (150 DPI, default), Strong (100 DPI), and Custom (DPI and JPEG quality).
- Optional target size in MB. If it cannot be reached, show the size achieved and ask whether to keep it.
- Accepts every file type Merge accepts. Image files can stay as images or become PDFs.
- One compressed copy per file in a chosen folder. Originals are not changed.
- Damaged or restricted PDFs: one prompt after adding files, then repair the accepted ones.
- Signed PDFs: marked in the list, with one warning before processing.
- PDF pictures are resized and re-encoded by DocuLoom itself (pypdf and Pillow). Ghostscript trims large fonts, renders the hover preview, and repairs files. pypdf does the merging.

## Convert (built)

- Convert tool in the side rail: PDF to JPG, PNG, TIFF, Word (simplified layout), and text; images and Office files to PDF or another format of their kind; text files to PDF.
- Not built: greyscale and PDF/A-2 output (PDF/A output not validated).

## Pages (built)

- Pages tool in the side rail: extract, delete, split, rotate, reorder, reverse, remove and insert blank pages, resize to A4 or Letter, and two pages per sheet. Done with pypdf; Ghostscript only draws form fields into the page before two per sheet.
- Page selection in Merge: click the Pages cell or use **Pages…**, with `odd`, `even`, and `last`; page counts for Word, Excel, PowerPoint, and multi-page TIFF files.

## Protect (built)

- Protect tool in the side rail: set, change, or remove the password of one PDF, a group, or all of them, type passwords or load them from an Excel or CSV list, and limit printing, copying, editing, and filling in forms. PDFs are encrypted with AES-256.

## Later stages (order not final)

| Stage | Tool | Capabilities | Limits |
|---|---|---|---|
| 4 | Protect and stamp | Watermark, title and author | Page numbering not yet tried |
| 5 | Scan and clean | OCR to searchable PDF, remove images | OCR needs a language data file (for example `eng.traineddata`) |

## Not available from Ghostscript

- Turning images, text files, or Office documents into PDF
- Signing, redaction, editing text, and filling forms

## Notes for any tool that rewrites a PDF

- Fillable forms are flattened: values stay visible but can no longer be edited.
- Digital signatures become invalid.
- Links, highlights, and bookmarks were kept in trials.
- Accessibility tags have not been checked.

## Possible size reduction

A custom build from the public source (`ArtifexSoftware/ghostpdl`, AGPL) could drop printer drivers, OCR, or Asian-language data. A PDF-only build (`gpdf`) is also available but has no PostScript. Either needs Microsoft C++ Build Tools, a rebuild for each Ghostscript security release, and publishing any source changes. The saving has not been measured.
