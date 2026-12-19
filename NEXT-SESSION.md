# Next Session

## Completed last session

- [x] ~~Merged PR #5: digitally signed skips exit 0; multi-file runs stream through one Python `--batch` worker~~
- [x] ~~Released `v2.0.2` and pinned it in `pdftools` `v1.1.6`~~
- [x] ~~Verified: `make test` 41/41 bats + 15/15 Python unit tests~~
- [x] ~~Re-close: `master` matches origin and `v2.0.2` remains the pinned release~~

## Immediate

- No `pdfclean` work is blocking suite Phase 3A. Phase 3B lists `--target-mb`, `--linearize`, `--max-dpi` / `--jpeg-quality`, and `--analyze`/`--info`.

## Follow-ups

- Run follow-up workflow-PDF edge-case experiments ([MAN-1209](https://linear.app/mandarine/issue/MAN-1209/pdfclean-run-compression-and-edge-case-experiments-on-additional-real)) on additional real documents (color ScanSnap scans, macOS Quartz Print-to-PDF, `mdtopdf`, `pdfbates`/`pdfsecret`, e-Doręczenia/ePUAP PDFs).
- Consider M2 (`--analyze` / `--info`) built on `lib/pdfclean-optimize.py`'s existing placement/image walker.

## Current state

- GitHub Release is `v2.0.2`, pinned in `pdftools` `v1.1.6`.
- `make test`: 41/41 bats tests + 15/15 Python unit tests pass.
- `marekkowalczyk/pdfclean` is public.

## Process notes

- Run `make test` at session start before making changes.
- When adding PDF image-processing paths, cover `/Lab`, 16-bit, `/Decode`, `/Matte`, `/SMask`, `APP14`, owner encryption, and digital-signature invariants as unit tests upfront.
- Do not hardcode test counts in `CLAUDE.md`; run `make test` for current figures.
- When removing or changing flags/features, update `CLAUDE.md` and `README.md` in the same commit.
- If a PR lands on `master` after the last tag, patch-bump `VERSION` and pin the new tag in `pdftools` before starting the next suite phase.
