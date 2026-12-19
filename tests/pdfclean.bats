#!/usr/bin/env bats

# Path to the script under test
SCRIPT="$BATS_TEST_DIRNAME/../pdfclean"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Create a minimal valid-enough PDF in the current directory (~74 bytes)
make_pdf() {
    local name="${1:-test.pdf}"
    printf '%%PDF-1.4\n1 0 obj\n<</Type /Catalog>>\nendobj\ntrailer\n<</Root 1 0 R>>\n%%%%EOF\n' > "$name"
}

# Disable real Python optimizer by default in pure-cpdf mock tests
disable_py_opt() {
    export PDFCLEAN_PYTHON="none"
}

# Install a mock cpdf on PATH that copies input to output (no reduction)
# Invoked as: cpdf -squeeze <input> -o <output>
setup_mock_cpdf_noreduce() {
    disable_py_opt
    cat > "$BATS_TEST_TMPDIR/cpdf" <<'EOF'
#!/usr/bin/env bash
cp -- "$2" "$4"
EOF
    chmod +x "$BATS_TEST_TMPDIR/cpdf"
    export PATH="$BATS_TEST_TMPDIR:$PATH"
}

# Install a mock cpdf that produces a smaller valid PDF header output (9 bytes)
setup_mock_cpdf_reduce() {
    disable_py_opt
    cat > "$BATS_TEST_TMPDIR/cpdf" <<'EOF'
#!/usr/bin/env bash
printf '%%PDF-1.4\n' > "$4"
EOF
    chmod +x "$BATS_TEST_TMPDIR/cpdf"
    export PATH="$BATS_TEST_TMPDIR:$PATH"
}

# Install a mock cpdf that writes corrupt non-PDF output (smaller than input)
setup_mock_cpdf_corrupt() {
    disable_py_opt
    cat > "$BATS_TEST_TMPDIR/cpdf" <<'EOF'
#!/usr/bin/env bash
printf 'BAD' > "$4"
EOF
    chmod +x "$BATS_TEST_TMPDIR/cpdf"
    export PATH="$BATS_TEST_TMPDIR:$PATH"
}

# Install a mock cpdf that always fails
setup_mock_cpdf_fail() {
    disable_py_opt
    cat > "$BATS_TEST_TMPDIR/cpdf" <<'EOF'
#!/usr/bin/env bash
exit 1
EOF
    chmod +x "$BATS_TEST_TMPDIR/cpdf"
    export PATH="$BATS_TEST_TMPDIR:$PATH"
}

# Install a mock Python optimizer (via PDFCLEAN_PYTHON) that records args and
# writes a smaller valid PDF (20 bytes) to the output path. Supports both
# single-file mode and --batch NUL-delimited worker mode.
setup_mock_py_reduce() {
    cat > "$BATS_TEST_TMPDIR/mock_py" <<'EOF'
#!/usr/bin/env bash
# First arg is OPT_SCRIPT; handle --version, --batch, or single-file invocation
shift
batch=0
for a in "$@"; do
    if [ "$a" = "--version" ]; then
        echo "pikepdf 10.0 / Pillow 13.0"
        exit 0
    fi
    [ "$a" = "--batch" ] && batch=1
done
echo "$@" >> "$MOCK_PY_LOG"
if [ "$batch" -eq 1 ]; then
    while IFS= read -r -d '' in_path && IFS= read -r -d '' out_path; do
        printf '%%PDF-1.5\n%%optimized\n' > "$out_path"
        echo "0"
    done
    exit 0
fi
# Last argument is output path (Bash 3.2 compatible)
out=""
for a in "$@"; do
    out="$a"
done
printf '%%PDF-1.5\n%%optimized\n' > "$out"
EOF
    chmod +x "$BATS_TEST_TMPDIR/mock_py"
    export PDFCLEAN_PYTHON="$BATS_TEST_TMPDIR/mock_py"
    export MOCK_PY_LOG="$BATS_TEST_TMPDIR/mock_py.log"
}

# Install a mock Python optimizer that reports a digitally signed PDF (exit 3)
# for files whose name contains "signed", and reduces all others (supports --batch).
setup_mock_py_signed() {
    cat > "$BATS_TEST_TMPDIR/mock_py_signed" <<'EOF'
#!/usr/bin/env bash
shift
force=0
batch=0
in_arg=""
out=""
for a in "$@"; do
    [ "$a" = "--force" ] && force=1
    [ "$a" = "--batch" ] && batch=1
    in_arg="$out"
    out="$a"
done
handle_one() {
    local src="$1" dst="$2"
    case "$src" in
        *fail*)
            echo "pdfclean: failed to optimize '$src': mock error" >&2
            return 1
            ;;
        *signed*)
            if [ "$force" -eq 0 ]; then
                return 3
            fi
            printf '%%PDF-1.5\n%%forced\n' > "$dst"
            return 0
            ;;
        *)
            printf '%%PDF-1.5\n%%optimized\n' > "$dst"
            return 0
            ;;
    esac
}
if [ "$batch" -eq 1 ]; then
    while IFS= read -r -d '' src && IFS= read -r -d '' dst; do
        rc=0
        handle_one "$src" "$dst" || rc=$?
        echo "$rc"
    done
    exit 0
fi
handle_one "$in_arg" "$out"
EOF
    chmod +x "$BATS_TEST_TMPDIR/mock_py_signed"
    export PDFCLEAN_PYTHON="$BATS_TEST_TMPDIR/mock_py_signed"
}

setup() {
    WORK="$BATS_TEST_TMPDIR/work"
    mkdir -p "$WORK"
    cd "$WORK"
}

# ---------------------------------------------------------------------------
# --help / --version / unknown options / --quality validation
# ---------------------------------------------------------------------------

@test "--help exits 0 and prints usage" {
    run "$SCRIPT" --help
    [ "$status" -eq 0 ]
    [[ "$output" == *"Usage:"* ]]
    [[ "$output" == *"--quality"* ]]
}

@test "--version exits 0 and prints version" {
    setup_mock_py_reduce
    run "$SCRIPT" --version
    [ "$status" -eq 0 ]
    [[ "$output" == *"pdfclean "* ]]
    [[ "$output" == *"pikepdf"* ]]
}

@test "-V is alias for --version" {
    setup_mock_py_reduce
    run "$SCRIPT" -V
    [ "$status" -eq 0 ]
    [[ "$output" == *"pdfclean "* ]]
    [[ "$output" == *"pikepdf"* ]]
}

@test "unknown option exits 1 with error" {
    run "$SCRIPT" --bogus-flag a.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"unknown option"* ]]
}

@test "invalid --quality value exits 1" {
    make_pdf a.pdf
    run "$SCRIPT" --quality ultra a.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"invalid quality"* ]]
}

@test "--quality without argument exits 1" {
    run "$SCRIPT" --quality
    [ "$status" -eq 1 ]
    [[ "$output" == *"requires an argument"* ]]
}

# ---------------------------------------------------------------------------
# No-argument error & missing file
# ---------------------------------------------------------------------------

@test "no args exits 1 and prints error to stderr" {
    run "$SCRIPT"
    [ "$status" -eq 1 ]
    [[ "$output" == *"pdfclean:"* ]]
}

@test "missing file exits 1 with warning on stderr" {
    setup_mock_cpdf_noreduce
    run "$SCRIPT" -Q lossless ghost.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"not found"* ]]
}

# ---------------------------------------------------------------------------
# Duplicate file warning
# ---------------------------------------------------------------------------

@test "duplicate filename warned and processed once" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    run "$SCRIPT" -v -Q lossless a.pdf a.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"more than once"* ]]
    count=$(echo "$output" | grep -c "reduced by")
    [ "$count" -eq 1 ]
}

# ---------------------------------------------------------------------------
# . / --all / -a
# ---------------------------------------------------------------------------

@test ". picks up *.pdf files" {
    setup_mock_cpdf_reduce
    make_pdf one.pdf
    make_pdf two.pdf
    run "$SCRIPT" -v -Q lossless .
    [ "$status" -eq 0 ]
    [[ "$output" == *"one.pdf"* ]]
    [[ "$output" == *"two.pdf"* ]]
}

@test "--all is equivalent to ." {
    setup_mock_cpdf_reduce
    make_pdf one.pdf
    run "$SCRIPT" -v -Q lossless --all
    [ "$status" -eq 0 ]
    [[ "$output" == *"one.pdf"* ]]
}

@test "-a is equivalent to ." {
    setup_mock_cpdf_reduce
    make_pdf one.pdf
    run "$SCRIPT" -v -Q lossless -a
    [ "$status" -eq 0 ]
    [[ "$output" == *"one.pdf"* ]]
}

@test ". picks up *.PDF files" {
    setup_mock_cpdf_reduce
    make_pdf UPPER.PDF
    run "$SCRIPT" -v -Q lossless .
    [ "$status" -eq 0 ]
    [[ "$output" == *"UPPER.PDF"* ]]
}

@test ". with no PDFs exits 1" {
    run "$SCRIPT" .
    [ "$status" -eq 1 ]
    [[ "$output" == *"no PDF files found"* ]]
}

@test "combining . with explicit file exits 1" {
    make_pdf a.pdf
    run "$SCRIPT" . a.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"cannot combine"* ]]
}

# ---------------------------------------------------------------------------
# -- end-of-options
# ---------------------------------------------------------------------------

@test "-- allows filename starting with -" {
    setup_mock_cpdf_reduce
    make_pdf "-odd.pdf"
    run "$SCRIPT" -v -Q lossless -- -odd.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"-odd.pdf"* ]]
}

# ---------------------------------------------------------------------------
# Rule of Silence / --verbose / --quiet / --dry-run
# ---------------------------------------------------------------------------

@test "default mode is silent on success (Rule of Silence)" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    run "$SCRIPT" -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [ -z "$output" ]
    [ "$(wc -c < a.pdf | tr -d ' ')" -eq 9 ]
}

@test "--verbose reports reduction on stdout" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    run "$SCRIPT" --verbose -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"reduced by"* ]]
}

@test "--quiet overrides --verbose" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    run "$SCRIPT" -v -q -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

@test "--dry-run does not modify file and reports preview by default" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    original=$(cat a.pdf)
    run "$SCRIPT" --dry-run -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"would reduce"* ]]
    [ "$(cat a.pdf)" = "$original" ]
}

@test "-n is alias for --dry-run" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    original=$(cat a.pdf)
    run "$SCRIPT" -n -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"would reduce"* ]]
    [ "$(cat a.pdf)" = "$original" ]
}

@test "--quiet suppresses --dry-run output" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    run "$SCRIPT" -n -q -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

@test "--dry-run is silent when backend does not reduce" {
    setup_mock_cpdf_noreduce
    make_pdf a.pdf
    run "$SCRIPT" --dry-run -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

# ---------------------------------------------------------------------------
# Compression outcomes, corruption guard, and multi-stage backend selection
# ---------------------------------------------------------------------------

@test "file is kept when mock produces no reduction" {
    setup_mock_cpdf_noreduce
    make_pdf a.pdf
    original=$(cat a.pdf)
    run "$SCRIPT" -v -Q lossless a.pdf
    [ "$status" -eq 0 ]
    [ -z "$output" ]
    [ "$(cat a.pdf)" = "$original" ]
}

@test "corrupt non-PDF output is rejected and original is preserved" {
    setup_mock_cpdf_corrupt
    make_pdf a.pdf
    original=$(cat a.pdf)
    run "$SCRIPT" -Q lossless a.pdf
    [ "$status" -eq 1 ]
    [ "$(cat a.pdf)" = "$original" ]
}

@test "cpdf failure exits 1 with error message and no orphaned temp files" {
    setup_mock_cpdf_fail
    make_pdf a.pdf
    run "$SCRIPT" -Q lossless a.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"pdfclean:"* ]]
    leftover=$(ls .pdfclean.* 2>/dev/null | wc -l | tr -d ' ')
    [ "$leftover" -eq 0 ]
}

@test "optimizer receives --quality preset (default medium and explicit levels)" {
    setup_mock_py_reduce
    make_pdf a.pdf
    make_pdf b.pdf
    run "$SCRIPT" -v a.pdf
    [ "$status" -eq 0 ]
    [[ "$(cat "$MOCK_PY_LOG")" == *"--quality medium"* ]]

    run "$SCRIPT" -v --quality=high b.pdf
    [ "$status" -eq 0 ]
    [[ "$(cat "$MOCK_PY_LOG")" == *"--quality high"* ]]
}

@test "digitally signed PDF is skipped with exit 0 by default and processed with --force" {
    setup_mock_py_signed
    make_pdf signed.pdf
    original=$(cat signed.pdf)

    run "$SCRIPT" signed.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"digitally signed"* ]]
    [ "$(cat signed.pdf)" = "$original" ]

    run "$SCRIPT" -v --force signed.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"reduced by"* ]]
    [ "$(cat signed.pdf)" != "$original" ]
}

@test "cpdf-only fallback skips digitally signed PDF with exit 0 unless --force" {
    setup_mock_cpdf_reduce
    printf '%%PDF-1.4\n1 0 obj\n<</Type /Sig /ByteRange [0 10 20 30]>>\nendobj\n%%%%EOF\n' > signed.pdf
    original=$(cat signed.pdf)

    run "$SCRIPT" -Q lossless signed.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"digitally signed"* ]]
    [ "$(cat signed.pdf)" = "$original" ]

    run "$SCRIPT" -v --force -Q lossless signed.pdf
    [ "$status" -eq 0 ]
    [ "$(cat signed.pdf)" != "$original" ]
}

@test "signed PDF skip alongside real failure still exits 1" {
    setup_mock_cpdf_reduce
    printf '%%PDF-1.4\n1 0 obj\n<</Type /Sig /ByteRange [0 10 20 30]>>\nendobj\n%%%%EOF\n' > signed.pdf

    run "$SCRIPT" -Q lossless signed.pdf ghost.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"digitally signed"* ]]
    [[ "$output" == *"not found"* ]]
}

@test "fallback warning printed when pikepdf missing and lossy preset requested" {
    setup_mock_cpdf_reduce
    make_pdf a.pdf
    run "$SCRIPT" -Q medium a.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"falling back to lossless cpdf -squeeze"* ]]
}

@test "multi-stage keeps smaller of optimizer vs optimizer+cpdf" {
    # Mock optimizer writes 20 bytes; mock cpdf writes 9 bytes -> cpdf wins
    setup_mock_cpdf_reduce
    setup_mock_py_reduce
    make_pdf a.pdf
    run "$SCRIPT" -v a.pdf
    [ "$status" -eq 0 ]
    [ "$(wc -c < a.pdf | tr -d ' ')" -eq 9 ]
}

@test "multi-stage passes original file to cpdf when Stage 1 bloats output" {
    local cpdf_log="$BATS_TEST_TMPDIR/cpdf.log"
    cat > "$BATS_TEST_TMPDIR/mock_py_bloat" <<'EOF'
#!/usr/bin/env bash
out="${@: -1}"
if [ "$1" = "--version" ]; then echo "pikepdf mock / Pillow mock"; exit 0; fi
printf '%%PDF-1.4\n%s\n%%%%EOF\n' "$(printf 'x%.0s' {1..200})" > "$out"
EOF
    chmod +x "$BATS_TEST_TMPDIR/mock_py_bloat"
    export PDFCLEAN_PYTHON="$BATS_TEST_TMPDIR/mock_py_bloat"

    cat > "$BATS_TEST_TMPDIR/cpdf" <<EOF
#!/usr/bin/env bash
echo "\$2" >> "$cpdf_log"
out="\${@: -1}"
printf '%%PDF-1.4\n%%%%EOF\n' > "\$out"
EOF
    chmod +x "$BATS_TEST_TMPDIR/cpdf"
    export PATH="$BATS_TEST_TMPDIR:$PATH"

    make_pdf a.pdf
    run "$SCRIPT" a.pdf
    [ "$status" -eq 0 ]
    [ "$(cat "$cpdf_log")" = "a.pdf" ]
}

@test "exit 1 when some files fail and some succeed" {
    setup_mock_cpdf_noreduce
    make_pdf good.pdf
    run "$SCRIPT" -Q lossless good.pdf ghost.pdf
    [ "$status" -eq 1 ]
}

@test "multi-file batch invokes Python optimizer once via --batch" {
    setup_mock_py_reduce
    make_pdf a.pdf
    make_pdf "b with spaces.pdf"
    make_pdf "-c.pdf"
    export TMPDIR="$BATS_TEST_TMPDIR/custom_tmp/"
    mkdir -p "$TMPDIR"

    run "$SCRIPT" -v -- a.pdf "b with spaces.pdf" "-c.pdf"
    [ "$status" -eq 0 ]
    # Exactly one Python invocation for all three files
    [ "$(wc -l < "$MOCK_PY_LOG" | tr -d ' ')" -eq 1 ]
    [[ "$(cat "$MOCK_PY_LOG")" == *"--batch --quality medium"* ]]
    [ "$(wc -c < a.pdf | tr -d ' ')" -eq 20 ]
    [ "$(wc -c < "b with spaces.pdf" | tr -d ' ')" -eq 20 ]
    [ "$(wc -c < "-c.pdf" | tr -d ' ')" -eq 20 ]
    # No leftover worker directories or temp files
    leftover=$(ls -A "$TMPDIR" 2>/dev/null | wc -l | tr -d ' ')
    [ "$leftover" -eq 0 ]
}

@test "multi-file batch with signed PDFs skips them and exits 0" {
    setup_mock_py_signed
    make_pdf good.pdf
    make_pdf signed1.pdf
    make_pdf signed2.pdf
    orig_signed=$(cat signed1.pdf)

    run "$SCRIPT" -v good.pdf signed1.pdf signed2.pdf
    [ "$status" -eq 0 ]
    [[ "$output" == *"good.pdf: reduced by"* ]]
    [[ "$output" == *"'signed1.pdf' is digitally signed, skipping"* ]]
    [[ "$output" == *"'signed2.pdf' is digitally signed, skipping"* ]]
    [ "$(wc -c < good.pdf | tr -d ' ')" -eq 20 ]
    [ "$(cat signed1.pdf)" = "$orig_signed" ]
}

@test "multi-file batch recovers when Python worker crashes mid-batch" {
    cat > "$BATS_TEST_TMPDIR/mock_py_crash" <<'EOF'
#!/usr/bin/env bash
shift
batch=0
out=""
for a in "$@"; do
    [ "$a" = "--batch" ] && batch=1
    out="$a"
done
if [ "$batch" -eq 1 ]; then
    count=0
    while IFS= read -r -d '' src && IFS= read -r -d '' dst; do
        count=$((count + 1))
        if [ "$count" -eq 2 ]; then
            exit 139
        fi
        printf '%%PDF-1.5\n%%optimized\n' > "$dst"
        echo "0"
    done
    exit 0
fi
printf '%%PDF-1.5\n%%fallback\n' > "$out"
EOF
    chmod +x "$BATS_TEST_TMPDIR/mock_py_crash"
    export PDFCLEAN_PYTHON="$BATS_TEST_TMPDIR/mock_py_crash"

    make_pdf one.pdf
    make_pdf two.pdf
    make_pdf three.pdf
    orig_two=$(cat two.pdf)

    run "$SCRIPT" -v one.pdf two.pdf three.pdf
    [ "$status" -eq 1 ]
    [[ "$output" == *"optimizer worker exited unexpectedly"* ]]
    [ "$(wc -c < one.pdf | tr -d ' ')" -eq 20 ]
    [ "$(cat two.pdf)" = "$orig_two" ]
    [ "$(wc -c < three.pdf | tr -d ' ')" -eq 19 ]
}

# ---------------------------------------------------------------------------
# Glob expansion / PDF-only (pdftools-globs)
# ---------------------------------------------------------------------------

@test "expands quoted *.pdf pattern" {
    setup_mock_cpdf_noreduce
    make_pdf a.pdf
    make_pdf b.pdf
    echo x > c.txt
    run "$SCRIPT" -Q lossless '*.pdf'
    [ "$status" -eq 0 ]
    [ -f a.pdf ]
    [ -f b.pdf ]
}

@test "rejects non-PDF extension" {
    setup_mock_cpdf_noreduce
    echo x > note.txt
    run "$SCRIPT" -Q lossless note.txt
    [ "$status" -eq 1 ]
    [[ "$output" == *"not a PDF"* ]]
}

@test "expands ** recursively" {
    setup_mock_cpdf_noreduce
    make_pdf top.pdf
    mkdir -p sub
    make_pdf sub/nested.pdf
    run "$SCRIPT" -Q lossless '**/*.pdf'
    [ "$status" -eq 0 ]
    [ -f top.pdf ]
    [ -f sub/nested.pdf ]
}

@test "real optimizer batch processes multiple files in one Python startup" {
    if [ ! -x "$BATS_TEST_DIRNAME/../.venv/bin/python" ]; then
        skip "pdfclean .venv not available"
    fi
    if ! command -v cpdf >/dev/null 2>&1; then
        skip "cpdf not installed"
    fi
    unset PDFCLEAN_PYTHON || true
    cpdf -create-pdf -o a.pdf
    cpdf -create-pdf -o b.pdf
    run "$SCRIPT" -Q lossless a.pdf b.pdf
    [ "$status" -eq 0 ]
    [ -f a.pdf ]
    [ -f b.pdf ]
}
