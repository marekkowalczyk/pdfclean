# pdfclean

Batch PDF compression tool combining surgical image optimization (`pikepdf` + `Pillow`) with structural squeezing (`cpdf -squeeze`).

## Start/End

Every session begins with `/start` and ends with `/close`.

## What it does

- Accepts one or more PDF files or quoted glob patterns as arguments; `.` / `--all` / `-a` processes all `*.pdf` / `*.PDF` in the current directory
- Errors if called with no arguments
- Compresses each file in-place using `lib/pdfclean-optimize.py` (`pikepdf` + `Pillow`, optional `jpegtran`) chained with `cpdf -squeeze` (keeping whichever valid `%PDF-` output is smallest)
- Supports `--quality` / `-Q` presets: `lossless`, `high` (200 DPI, Q=80), `medium` (default, 150 DPI, Q=70), `low` (120 DPI, Q=60)
- Detects digitally signed PDFs (`/ByteRange` + `/Sig`) and skips them by default (warning on stderr, exit 0) unless `--force` is passed
- Only replaces the original if the compressed version is actually smaller
- Silent on success by default per `CONVENTIONS.md` Rule of Silence; `-v` / `--verbose` reports per-file size reduction (bytes and percentage); `-n` / `--dry-run` previews without modifying; `-q` / `--quiet` suppresses all non-error stdout
- Warns and skips duplicate filenames and non-PDF paths

## Structure

- `pdfclean` — bash 3.2-compatible CLI entrypoint, symlinked from `/usr/local/bin/pdfclean`
- `lib/pdfclean-optimize.py` — surgical image + structural optimizer (`pikepdf` + `Pillow` in project-local `.venv`)
- `lib/pdftools-globs.sh` — vendored shared glob/path expansion helper from `pdftools`
- `tests/pdfclean.bats` — bats CLI test suite (mock backends; run `make test` for current count)
- `tests/test_optimize.py` — Python unit tests using synthetic minimal PDFs (run `make test` for current count)

## Dependencies

- Python 3 + `pikepdf` + `Pillow` (local `.venv` via `make deps`)
- `cpdf` (optional, recommended — `brew install cpdf`)
- `jpegtran` (optional, for lossless JPEG Huffman optimization — `brew install jpeg-turbo`)
- `awk` (for percentage calculation)
- `stat` (macOS `stat -f%z` with Linux `stat --format="%s"` fallback)

## Design decisions

- **No Ghostscript (`gs`):** Benchmarked and rejected — `gs -sDEVICE=pdfwrite` mangled Polish OCR diacritics, stripped `cpdf` `/CPDF` markers (breaking `pdfrem`), wiped interactive AcroForm fields, and exited 0 with a blank 2.5 KB file on a CMYK edge case.
- **Surgical image editing:** `lib/pdfclean-optimize.py` modifies only `/Subtype /Image` XObjects, preserving content streams, OCR text, `pdfstamp`/`pdfrem` markers, fonts, bookmarks, and AcroForms byte-for-byte.
- **Monotonic presets & no-bloat guards:** Never replaces an image stream unless strictly smaller; when an image is not downsampled or color-collapsed, compares lossy output against lossless `jpegtran` so `high` never degrades or bloats relative to `lossless`.
- **Safe in-place swap & batched Python worker:** Multi-file runs stream files through a single `lib/pdfclean-optimize.py --batch` process (NUL-delimited over private FIFOs) to avoid per-file Python/library startup overhead while still swapping one file at a time. Temp files are created via `mktemp` in the same directory as the source (same filesystem → atomic `mv`), validated for `%PDF-` header, and swapped only if smaller. Permissions (`chmod`) and extended attributes (`xattr`) are preserved. All temp files and worker FIFOs are cleaned up via `trap` on `INT TERM EXIT`.
- No recursive directory walking by default (only via explicit `**` glob patterns).
- All errors and warnings go to stderr, prefixed with `pdfclean:`; exit code reflects any failures.

## Suite

`pdfclean` is part of the [pdftools](https://github.com/marekkowalczyk/pdftools) suite. Cross-tool CLI and Unix citizenship conventions are documented in [pdftools/CONVENTIONS.md](https://github.com/marekkowalczyk/pdftools/blob/master/CONVENTIONS.md). Design decisions here should stay consistent with those conventions.

## Key documents

- **dev/VISION.md** — where the project is headed, success criteria, architecture decisions.
- **dev/TODO.md** — milestones and tasks. Update as work is completed. All development is guided by this file.
- **dev/AAR.md** — after action reviews, continuous improvement log.
