# OCR engine decision for PDF to Word (Phase 1)

Status: Phase 1 evidence, written 2026-12-18; engine design and thresholds approved 2026-12-19. Sections 1 to 10 are the Phase 1 record; sections 11 to 16 hold the Phase 2 measurements. Measured on the calibration set only (synthetic pages plus a very small real phone-photo set). The held-out set was first used for section 13; the user's real test file has not been used.

Evidence labels: **synthetic-verified** means measured on generated pages. **real-field (n=3)** means measured on three real phone photos with transcripts written by Claude, not independently checked. **real-verified** is reserved for the user's real test file in Phase 3 and does not exist yet.

## 1. Candidates

Versions and licences were read from PyPI and GitHub on 2026-12-18.

| Candidate | Code licence | Model licence | Python 3.14, Windows x64 | Needs PyTorch | Coverage of the 26 target languages |
|---|---|---|---|---|---|
| Tesseract 5.5.4 (tesserocr 2.13.0 wheel bundles the engine) | Apache-2.0 / MIT | tessdata Apache-2.0 | yes, 24 MB wheel | no | all 26, plus vertical Chinese and Japanese models |
| RapidOCR 3.10.1 + onnxruntime 1.32.0 with PaddleOCR PP-OCRv5 ONNX models | Apache-2.0 / MIT | PP-OCRv5 published under Apache-2.0 on the PaddleOCR repository (model cards not individually checked) | yes | no | 19 of 26: not Bengali, Gujarati, Kannada, Malayalam, Punjabi, Odia, Hebrew |
| PaddleOCR 3.8.0 with its own PaddlePaddle runtime | Apache-2.0 | Apache-2.0 | no (PaddlePaddle has no cp314 Windows wheel; newest is cp313) | no | its models are reachable through RapidOCR instead |
| EasyOCR 1.7.2 | Apache-2.0 | Apache-2.0 (not individually checked) | yes via PyTorch 2.16.0 (265 MB wheel) | yes | 20 of 26 in this run (no Gujarati, Malayalam, Punjabi, Odia, Hebrew, Greek) |
| docTR 1.2.0 | Apache-2.0 | Apache-2.0 (not checked) | via PyTorch | yes | mostly Latin script; excluded on coverage, not measured |
| Surya 0.24.1 | Apache-2.0 | modified OpenRAIL-M: free only under USD 5M funding or revenue and not for use competing with the vendor | via PyTorch | yes | 90+ languages; excluded by the weights licence unless approved |

Exclusions are decisions for you to confirm at the gate: Surya (licence), docTR (coverage, not measured), PaddleOCR on its own runtime (no Python 3.14 wheel).

## 2. Windows platform facts (from PyPI wheel lists, not from running them)

| Package | win_amd64 | win_arm64 | win32 |
|---|---|---|---|
| onnxruntime 1.32.0 | yes | yes | no wheel seen |
| opencv-python-headless 5.1.0.95 | yes | yes | yes |
| tesserocr 2.13.0 (bundles Tesseract) | yes | no | no |
| numpy, Pillow, shapely | yes | yes | yes |
| pyclipper | yes | no | yes |

ARM64 and 32-bit: not verified by running anything. On the wheel lists, Tesseract through `tesserocr` is x64 only, so an ARM64 build would need a self-built Tesseract.

CPU instructions: Tesseract 5 checks the CPU at run time and uses AVX, AVX2, FMA or SSE4.1 only when present (from its source); no official statement that a CPU without AVX runs safely was found. onnxruntime: no official statement of a minimum instruction set for the Windows x64 wheel was found. Both are **not verified**; to verify, run the engines on a CPU without AVX or AVX2.

Windows 10: **not verified**. Needed: a Windows 10 x64 test machine, ideally a low-end one.

## 3. Bundle size (measured on this machine)

| Item | Size |
|---|---|
| Current DocuLoom exe | 64.7 MiB |
| onnxruntime (win_amd64 wheel) | 17.1 MB |
| opencv-python-headless (win_amd64 wheel) | 47.8 MB |
| tesserocr (wheel with Tesseract) | 24.1 MB |
| numpy, shapely, pyclipper, RapidOCR code | about 30 MB (numpy 25.6, shapely 3.7, pyclipper 0.2, rapidocr small) |
| Tesseract language models, 26 languages plus vertical and orientation, "best" | 316 MB |
| Tesseract language models, same set, "fast" | 70 MB |
| PP-OCRv5 mobile detection and recognition models (all listed languages) | about 110 MB |
| PP-OCRv5 server detection and recognition models (optional) | about 175 MB extra |
| EasyOCR plus PyTorch (development only; not shippable) | 1.3 GB virtual environment |

Everything bundled in the exe, as you decided: roughly 64.7 + 120 (libraries) + 70 (fast models) + 110 (PP-OCRv5 mobile) = about 365 MB with the fast Tesseract models, or about 610 MB with the best ones. Compression of the models inside the exe was not measured. Build time, startup time and antivirus or SmartScreen behaviour of the larger exe: **not measured**.

## 4. Measured results

### 4.1 What was measured, and its limits

- Corpus: 13 or 14 page categories for each of the 26 language variants, template 0 only (341 scans); plus 6 real phone photos with transcripts written by Claude. Held-out pages were not generated and not used.
- Engine measurement set: one typical scan per language (the table below) and all categories for six languages (en, hi, ar, zh-hans, ja, th), about 100 pages per engine. Most languages therefore have **n = 1**; treat single numbers as indicative, not as a result.
- Metrics: **CER** is the character error rate in reading order. **line-CER** matches each reference line to its closest output line and ignores order, so it measures recognition separately from reading order; it is unreliable when an engine splits or merges lines differently (for example Persian with Tesseract). **WER** is the word error rate for spaced scripts. Dashes and quotes are treated alike. A segmentation-based measure for Chinese, Japanese and Thai (the spec asks for one) is **not done yet**; it needs a word segmenter, which is a new dependency to approve.
- Pages are drawn with the Noto Sans family and degraded with my own seeded pipeline. Real scans look rougher than the "typical" pages, so synthetic accuracy is overstated; the real photos below show by how much. Same templates, fonts and degradation across languages also overstate it.
- No native speaker has reviewed any text. Test text is Wikipedia (CC BY-SA 4.0), used only for tests, never bundled; each file records its source pages.
- Evidence label for everything in this section: **synthetic-verified**, except 4.4 (**real-field, n = 6**).

### 4.2 Typical scan, one page per language (synthetic-verified)

| Language | Tesseract CER | Tesseract line-CER | Tesseract WER | RapidOCR CER | RapidOCR line-CER | RapidOCR WER | EasyOCR line-CER |
|---|---|---|---|---|---|---|---|
| en | 0.001 | 0.001 | 0.004 | 0.051 | 0.000 | 0.035 | 0.055 |
| hi | 0.008 | 0.008 | 0.041 | 0.132 | 0.034 | 0.228 | - |
| bn | 0.010 | 0.010 | 0.036 | not supported | not supported | not supported | 0.227 |
| ta | 0.056 | 0.056 | 0.490 | 0.097 | 0.018 | 0.234 | - |
| te | 0.019 | 0.019 | 0.134 | 0.019 | 0.019 | 0.101 | - |
| mr | 0.002 | 0.001 | 0.006 | 0.032 | 0.032 | 0.147 | - |
| gu | 0.003 | 0.002 | 0.014 | not supported | not supported | not supported | - |
| kn | 0.058 | 0.058 | 0.363 | not supported | not supported | not supported | - |
| ml | 0.099 | 0.100 | 0.438 | not supported | not supported | not supported | - |
| pa | 0.024 | 0.024 | 0.042 | not supported | not supported | not supported | - |
| or | 0.058 | 0.059 | 0.217 | not supported | not supported | not supported | - |
| es | 0.006 | 0.005 | 0.013 | 0.005 | 0.004 | 0.009 | 0.066 |
| fr | 0.001 | 0.000 | 0.002 | 0.001 | 0.000 | 0.002 | - |
| de | 0.008 | 0.008 | 0.047 | 0.076 | 0.003 | 0.099 | 0.105 |
| pt | 0.001 | 0.001 | 0.006 | 0.001 | 0.000 | 0.002 | - |
| ru | 0.015 | 0.015 | 0.029 | 0.004 | 0.004 | 0.022 | - |
| el | 0.008 | 0.008 | 0.043 | 0.077 | 0.005 | 0.123 | not supported |
| ar | 0.014 | 0.014 | 0.074 | 0.044 | 0.044 | 0.159 | 0.859 |
| fa | 0.079 | 0.341 | 0.147 | 0.171 | 0.172 | 0.542 | - |
| ur | 0.281 | 0.440 | 0.679 | 0.970 | 0.978 | 1.000 | - |
| he | 0.008 | 0.006 | 0.014 | not supported | not supported | not supported | - |
| zh-hans | 0.016 | 0.016 | - | 0.075 | 0.075 | - | - |
| zh-hant | 0.019 | 0.019 | - | 0.181 | 0.065 | - | - |
| ja | 0.016 | 0.016 | - | 0.016 | 0.011 | - | - |
| ko | 0.073 | 0.088 | 0.111 | 0.056 | 0.058 | 0.380 | - |
| th | 0.022 | 0.022 | - | 0.007 | 0.007 | - | - |

EasyOCR was stopped after six pages (model downloads and CPU time made it slow); its numbers are partial and it is clearly worse than the other two where measured (English 5.5%, German 10.5%, Arabic 86%, Bengali 23%). It also needs PyTorch (265 MB wheel, 1.3 GB environment) and has no Greek or Hebrew here, so it is not a candidate unless later numbers change that.

### 4.3 Page categories (six languages, medians; synthetic-verified)

| Category (6 languages: en, hi, ar, zh-hans, ja, th) | Tesseract median line-CER | RapidOCR median line-CER | Tesseract median CER | RapidOCR median CER |
|---|---|---|---|---|
| clean_scan | 0.028 (n=6) | 0.005 (n=6) | 0.021 (n=6) | 0.005 (n=6) |
| scan | 0.015 (n=6) | 0.022 (n=6) | 0.015 (n=6) | 0.047 (n=6) |
| poor_scan | 0.130 (n=6) | 0.040 (n=6) | 0.032 (n=6) | 0.136 (n=6) |
| rotated | 0.016 (n=6) | 0.023 (n=6) | 0.016 (n=6) | 0.141 (n=6) |
| low_resolution | 0.013 (n=6) | 0.029 (n=6) | 0.014 (n=6) | 0.117 (n=6) |
| mobile_good | 0.061 (n=6) | 0.028 (n=6) | 0.026 (n=6) | 0.203 (n=6) |
| mobile_bad | 0.722 (n=6) | 0.546 (n=6) | 0.689 (n=6) | 0.403 (n=6) |
| multi_column | 0.016 (n=6) | 0.021 (n=6) | 0.019 (n=6) | 0.729 (n=6) |
| tables | 0.188 (n=6) | 0.279 (n=6) | 0.058 (n=6) | 0.069 (n=6) |
| mixed_language | 0.013 (n=6) | 0.016 (n=6) | 0.013 (n=6) | 0.098 (n=6) |
| rich | 0.211 (n=6) | 0.244 (n=6) | 0.090 (n=6) | 0.028 (n=6) |
| rich_mobile | 0.939 (n=6) | 0.528 (n=6) | 0.748 (n=6) | 0.507 (n=6) |
| formulas | 0.067 (n=6) | 0.086 (n=6) | 0.063 (n=6) | 0.152 (n=6) |
| vertical | 0.041 (n=2) | not supported | 0.040 (n=2) | not supported |

Reading of the table:

- On clean and typical scans both engines are mostly at 1 to 3% in line-CER. Tesseract is better on Hindi, Arabic and Chinese; RapidOCR is better on English, Thai, Tamil and Russian (and on German in line-CER, where its sequence CER is hurt by reading order).
- RapidOCR is clearly better on poor scans (4.0% against 13.0%) and phone-style captures (mobile_good 2.8% against 6.1%, rich_mobile 53% against 94%).
- Both fail on `mobile_bad` (55% and 72%). Those pages are legible but tilted by several degrees with curved lines; no deskew or dewarp was applied here. The spec's preprocessing step is meant to fix this and was **not evaluated yet**.
- RapidOCR's sequence CER on multi-column pages (73%) against its line-CER (2%) is my reading-order heuristic failing, not recognition. Reading order and layout analysis need real work in Phase 2.
- Layout-rich pages (lists, nested bullets, a table, form fields) cost both engines about 21 to 24% in line-CER, mostly from bullet glyphs and cell and label fragments; table-structure accuracy and list recovery are **not measured yet**.
- Vertical text: only Tesseract (with its `*_vert` models) can read it; 4.1% median on two pages. RapidOCR with the horizontal PP-OCRv5 models was not run on vertical pages.
- Rotated pages are about 2% after Tesseract orientation detection (OSD) turned them upright. OSD was used for both engines.
- RapidOCR's Arabic-script model returns lines in visual order; converting to logical order brought Arabic from 88% to 4.4% error. A production wrapper must do that conversion. Urdu in the Nastaliq style is poor for both (28% Tesseract, 98% RapidOCR).
- Right-to-left text, digits and embedded English, as the spec requires, were scored only through these error rates; run-direction and paragraph-direction correctness in the Word output are **not measured yet** (no Word output exists yet).

### 4.4 Real phone photos (real-field, n = 6, transcripts by Claude, not independently checked)

These are real photos from Wikimedia Commons (CC BY-SA, author Solomon203): three public notices and three receipts, all in Traditional Chinese. Three are notices with flat text and three are receipts with item and price columns; this is not a broad sample.

| Image | Tesseract CER / recall | RapidOCR CER / recall |
|---|---|---|
| f44 library notice (pink paper) | 0.069 / 0.95 | 0.050 / 0.95 |
| f40 library notice (red paper) | 0.099 / 0.90 | 0.000 / 1.00 |
| f46 bank notice (glass reflection) | 0.296 / 0.88 | 0.194 / 0.96 |
| g09 7-Eleven transaction receipt | 0.234 / 0.80 | 0.199 / 0.96 |
| g12 7-Eleven payment slip | 0.372 / 0.65 | 0.463 / 0.93 |
| g07 itemised sales receipt (columns of items and prices) | 0.670 / 0.36 | 0.467 / 0.79 |

Real photos are far harder than the synthetic scans (20 to 67% against under 2% for the same engines). RapidOCR found more of the text (recall 0.79 to 0.96) and scored better on five of six; much of its remaining CER on the receipts is column order and extra text (logos, side text, barcodes' digits), which sequential CER punishes.

### 4.5 Speed and memory (this machine: 6 cores, 8 GB)

- Mean seconds per A4 page at 300 dpi: Tesseract 6.6 s (best models), RapidOCR 11.2 s. Tesseract fast models are about 2 times quicker (2.3 to 4.0 s against 4.8 to 7.9 s for best on en, hi, ar) with accuracy not compared yet.
- Peak working set for one A4 Hindi page: Tesseract 220 MB, RapidOCR 564 MB.
- Not measured: slower CPUs, 2-core or 4 GB configurations, concurrent conversions, large documents.

### 4.6 Problems found that the plan must handle

1. **Tesseract cannot start when its model folder has non-ASCII characters** (tested with Devanagari, Arabic and Chinese in the folder name: "Failed to init API"). RapidOCR works from the same folder. The 8.3 short-name workaround is not available on this drive. Required fix: copy or extract the Tesseract models to an ASCII-only folder (for example under C:\ProgramData or C:\Users\Public) before starting it. Not yet implemented or tested on other machines.
2. RapidOCR Arabic-script output is in visual order (see above).
3. RapidOCR's orientation-classifier model shipped for PP-OCRv5 fails with RapidOCR's default settings (input size mismatch); it was switched off in these runs. Orientation came from Tesseract OSD.
4. Reading order and column handling need a proper layout step.
5. Persian and Urdu are weak (Persian 8 to 17%, Urdu 28 to 98%); Malayalam 10%, Kannada 5.8%, Odia 5.8%, Tamil 5.6%, Korean 5.6 to 7.3% are above the 3% line proposed below.

## 5. Recommendation (provisional, for approval at the gate)

**Engine design: two engines behind one interface, with Tesseract as the default for every language and RapidOCR with PP-OCRv5 as a second engine for photo-quality pages in the 19 languages it covers.**

- Why Tesseract as the default: it is the only candidate covering all 26 languages including vertical text and orientation detection, it runs in a 24 MB wheel with no PyTorch, it uses the least memory, and it is the better engine on typical scans for Hindi, Arabic and Chinese.
- Why add RapidOCR: it was better on poor scans, phone-style pages and five of six real photos, and on English, Thai, Tamil and Russian typical scans.
- How the page is routed (not decided): by a quality check or by agreement between the engines. This must be evaluated on the held-out set in Phase 2; the current numbers (n = 1 per language) cannot choose a routing rule.
- Dropped as candidates, for you to confirm: EasyOCR (worse where measured, 1.3 GB, PyTorch), Surya (weights licence), docTR (coverage), PaddleOCR on its own runtime (no Python 3.14 wheel).
- Handwriting: a recognizer slot in the interface and region-level routing are designed in, per your decision; iteration 1 only detects handwritten regions and marks them "unsupported content". No detector was built or measured in Phase 1.

## 6. Proposed pass thresholds (for approval; one set for every language)

Proposed from the baselines above. Pages are scored in reading order (CER) and order-free (line-CER); the lower bar below applies to both once reading order is fixed.

| Metric | Proposed threshold | Baseline it comes from |
|---|---|---|
| Typical scan, CER | at most 3% | 19 of 26 languages are already at or under 3% with Tesseract on one page |
| Typical scan, WER (spaced scripts) | at most 10% | Tesseract 0.2 to 13.4% on the languages at or under 3% CER; Telugu (13.4%) would miss it |
| Poor scan, CER | at most 10% | Tesseract 13%, RapidOCR 4% line-CER |
| Phone-style capture (mobile_good), CER | at most 8% | 6.1% and 2.8% line-CER |
| Rotated (after orientation detection), CER | at most 3% | about 2% |
| Low resolution (150 and 100 dpi), CER | at most 5% | 1.3% and 2.9% |
| Mixed language, CER | at most 4% | 1.3% and 1.6% |
| Multi-column, reading-order accuracy | at least 95% | not measured; reading order needs work |
| Table cell text, CER | at most 5% | 5.8% and 6.9% sequence CER |
| Table structure, list recovery | to be proposed after first measurement | not measured |
| Heavily tilted phone photo (mobile_bad) | report only in iteration 1 | 55% and 72% without deskew; revisit after preprocessing |
| Real photos (field set) | report only | n = 6 |
| Low-confidence threshold | to be calibrated in Phase 2 | per-line confidence was not collected |

Languages that miss the 3% typical-scan line on current numbers and would need an improvement or a named exception: Tamil (5.6%), Kannada (5.8%), Odia (5.8%), Persian (7.9%), Korean (7.3%), Malayalam (9.9%) and Urdu (28%). These are single pages, so the list may change with more data.

## 7. Packaging options and sizes

Per-language model sizes (Tesseract best / fast, MB): English 15.4 / 4, Hindi 11.9, Bengali 11.0, Tamil 6.0, Telugu 9.1, Marathi 13.4, Gujarati 8.5, Kannada 10.2, Malayalam 12.5, Punjabi 11.9, Odia 8.1, Spanish 13.6, French 4.0, German 8.6, Portuguese 8.2, Russian 15.3, Greek 8.9, Arabic 12.6, Persian 3.3, Urdu 8.0, Hebrew 3.7, Chinese 13.1 each, Japanese 14.3, Korean 12.5, Thai 7.6, vertical models 13 to 14 each. The fast set for all 26 plus vertical and orientation totals 70 MB. PP-OCRv5 mobile recognition models are about 8 MB per script (Korean 13.5, Chinese 16.6); detection 4.8 MB.

| Option | Contents | Added size | Notes |
|---|---|---|---|
| A. Everything in the exe, fast models | libraries about 120 MB + Tesseract fast 70 MB + PP-OCRv5 mobile 110 MB | about 300 MB (exe about 365 MB) | your stated preference; accuracy of fast against best not yet compared |
| B. Everything in the exe, best models | as A but Tesseract best 316 MB | about 550 MB (exe about 610 MB) | highest accuracy for Tesseract; slower start |
| C. Core exe plus optional language packs | core with English, Hindi and the libraries | about 140 MB core, 4 to 16 MB per pack | needs a setup step or installer; without internet at setup only bundled languages work; not what you chose |

Download size equals the exe size. Compression of the models inside the exe, build time, start-up time and antivirus or SmartScreen behaviour of the larger exe: **not measured**. The exe is unsigned today; adding native DLLs and ONNX models may raise heuristic antivirus flags (not tested); code signing costs a certificate and was declined earlier.

## 8. Minimum configuration and operational defaults (proposals)

Measured: Tesseract peak 220 MB and RapidOCR peak 564 MB for one A4 page; 6.6 and 11.2 seconds per page on a 6-core machine. Nothing was run at a reduced configuration; the plan is to emulate it by limiting cores and memory and label the results "emulated".

- Minimum: 4 GB RAM, 2 cores, 2 GB free disk; test at that and at this machine's profile (8 GB, 6 cores).
- Defaults to confirm in Phase 2: render DPI 300 (configurable 150 to 400), per-page timeout 120 s, memory cap about 1.5 GB per page, maximum 2,000 pages and 500 MB per file, one conversion at a time; progress and cancel through the existing job dialog; resume state in a work folder next to the output, deleted on success, cancel and abandonment.

## 9. Formulas

None of the shortlisted engines reads formulas as LaTeX. The text around formulas is read at 6.7% (Tesseract) and 8.6% (RapidOCR) line-CER on the formula pages, including noise from the formula regions.

- Option 1 (recommended for iteration 1): detect formula regions, keep each as an image in the Word file, and flag it in the report as "formula kept as image". Honest accuracy: text outside formulas as above; formulas themselves are not recognised.
- Option 2: editable Word equations (OMML) from a formula-to-LaTeX model. Not evaluated: it needs a new model and package (for example an open LaTeX OCR model) and a download you have not approved. Do you want me to evaluate it in Phase 2?

## 10. New dependencies for approval

Runtime (all permissive; versions checked 2026-12-18): `onnxruntime` 1.32.0 (MIT), `rapidocr` 3.10.1 (Apache-2.0), `opencv-python-headless` 5.1.0.95 (Apache-2.0), `tesserocr` 2.13.0 (MIT; bundles Tesseract, Apache-2.0), `pyclipper` 1.4.0 (MIT), `shapely` 2.2.0 (BSD-3-Clause), `numpy` 2.5.5 (BSD-3-Clause), `python-docx` 1.2.0 (MIT), `pypdfium2` 5.15.2 (BSD-3-Clause and Apache-2.0; an alternative page renderer, to compare with the Ghostscript already bundled). Models: Tesseract language models (Apache-2.0), PP-OCRv5 ONNX models from modelscope.cn (their licence is stated as Apache-2.0 on the PaddleOCR repository; each model card was not checked). Test and development only: `fontTools`, `pytest`, EasyOCR with PyTorch (not shipped), Noto fonts (SIL OFL 1.1).

Not yet measured and needed before sign-off: Ghostscript against pypdfium2 as the page renderer; preprocessing (orientation, deskew, denoise, contrast) gains; a Chinese, Japanese and Thai segmentation-based measure; Word output checks with real Word and LibreOffice; non-ASCII, long, network and locked-file paths for the whole feature (Tesseract's non-ASCII failure is the first finding); Windows 10; CPUs without AVX.

## 11. Phase 2: English and Hindi (2026-12-19)

Choices made after Phase 1: the listed packages are approved, including MPL-2.0 `certifi` and `tqdm` (pulled in by RapidOCR); formulas are to be kept as images and a formula-to-LaTeX model also evaluated; no page or size cap, a warning only; 300 s page timeout; fast or best Tesseract models to be decided after the Tier 1 measurement. Correction to section 10: `pypdfium2` was already bundled (pdfplumber uses it) and is what renders pages for recognition.

Measured with the app's own conversion (PDF in, .docx out), Tesseract best models, language given by the user, 3 synthetic pages per row, **calibration set only**. These are not held-out results and pass nothing yet. Character error rate (CER) and word error rate (WER):

| Category | English CER | English WER | Hindi CER | Hindi WER | Threshold (CER) |
|---|---|---|---|---|---|
| scan (typical) | 0.2% | 0.6% | 1.0% | 3.4% | 3% (WER 10%) |
| clean_scan | 0.1% | 0.6% | 1.3% | 3.8% | none set |
| poor_scan | 0.3% | 1.5% | 2.3% | 5.1% | 10% |
| rotated | 0.2% | 0.8% | 1.6% | 3.8% | 3% |
| low_resolution | 0.1% | 0.7% | 4.6% | 8.9% | 5% |
| mixed_language | 0.3% | 1.1% | 0.9% | 2.5% | 4% |
| **mobile_good** | **9.9%** | 17.7% | **9.5%** | 13.0% | **8% (missed)** |
| multi_column | 0.2% | 1.3% | 1.3% | 3.6% | reading order 95% (not measured as such) |
| tables (cell CER) | 0.3% | | 4.3% | | 5% |
| rich (cell CER) | 0.6% | | 4.7% | | 5% |
| formulas | 4.3% | 9.8% | 4.5% | 9.0% | none set |
| mobile_bad | 24.0% | 43.8% | 20.7% | 34.9% | report only |
| rich_mobile | 13.9% | 26.8% | 67.9% | 86.4% | report only |

Photo clean-up (find the sheet against its background, flatten it, black and white by local contrast) is applied only when a sheet outline is found. Against the same pages without it: `mobile_bad` 68% to 24% (English) and 39% to 21% (Hindi); English `rich_mobile` 43% to 14%; Hindi `rich_mobile` did not improve. The outline was found on 1 of 6 `mobile_good` pages, so those did not change.

Time per page was 5 to 22 s on the development machine with two conversions running side by side.

Not done at that point (RapidOCR is covered in section 12): formulas kept as images; the formula model comparison; forcing recognition on chosen pages; the full result report; resume; the large-file warning; detection of handwriting; headers, footers and columns in the Word layout; bold and italic on scanned pages; held-out evaluation; Word and LibreOffice rendering check; packaged exe test; real samples.

## 12. Phase 2: RapidOCR as second reader (2026-12-19)

**Rule, chosen on calibration and approved:** a whole page whose Tesseract confidence (mean over lines, weighted by length) is below 90 of 100 is also read by RapidOCR (PP-OCRv5 mobile detection, English or Devanagari recognition). Its text is used when it has at least 90% as many characters as Tesseract's. Tesseract's reading order and paragraphs are kept, table cells and pictures stay with Tesseract, and each line's confidence is the lower of the two readers', so low-confidence flags do not become more optimistic. English and Hindi only.

**Settings that mattered:** the detection box growth (`unclip_ratio`) is 0.8 in place of RapidOCR's 1.6. At 1.6 the boxes on slightly slanted or curved lines took in part of the next line and recognition returned nothing for most of them, so the RapidOCR figures in sections 4 and 5 understate it. RapidOCR's own order of lines was replaced because it failed on two-column pages.

**The first cut-off was wrong.** 85 was chosen from a test on the image files. The app redraws each page at 300 DPI before reading it, which moves the confidence by a few points, and at 85 the phone pages did not change. All figures below are from the app's own rendering.

Character error rate, 3 synthetic pages per cell, **calibration set only**:

| Category | English, Tesseract | English, with rule | Hindi, Tesseract | Hindi, with rule |
|---|---|---|---|---|
| clean_scan | 0.1% | 0.1% | 1.3% | 1.7% |
| scan | 0.2% | 0.2% | 1.0% | 1.4% |
| poor_scan | 0.3% | 0.3% | 2.3% | 2.9% |
| rotated | 0.2% | 0.2% | 1.6% | 2.0% |
| low_resolution | 0.1% | 0.1% | 4.6% | 4.9% |
| mobile_good | 9.9% | 0.1% | 9.5% | 2.5% |
| mobile_bad | 24.0% | 24.0% | 20.7% | 20.7% |
| multi_column | 0.2% | 0.2% | 1.3% | 1.8% |
| tables | 0.2% | 0.2% | 1.6% | 1.7% |
| mixed_language | 0.3% | 0.3% | 0.9% | 1.3% |
| formulas | 4.3% | 4.3% | 4.5% | 5.6% |
| rich | 1.7% | 1.7% | 4.1% | 2.6% |
| rich_mobile | 13.9% | 13.9% | 67.9% | 62.2% |

RapidOCR ran on 2 of 39 English and 24 of 39 Hindi pages and added about 10 to 20 s to each of them on the development machine. No page's error rose by more than 2 points. It does not help the badly taken photos (`mobile_bad`, and `rich_mobile`).

The cut-off and the other settings were tuned on these same pages, so the figures are optimistic until the held-out run. Not done: held-out pages, other languages, the packaged exe, and the download step of `fetch-ocr-models.ps1` for the three RapidOCR models (they were copied from the Phase 1 copies, and the script checks their hashes).

## 13. Held-out run, English and Hindi (2026-12-20)

78 synthetic pages (templates 3 to 5, three per category and language), made from the source articles kept back from calibration, converted with the app's own `pdf_to_docx` with the language given. No setting was changed before or after. **synthetic-verified, held-out.** Same generator, fonts and degradation as the calibration pages, so it shows that the settings carry over to new text and new random damage, not to real scans.

| Category | English CER | worst page | WER | Hindi CER | worst page | WER | Limit |
|---|---|---|---|---|---|---|---|
| clean_scan | 0.2% | 0.4% | 0.7% | 1.3% | 2.1% | 3.8% | none set |
| formulas | 5.1% | 7.1% | 11.5% | 6.8% | 7.1% | 16.5% | none set |
| low_resolution | 0.3% | 0.4% | 0.8% | 3.6% | 7.2% | 12.2% | 5% |
| mixed_language | 0.3% | 0.4% | 1.4% | 1.8% | 2.2% | 6.8% | 4% |
| mobile_bad | 17.6% | 25.2% | 30.7% | 23.1% | 35.5% | 36.3% | report only |
| mobile_good | 0.4% | 0.8% | 1.3% | 12.8% | 23.4% | 20.5% | 8% |
| multi_column | 0.9% | 1.8% | 2.5% | 9.7% | 25.6% | 13.9% | none set |
| poor_scan | 0.5% | 0.5% | 1.5% | 8.2% | 21.2% | 15.1% | 10% |
| rich | 1.9% (cells 0.3%) | 2.3% | 4.2% | 3.2% (cells 4.0%) | 3.7% | 9.9% | cells 5% |
| rich_mobile | 19.3% (cells 100.0%) | 25.8% | 39.0% | 28.6% (cells 100.0%) | 37.6% | 47.2% | none set |
| rotated | 0.3% | 0.4% | 0.9% | 1.3% | 2.3% | 4.1% | 3% |
| scan | 0.2% | 0.3% | 0.7% | 1.5% | 2.3% | 5.9% | CER 3%, WER 10% |
| tables | 0.3% (cells 0.7%) | 0.7% | 1.1% | 1.5% (cells 1.4%) | 2.5% | 4.7% | cells 5% |

**Against the limits:** English is within every limit set. Hindi is within all but one: **moderate phone photos 12.8% (limit 8%)**, against 2.5% on calibration. Single Hindi pages above their category's limit: low resolution 7.2%, poor scan 21.2%.

**RapidOCR:** ran on 6 English and 29 Hindi pages. Mean CER over all pages, Tesseract alone against the app: English 4.4% to 3.6%, Hindi 9.1% to 8.0%. It rescued Hindi poor scans (33.2% to 8.2%). It made 3 Hindi pages worse by more than 2 points, which did not happen on calibration: one moderate phone photo (1.7% to 12.3%, the reason the Hindi phone limit is missed; Tesseract alone would give 8.7%, also above it), one low-resolution page (3.6% to 7.2%) and one formula page (4.4% to 6.9%).

**Tables:** every cell of the ruled tables was found on scanned pages. On badly taken photos (`rich_mobile`) no table was found (0 of 60 cells in English, 0 of 51 in Hindi), so their table text comes out as ordinary lines or is lost.

**Automatic language:** the script check chose the given models on all Hindi pages and on 35 of 39 English pages. On the other 4 it chose Hindi and English together; rerun that way their CER was 0.7% (given 0.3%), 0.6% (0.1%), 3.7% (25.2%) and 26.3% (19.9%).

**This set has now been seen.** Any setting changed because of these figures must be chosen on calibration pages and checked on new held-out pages.

Not measured: reading-order accuracy and list recovery as separate metrics, visual similarity, the packaged exe, Word or LibreOffice rendering, real documents.

## 14. Line straightening (2026-12-20)

**Cause of the Hindi phone-photo miss:** on wavy, tilted lines Tesseract splits a line into pieces and drops or misplaces the end. Perspective and paper curl are not removed by levelling the page, and the sheet outline is rarely found when the photo is cropped close to the paper.

**Step added (approved), for every page read with recognition, after turning and levelling:** the page is compared strip by strip to find how far the text lines drop from left to right, in five horizontal bands, and each column of pixels is moved back. A page whose lines are already straight is left unchanged. It was designed and tuned on 30 Hindi and 12 English practice photos from the calibration text pool (Hindi CER 4.6% to 1.6%, worst page 19.4% to 3.2%) and checked on all 78 calibration pages (no category mean got worse).

**Fresh held-out pages** (templates 6 to 8, and 42 new phone photos from the held-out text pool, **synthetic-verified, held-out**):

| Phone photos | Pages | Before | With straightening | Without RapidOCR |
|---|---|---|---|---|
| Hindi mean / worst CER | 30 | 4.2% / 23.1% | 2.9% / 14.8% | 1.4% / 4.2% |
| English mean / worst CER | 12 | 3.8% / 35.4% | 0.3% / 1.7% | 0.3% / 1.7% |

The moderate phone-photo limit (8%) is met on the mean in both languages. With RapidOCR 3 of the 30 Hindi photos are still above 8%; without it none are.

**All page types, 3 pages each:** within every limit set except **low resolution: English 11.5%, Hindi 10.3% (limit 5%)**. Two of the three fresh pages are 100 DPI (the third is 150). The 100 DPI pages fail with and without straightening (up to 34% English, 15% Hindi), so this is a weakness at 100 DPI that the earlier sets, with one 100 DPI page in three, showed less of.

**RapidOCR on these 120 pages:** Hindi mean CER 4.4% with it, 3.5% without it; it made 7 Hindi pages worse by more than 2 points and 1 better. English 2.4% with it, 3.1% without it; 1 page better (a 100 DPI page, 69% to 34%) and 1 worse.

**Decision (2026-12-20):** RapidOCR reads English pages only. Hindi is read by Tesseract alone, which is what the "without RapidOCR" figures above measure. The Devanagari recognition model is no longer fetched or bundled.

## 15. Low-resolution scans (2026-12-20)

**Cause:** the app redrew every page at 300 DPI before reading it, so a 100 DPI scan was enlarged three times by the PDF renderer, and Tesseract read it badly.

**Change (approved):** where a page is mostly one picture of under 130 DPI, the picture's own dots are taken and enlarged to 200 DPI with a Lanczos filter and light sharpening (radius 2, 80%). Scans of 130 DPI and above are read as before. Chosen on 30 practice pages at 100 DPI from the calibration text pool (Hindi 17.9% to 4.0%, English 16.0% to 0.4%). Pictures cut out of such a page come from the sharpened enlargement.

**Fresh held-out pages at 100 DPI only**, 15 per language, through the app (**synthetic-verified, held-out**):

| Language | Before: mean / worst CER | Now: mean / worst CER | Pages over 5% now |
|---|---|---|---|
| English | 32.7% / 71.1% | 0.4% / 0.7% | 0 of 15 |
| Hindi | 32.0% / 53.7% | 7.6% / 20.8% | 9 of 15 |

**The low-resolution limit (5%) is met for English and missed for Hindi at 100 DPI.** Not measured: scans under 100 DPI, or between 100 and 150 DPI.

### 15.1 Hindi read again with the Hindi model alone (2026-12-20)

**Change (approved):** on a page enlarged from a scan under 130 DPI, read as Hindi and English, where fewer than 20% of the letters read are English, the page is read again with the Hindi model alone. Among nine preparations and readers tried on 30 practice pages (Hindi model alone, English first, median and non-local-means denoising, thinner strokes, black and white, darker midtones, RapidOCR Devanagari) only this one cut the errors by much (4.5% to 2.3%). Practice pages of Hindi text had 0.5% to 13% English letters, mixed Hindi-English pages 26% to 49%.

**Fresh held-out pages at 100 DPI**, through the app (**synthetic-verified, held-out**):

| Pages | Before: mean / worst CER | Now: mean / worst CER | Over 5% now |
|---|---|---|---|
| Hindi text, 30 | 7.6% / 20.0% | 4.4% / 14.0% | 10 of 30 |
| Hindi with English, 15 | 6.6% / 14.9% | 6.6% / 14.9% (unchanged by design) | 6 of 15 |

The low-resolution limit (5%) is now met on the mean for Hindi text. Mixed Hindi-English pages at 100 DPI are at 6.6%. Whether the same second reading helps Hindi scans of 130 DPI and above is not measured.

## 16. Formulas kept as pictures (2026-12-20)

**Change (approved):** on each page read with recognition, `layout_cdla.onnx` (RapidLayout v1.2.0, 7.4 MB, published as Apache-2.0; trained on Chinese documents; the licence of its training pages is not checked) marks formula areas with a score above 0.5. Each area is widened to the whole of any ink it cuts, left out of the text reading, and put into the Word file as a picture at its place, and the note says "Formulas kept as pictures on page N". Areas that cross a ruled table are ignored. Born-digital pages are not affected.

**Choice of detector** (40 practice pages with 189 formulas, calibration text): the model covered 166 formulas, touched 4 text blocks and marked a false area on 1 of 72 other pages. A rule using low reading confidence and indentation covered 60, touched 12 and marked 12 other pages.

**Fresh held-out pages**, 20 per language, through the app (**synthetic-verified, held-out**):

| | English | Hindi |
|---|---|---|
| Formulas covered by a picture | 71 of 85 | 81 of 90 |
| Text blocks partly taken into a picture | 3 of 130 | 4 of 134 |
| Mean CER of the text, before and now | 4.8% to 3.0% | 5.3% to 3.4% |
| Worst page CER now | 19.1% | 25.9% |

No area was marked on 72 pages of other types.

**Weakness:** the 6 pages that got worse than before each had a text block partly taken into a picture, so that text is no longer editable. On the worst one the model marked the left half of a paragraph and the widening took in the full width. Formulas that are not found still come out as garbled text.

**Still open:** the formula-to-LaTeX model you asked to compare (a download, to be approved).

### 16.1 Ordinary text released from formula areas (2026-12-20)

**Change (approved):** each marked area is read by Tesseract; lines read with a confidence of 80 or more that hold 4 or more words are taken out of the area and stay text, and what is left is kept as a picture where its ink is nearly a line tall or taller. On 80 practice pages this cut text blocks touched from 9 to 2 with no formula lost (434 of 491 covered either way).

**New held-out formula pages**, 20 per language (**synthetic-verified, held-out**):

| | Formulas covered | Text blocks touched | Mean CER | Worst page CER |
|---|---|---|---|---|
| English, no formula handling | - | - | 5.8% | 11.6% |
| English, before this change | 76 of 87 | 9 of 131 | 7.6% | 40.2% |
| English, now | 76 of 87 | 0 of 131 | 0.6% | 1.8% |
| Hindi, no formula handling | - | - | 5.5% | 10.0% |
| Hindi, before this change | 88 of 93 | 2 of 135 | 4.1% | 30.6% |
| Hindi, now | 88 of 93 | 1 of 135 | 1.7% | 7.7% |

## 17. Packaged exe (2026-12-20, Windows 11, development machine)

- `build.ps1` succeeded. Size 264.7 MiB (previous build 64.7 MiB), with English, Hindi and the other Tier 1 "best" models, the RapidOCR English models and the layout model. The bundled v6 models of the `rapidocr` package are left out.
- Start to window: 24 s on the very first start, then 11 to 12 s (previous exe 6 to 8 s).
- A windowed test program built from the same spec (same files and exclusions, other entry script) gave output identical to a run from source on five pages covering phone photos (with the second reader), formulas, a 100 DPI scan and Automatic language, and again on three of them with the temporary folder named in Hindi. No model copies were left behind.
- The real exe: started, added a PDF and offered Word output with the Language and "Scan every page" controls. Pressing Convert through Windows UI Automation converted a Hindi formula page in 20 s: the text and the 4 formula pictures matched a run from source.

Not verified: Windows 10, a machine without Python or these libraries, antivirus or SmartScreen behaviour, a CPU without AVX.

## 18. Full check of the current version (2026-12-20)

**Test suite:** 543 passed, 0 failed (15 minutes).

**220 fresh held-out pages**, every page type measured so far, converted with the app, language given (**synthetic-verified, held-out**). CER is the mean over the pages:

| Pages | English | Hindi | Limit |
|---|---|---|---|
| Typical scan (3) | 0.0% | 1.1% (WER 3.3%) | 3%, WER 10% |
| Poor scan (3) | 0.2% | 1.4% | 10% |
| Rotated (3) | 0.1% | 1.2% | 3% |
| Low resolution, 150 and 100 DPI (3) | 0.3% | 1.6% | 5% |
| Mixed language (3) | 0.2% | 1.6% | 4% |
| Moderate phone photo (12 and 30) | 0.2% | 1.2% | 8% |
| 100 DPI text (15 and 30) | 0.5% | 3.7% (worst 14.2%) | 5% |
| 100 DPI Hindi with English (15) | - | 3.9% | 5% |
| Ruled tables, cell CER (3) | 0.9% | 2.1% | 5% |
| Pages with lists and tables, cell CER (3) | 0.5% | 1.4% | 5% |
| Formula pages (20) | 0.6% | 1.3% | none set |
| Bad phone photo (3) | 11.4% | 26.1% | report only |
| Bad phone photo with tables (3) | 9.2% (cells found 24 of 57) | 50.0% (cells found 14 of 58) | report only |

Every limit set was met with the language given. Reading-order accuracy is not measured as such (multi-column CER: English 0.3%, Hindi 0.9%). Formulas: 190 of 207 kept as pictures, 1 of 302 text blocks touched, no false area on 174 pages without formulas.

**Failure on the default "Automatic" language:** 8 of 45 Hindi 100 DPI pages were read as English and came out 47% to 84% wrong. Tesseract's script detector calls them Latin with a confidence above the 5.0 at which it is trusted (5.1 to 16). The 200 DPI enlargement of section 15 raised that confidence: on the earlier 300 DPI rendering 6 of the 8 were below 5.0, which falls back to Hindi and English. Section 15 was measured with the language given, so this was not seen. The exe built in section 17 has the same fault. **Not fixed.**

**Low-confidence flag:** of the 11 pages over 10% wrong (language given), 2 were flagged at the placeholder cut-off of 70; 5 pages under 3% wrong were flagged. The flag is not yet useful.

## 19. Fix for the Automatic language fault (2026-12-20)

With no language given, a page read as English with a confidence below 65 is read again as Hindi and English, and the reading with the higher confidence is kept. The confidence covers the page's text and table cells.

**Choosing 65:** on practice pages read as English, 54 English pages scored 73.4 to 95.8 and 129 Hindi pages scored 20.3 to 56.9.

**Check through the app on Automatic (105 pages):**

| Pages | Hindi CER | English CER |
|---|---|---|
| 100 DPI text, fresh (30 and 30) | 3.6% (worst 17.8%) | 0.9% |
| Pages with lists and tables at 100 DPI, fresh (8 and 8) | 2.1%, cells 5.4% | 1.6%, cells 7.6% (worst 31.7%) |
| Moderate phone photos, fresh (10 and 10) | 1.5% | 0.2% |
| The 8 pages that failed in section 18 | up to 14.2% (before: 47% to 84%) | - |

Every Hindi page over 5% scored the same as with the language given. The second reading ran on 9 pages: the 8 that failed before and 1 fresh page. No Hindi page was left on the English model alone. The lowest English page scored 67.4, 2.4 above the cut-off; a page below it is read twice and keeps the better reading.

The affected tests pass (133). The full suite was not run again. The exe was rebuilt and starts; a conversion was not repeated in it.
