# Password-protected PDFs

## Behaviour

1. A PDF that needs a password is marked with a lock and "Password needed".
2. After files are checked, one dialog lists every protected file with its own password box.
   - A wrong password shows "Wrong password" on that row and can be retried.
   - "Use for all files" (off by default) tries an accepted password on the other listed files.
   - "Show passwords" reveals what was typed.
   - "Skip for now" leaves the rows marked. Clicking a row's status reopens the dialog.
3. An unlocked file shows its page count and works with page ranges, preview, merge, and compress.
4. PDFs that are restricted but need no password are marked "Restricted" and confirmed before use.
5. Both pages have a "Protect output" card: checkbox, password, and confirm password.
   - Output is encrypted with AES-256. It is always available.
   - Merge or Compress stops with a message if the passwords are empty or differ.
   - In Compress, one password applies to every PDF output. Images kept in their own format cannot be protected.
   - When protection is on, the file is saved even if it is not smaller.

Passwords stay in memory only. They are never written to settings or logs, and are dropped when a file is removed or the app closes. Password-protected Office documents are not covered.

Ghostscript writes unprotected working files into the temporary folder while repairing, compressing, or before the output is encrypted. These are deleted as soon as the step finishes, and repaired copies when the row is removed or the app closes.

## Verified with Ghostscript 10.08.1 and pypdf

- Password and job sent through standard input: page progress works, and compressed sizes match unprotected files at every level. The password does not appear in the process list.
- AES-256, AES-128, and RC4 open with simple, symbol, and 40-character passwords. pypdf with `cryptography` handles all of them, including accented ones.
- Ghostscript must be tried with UTF-8, then Latin-1; the encryption revision does not decide it. See `test-findings.md`.
- With a wrong password Ghostscript exits successfully and writes an empty result. Passwords must be checked with pypdf first, and "Password did not work" treated as a failure.
- Output encrypted with AES-256 by pypdf keeps bookmarks.
- `cryptography` adds about 3.7 MB to the executable.

## Tasks

Built and tested. Also fixed while building: Ghostscript could not open paths with non-Latin characters or longer than 260 characters.

Fixes 1 to 4 in `test-findings.md` come before the password work.

### 0. Repair must not accept blank or partial results
The current repair reports "Repaired" for output that is blank (5 of 5 pages, or a junk file) or missing pages.
- [x] Fail when Ghostscript cannot initialise the file, or no page has ink.
- [x] Mark as "Partly repaired" with the recovered page count when pages could not be read.
- [x] Ask for a password before repairing a file that declares encryption and cannot be opened.
- Files: `engine/ghostscript.py`, `ui/workers.py`, `tests/test_compress.py`.

### 1. Decryption support
- [x] Add `cryptography`; opening a PDF accepts a password and reports a wrong one.
- [x] Verify: tests for AES-256, AES-128, RC4, and a wrong password; dependency audit.
- Files: `requirements.txt`, `engine/pages.py`, `engine/kinds.py`.

### 2. Confirm Ghostscript with passwords
- [x] Send the job and password through standard input, trying UTF-8 then Latin-1.
- [x] Verify: compress, repair, and preview a protected file; the password is absent from the command line.
- Files: `engine/ghostscript.py`, `engine/compress.py`.
- Depends on: 1.

### 3. Label, dialog, and unlock
- [x] Rows are marked, the dialog unlocks them, and skipped rows can be reopened.
- [x] Restricted files are marked and confirmed.
- Files: `ui/workers.py`, `ui/prompts.py`, `ui/file_list.py`.
- Depends on: 1.

### Checkpoint: unlock works
- [x] All tests pass; screenshots of the list and dialog reviewed.

### 4. Merge, compress, preview, and repair with passwords
- [x] Each works on unlocked files, including signed or damaged ones.
- Files: `engine/merge.py`, `engine/compress.py`, `ui/workers.py`.
- Depends on: 2, 3.

### 5. Protect output
- [x] The card on both pages encrypts results; merge bookmarks are kept.
- Files: new `ui/protect_card.py`, `ui/merge_page.py`, `ui/compress_page.py`.
- Depends on: 4.

### 6. Documentation and build
- [x] README and notices updated; code review; executable rebuilt.
- [x] Verify: a check build unlocks, merges, compresses, and encrypts from inside the executable.
- Depends on: 5.

### Checkpoint: complete
- [x] All tests pass and the executable runs.

## Risks

| Risk | Impact | Handling |
|---|---|---|
| Blank output accepted as success | High | Task 0, plus a pypdf password check before Ghostscript runs |
| Passwords with non-Latin characters on AES-128 or RC4 files may fail | Low | Reported as a wrong password |
| The executable grows with `cryptography` (about 3.7 MB) | Low | Measure after building |
