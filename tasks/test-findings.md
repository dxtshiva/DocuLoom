# Test findings

Fixed since this run: problems 1 to 5 and password-protected PDFs. Problems 6 to 11 are open.

Tested on throwaway copies of the project on one Windows 11 PC with Microsoft Office, LibreOffice, and Ghostscript 10.08.1.

## Must fix

| # | Problem | Evidence | Proven fix |
|---|---|---|---|
| 1 | Merge erases filled form values and tick boxes | Both renderers show empty boxes after a merge. Present since the first version | Append each file with `PdfWriter.append(reader, pages=...)`. Values stay visible and editable, with duplicate field names and page selections |
| 2 | Repair reports "Repaired" for partial or blank results | 33 of 58 repaired files were wrong: 24 partial, 9 empty | Fail, "Partly repaired", or "Looks blank" from Ghostscript's messages and an ink check. No false "Repaired" in the same 58 cases |
| 3 | `release.ps1` crashes on the first release | `git describe` fails with no tags, after the version file has changed | Use `git tag --list "v*" --sort=-v:refname`. Two releases then succeeded |
| 4 | Damaged files shown as "Ready" merge wrongly | 14 of 30 damaged files that opened | A Ghostscript read-through when adding catches 11 of the 14, about 0.4 s per small file, with no false alarm on undamaged files |

## Should fix

| # | Problem | Notes |
|---|---|---|
| 5 | Paths longer than 260 characters fail in Ghostscript (compress, repair, preview) | Merge itself works. No fix tried |
| 6 | Below about 1000 px wide the file name column shrinks to 43 px | |
| 7 | Saving over a file open elsewhere shows a raw Windows error | The old file stays intact |
| 8 | Password-protected Word, Excel, and PowerPoint files stall until the 300 s limit | The limit works and leaves no process behind |
| 9 | Merge drops the bookmarks inside source files | Only one bookmark per file is added |
| 10 | HTML and Markdown files can embed pictures from anywhere on the PC | No web requests are made |
| 11 | The build packs NumPy (about 11 MB) if it happens to be installed | Exclude it in the build definition |

## Minor

- An image of about 200 megapixels is refused with "No pages to merge".
- Compressing an already compressed file compresses it again.
- Wide Excel sheets split across several pages.

## Passwords

- The app cannot open AES-protected PDFs today.
- Cancel and the time limit work when the job is sent through standard input, leaving no process behind.
- Hindi and emoji passwords work on AES-256. On AES-128 and RC4 it depends on the program that made the file; where pypdf opens it, Ghostscript does too.
- Ghostscript must try UTF-8, then Latin-1. The encryption revision does not decide it.
- Several files with different passwords merge, and signatures are still detected after unlocking.
- Decryption works from inside a packaged executable. Size goes from 44.5 MB to 48.2 MB.
- Start time is 2.6 to 4 s with or without the library.

## Works

- All 45 tests on a fresh copy and environment, and the dependency audit.
- Real `.docx`, `.doc`, `.xlsx`, `.xls`, `.pptx`, and `.ppt` through both Office and LibreOffice, with Hindi text kept.
- Dropping files, hover preview, typing a page range, reorder buttons, closing during file checks.
- No temporary folders left after closing.
- 300 scanned pages (353 MB): merge 2 s using 873 MB of memory, compress 30 s.
- `fetch-release.ps1` against a local server: good, altered, and missing downloads.

## Not tested

- The GitHub Actions workflow on GitHub (the file parses).
- A PC without Office or Ghostscript.
- Reordering by dragging with the mouse.
- How compressed pages look.
- The installer download branch of `fetch-ghostscript.ps1`.
