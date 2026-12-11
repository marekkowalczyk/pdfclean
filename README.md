# pdfclean

Batch PDF compression tool. Compresses PDF files in-place using surgical image optimization (`pikepdf` + `Pillow`) and structural squeezing (`cpdf -squeeze`), keeping the original if no size reduction is achieved.

Preserves OCR text layers, fonts, `pdfstamp`/`pdfrem` markers, bookmarks, and interactive AcroForms byte-for-byte. Digitally signed PDFs (`/ByteRange` + `/Sig`) are detected and skipped by default (warning on stderr, exit 0) unless `--force` is passed.

## Usage

```bash
pdfclean .                        # compress all *.pdf / *.PDF in current dir (medium)
pdfclean -v .                     # same, with per-file savings on stdout
pdfclean -Q high report.pdf       # high quality preset (max 200 DPI, JPEG Q=80)
pdfclean -Q lossless report.pdf   # strictly lossless (structure + JPEG Huffman)
pdfclean -Q low scan.pdf          # compact preset (max 120 DPI, JPEG Q=60)
pdfclean -n .                     # dry-run: report what would change, modify nothing
pdfclean -q .                     # quiet: suppress all non-error stdout
pdfclean -- -oddly-named.pdf      # use -- to pass filenames starting with -
```

## Options

| Flag | Long form | Description |
|------|-----------|-------------|
| `-Q LEVEL` | `--quality LEVEL` | Compression preset: `lossless`, `high`, `medium` (default), `low` |
| `.` or `-a` | `--all` | Process all `*.pdf` / `*.PDF` in current directory |
| `-n` | `--dry-run` | Report sizes without modifying files |
| `-v` | `--verbose` | Report each reduced file (default: silent on success) |
| `-q` | `--quiet` | Suppress all non-error stdout (overrides `--verbose` and `--dry-run`) |
| | `--force` | Process digitally signed PDFs instead of skipping them |
| `-V` | `--version` | Print version and backend versions, then exit |
| `-h` | `--help` | Print help and exit |
| `--` | | End of options; treat remaining args as filenames |

### Quality presets

| Preset | Max image DPI | JPEG quality | Behavior |
|--------|---------------|--------------|----------|
| `lossless` | Unchanged | Unchanged | Structural compression + optional `jpegtran` Huffman optimization + `cpdf -squeeze` |
| `high` | 200 DPI | 80 | Downsamples >200 DPI images, collapses false-RGB scans, strips opaque `/SMask`s |
| `medium` *(default)* | 150 DPI | 70 | Matches/beats PDF Expert Medium on scans while keeping crisp text |
| `low` | 120 DPI | 60 | Aggressive size reduction for archival or email attachments |

## Installation

```bash
git clone https://github.com/marekkowalczyk/pdfclean.git
cd pdfclean
make deps        # creates local .venv with pikepdf + Pillow
sudo make install
```

Installs a symlink to `pdfclean` in `/usr/local/bin`. Override the location with `PREFIX`:

```bash
make install PREFIX="$HOME/.local"
```

Uninstall with `sudo make uninstall` (or `make uninstall PREFIX=...` to match).

Or install the full [pdftools](https://github.com/marekkowalczyk/pdftools) suite.

## Requirements

- Python 3 with [pikepdf](https://pikepdf.readthedocs.io/) and [Pillow](https://python-pillow.org/) — installed into a project-local `.venv` via `make deps` (automatically discovered without manual activation)
- [cpdf](https://github.com/johnwhitington/cpdf-source) (`cpdf -squeeze`, optional but recommended) — `brew install cpdf` or prebuilt binaries from [coherentgraphics/cpdf-binaries](https://github.com/coherentgraphics/cpdf-binaries)
- `jpegtran` (optional, for lossless JPEG Huffman optimization) — `brew install jpeg-turbo` or `apt install libjpeg-turbo-progs`
- bash

If `.venv` (`pikepdf`/`Pillow`) is not installed, `pdfclean` falls back to lossless `cpdf -squeeze` (with a warning to stderr when a lossy preset is requested).

## How it works

For each PDF file:

1. Checks for active cryptographic signatures (`/ByteRange` + `/Sig`) and skips with a stderr warning (exit 0) unless `--force` is given
2. Runs surgical image + structural optimization (`lib/pdfclean-optimize.py`) into a temp file in the same directory (multi-file runs reuse a single `--batch` Python worker process to avoid repeated startup overhead):
   - Modifies only `/Subtype /Image` XObjects — never re-distills page content streams, OCR text, fonts, `pdfstamp`/`pdfrem` markers, or AcroForms
   - Computes effective DPI from page placement matrices (including nested Form XObjects)
   - Collapses false-RGB grayscale scans to 1-channel `/DeviceGray` and strips redundant opaque `/SMask`s
   - Keeps original image streams whenever re-encoding (or lossless `jpegtran`) is smaller
   - Skips exotic/CMYK/stencil-mask images safely
3. Chains `cpdf -squeeze` (when installed) and keeps whichever valid `%PDF-` output is smallest
4. Replaces the original atomically (`mv`) only if the final file is strictly smaller, preserving file permissions and extended attributes (Finder tags, Spotlight comments)
5. Cleans up all temp files on exit, even if interrupted

## Development

Install the pre-commit hook (runs the bats suite before every commit):

```bash
bash hooks/install.sh
```

Run tests:

```bash
make test
```

Runs both `tests/pdfclean.bats` (CLI/mock tests) and `tests/test_optimize.py` (surgical `pikepdf`/Pillow unit tests using synthetic PDFs — no real documents required).

## License

MIT
