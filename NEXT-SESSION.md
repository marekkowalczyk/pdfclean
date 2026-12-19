# Next Session

## Completed last session

- [x] ~~Suite review: Stage 2 squeezes the original when Stage 1 bloats, jpegtran reuses cached raw bytes, `.venv/bin/python3` fallback, optimizer `--batch` for multi-file runs, synced `lib/pdftools-globs.sh`~~
- [x] ~~Verified: `make test` 37/37 bats + 12/12 Python unit tests~~

## Immediate

- Push the unpushed correctness/perf commit and open a PR. Do not tag until `VERSION` is patch-bumped and `pdftools` `VERSIONS` is updated.

## Follow-ups

- Run follow-up workflow-PDF edge-case experiments ([MAN-1209](https://linear.app/mandarine/issue/MAN-1209/pdfclean-run-compression-and-edge-case-experiments-on-additional-real)) on additional real documents (color ScanSnap scans, macOS Quartz Print-to-PDF, `mdtopdf`, `pdfbates`/`pdfsecret`, e-Doręczenia/ePUAP PDFs).
- Consider M2 (`--analyze` / `--info`) built on `lib/pdfclean-optimize.py`'s existing placement/image walker.

## Current state

- GitHub release remains `v2.0.0`. Phase 1+2 live as a local feature commit until the PR lands.
- `make test`: 37/37 bats tests + 12/12 Python unit tests pass.
- `marekkowalczyk/pdfclean` is public.

## Process notes

- Run `make test` at session start before making changes.
- When adding PDF image-processing paths, cover `/Lab`, 16-bit, `/Decode`, `/Matte`, `/SMask`, `APP14`, owner encryption, and digital-signature invariants as unit tests upfront.
- Do not hardcode test counts in `CLAUDE.md`; run `make test` for current figures.
- When removing or changing flags/features, update `CLAUDE.md` and `README.md` in the same commit.
