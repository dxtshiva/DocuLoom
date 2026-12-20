# Third-party notices

| Component | Use | Licence |
|---|---|---|
| [Tabler Icons](https://github.com/tabler/tabler-icons) | File-type icons in `assets/icons` | MIT, see `assets/icons/LICENSE` |
| [Inter](https://github.com/rsms/inter) | Interface font in `assets/fonts` | SIL Open Font Licence 1.1, see `assets/fonts/LICENSE.txt` |
| [Ghostscript 10.08.1](https://ghostscript.com) | Font trimming, repair, previews, and conversion; the official, unmodified `gswin64c.exe` and `gsdll64.dll` are included in the executable | AGPL-3.0, see `ghostscript/COPYING` in the bundle. Source: [ghostpdl 10.08.1](https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/tag/gs10081) |
| [PySide6 / Qt](https://www.qt.io/qt-for-python) | Window toolkit | LGPL-3.0 |
| [pypdf](https://github.com/py-pdf/pypdf) | PDF reading, merging, and encryption | BSD-3-Clause |
| [cryptography](https://github.com/pyca/cryptography), which includes OpenSSL | AES encryption and decryption | Apache-2.0 or BSD-3-Clause; OpenSSL Apache-2.0 |
| [cffi](https://github.com/python-cffi/cffi) and [pycparser](https://github.com/eliben/pycparser) | Required by cryptography | MIT-0 and BSD-3-Clause |
| [pdfplumber](https://github.com/jsvine/pdfplumber) and [pdfminer.six](https://github.com/pdfminer/pdfminer.six) | Reading text and tables for PDF to Word | MIT |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2), which includes PDFium | Drawing pages and cutting out pictures for PDF to Word | Apache-2.0 or BSD-3-Clause |
| [python-docx](https://github.com/python-openxml/python-docx) and [lxml](https://github.com/lxml/lxml) | Writing Word files | MIT and BSD-3-Clause |
| [typing_extensions](https://github.com/python/typing_extensions) | Required by python-docx | PSF-2.0 |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) through [tesserocr](https://github.com/sirfz/tesserocr), with the image libraries in its wheel | Reading scanned pages | Apache-2.0 and MIT |
| [tessdata_best 4.1.0](https://github.com/tesseract-ocr/tessdata_best) | Language models in `ocr/tessdata` | Apache-2.0 |
| [OpenCV](https://github.com/opencv/opencv-python) (headless) and [NumPy](https://numpy.org) | Levelling scanned pages and finding ruled tables; the FFmpeg library of the OpenCV wheel is left out | Apache-2.0; BSD-3-Clause |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) with [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) PP-OCRv5 models in `ocr/rapid` | Reading scanned pages | Apache-2.0 |
| Layout model `layout_cdla.onnx` from [RapidLayout](https://github.com/RapidAI/RapidLayout) in `ocr/layout` | Finding formulas on scanned pages | Apache-2.0 as published |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime), with [FlatBuffers](https://github.com/google/flatbuffers) and [protobuf](https://github.com/protocolbuffers/protobuf) | Running the RapidOCR and layout models | MIT; Apache-2.0; BSD-3-Clause |
| [Shapely](https://github.com/shapely/shapely) with GEOS, and [pyclipper](https://github.com/fonttools/pyclipper) with Clipper | Required by RapidOCR | BSD-3-Clause and LGPL-2.1; MIT and BSL-1.0 |
| [OmegaConf](https://github.com/omry/omegaconf), [PyYAML](https://github.com/yaml/pyyaml), [colorlog](https://github.com/borntyping/python-colorlog), [six](https://github.com/benjaminp/six) | Required by RapidOCR | BSD-3-Clause; MIT; MIT; MIT |
| [Requests](https://github.com/psf/requests), [urllib3](https://github.com/urllib3/urllib3), [idna](https://github.com/kjd/idna) | Required by RapidOCR; DocuLoom downloads nothing with them | Apache-2.0; MIT; BSD-3-Clause |
| [certifi](https://github.com/certifi/python-certifi) and [tqdm](https://github.com/tqdm/tqdm), unmodified | Required by RapidOCR | MPL-2.0; MPL-2.0 and MIT |
| [Pillow](https://github.com/python-pillow/Pillow) | Image conversion | MIT-CMU |
| [pywin32](https://github.com/mhammond/pywin32) | Microsoft Office automation | PSF-2.0 |
