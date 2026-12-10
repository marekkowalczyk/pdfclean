# Next Session

## Completed last session

- Ran TRIZ analysis and cross-corpus benchmark (`gs`, `qpdf`, `cpdf`, `pikepdf`+`Pillow`, `jpegtran`, Go `image/jpeg`/`imgcrush`) against a real ScanSnap PDF (with PDF Expert Medium baseline) + 6 public PDF archetypes
- Disqualified Ghostscript after observing 4 safety failures (Polish OCR diacritics corrupted, `pdfrem` `/CPDF` markers stripped, AcroForms wiped, silent exit-0 corruption on CMYK)
- Implemented `pdfclean` v2.0.0: surgical `lib/pdfclean-optimize.py` (`pikepdf` + `Pillow` + optional `jpegtran`) chained with `cpdf -squeeze`, `--quality lossless|high|medium|low` (default `medium`: 150 DPI Q=70), `--force` + active digital signature guard, Rule of Silence (`-v`/`--verbose`), `%PDF-` output validation, and `Makefile` `.venv` setup
- Verified on the ScanSnap PDF (`2.14 MB` → `1.41 MB`, −34.2% vs PDF Expert's −19.8%, 0 OCR diff, `pdfrem` intact) and expanded test suite to 33 `bats` tests + 7 Python unit tests

## Carried over

- Run `make deps` on macOS once disk space is cleared so `.venv` (`pikepdf` + `Pillow`, ~60 MB) is installed locally; optionally `brew install jpeg-turbo` for lossless `jpegtran`
- Run follow-up workflow-PDF edge-case experiments ([MAN-1209](https://linear.app/mandarine/issue/MAN-1209/pdfclean-run-compression-and-edge-case-experiments-on-additional-real)) on additional real documents (color ScanSnap scans, macOS Quartz Print-to-PDF, `mdtopdf`, `pdfbates`/`pdfsecret`, e-Doręczenia/ePUAP PDFs)
- Consider M2 (`--analyze` / `--info`) built on `lib/pdfclean-optimize.py`'s existing placement/image walker
- Tag and publish v2.0.0 + update `pdftools` `VERSIONS` pin when ready

## Start-of-session checklist

Run `make test` (`bats tests/pdfclean.bats` + Python unit tests) first before making changes.
