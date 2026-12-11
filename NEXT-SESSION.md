# Next Session

## Completed last session

- [x] ~~Shipped `pdfclean v2.0.0`: surgical `lib/pdfclean-optimize.py` (`pikepdf` + `Pillow` + optional `jpegtran`) chained with `cpdf -squeeze`, `--quality`, `-v`/`--verbose`, `--force` + active digital-signature guard, `-V` alias, and synced `lib/pdftools-globs.sh`~~
- [x] ~~Hardened image filter guards (`/Lab`, 16-bit, `/Decode`, `/Matte`, `APP14`, owner encryption, `/SMask` budget) with unit tests~~
- [x] ~~Tagged `v2.0.0`, pinned in `pdftools` `VERSIONS`, and verified `.venv` (`pikepdf` + `Pillow`), `cpdf`, and `jpegtran` on macOS via `pdftools doctor`~~

## Immediate

- Decide whether to make `marekkowalczyk/pdfclean` public on GitHub (`gh repo edit marekkowalczyk/pdfclean --visibility public`) — currently private.

## Follow-ups

- Run follow-up workflow-PDF edge-case experiments ([MAN-1209](https://linear.app/mandarine/issue/MAN-1209/pdfclean-run-compression-and-edge-case-experiments-on-additional-real)) on additional real documents (color ScanSnap scans, macOS Quartz Print-to-PDF, `mdtopdf`, `pdfbates`/`pdfsecret`, e-Doręczenia/ePUAP PDFs).
- Consider M2 (`--analyze` / `--info`) built on `lib/pdfclean-optimize.py`'s existing placement/image walker.

## Current state

- Release: `v2.0.0` (pinned in `pdftools v1.1.3`).
- `make test`: 35/35 bats tests + 11/11 Python unit tests pass.

## Process notes

- Run `make test` at session start before making changes.
- When adding PDF image-processing paths, cover `/Lab`, 16-bit, `/Decode`, `/Matte`, `/SMask`, `APP14`, owner encryption, and digital-signature invariants as unit tests upfront.
- Do not hardcode test counts in `CLAUDE.md`; run `make test` for current figures.
- When removing or changing flags/features, update `CLAUDE.md` and `README.md` in the same commit.
