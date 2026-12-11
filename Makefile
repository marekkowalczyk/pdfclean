PREFIX ?= /usr/local
BINDIR := $(DESTDIR)$(PREFIX)/bin
VENV := $(CURDIR)/.venv

.PHONY: install uninstall test deps

deps:
	python3 -m venv "$(VENV)"
	"$(VENV)/bin/pip" install --upgrade pip
	"$(VENV)/bin/pip" install -r requirements.txt
	@command -v cpdf >/dev/null 2>&1 || echo "pdfclean: optional: install 'cpdf' (brew install cpdf) for structural squeezing" >&2
	@command -v jpegtran >/dev/null 2>&1 || echo "pdfclean: optional: install 'jpegtran' (brew install jpeg-turbo) for lossless JPEG Huffman optimization" >&2

install:
	install -d "$(BINDIR)"
	ln -sf "$(CURDIR)/pdfclean" "$(BINDIR)/pdfclean"
	@if [ ! -x "$(VENV)/bin/python" ] && ! command -v cpdf >/dev/null 2>&1; then \
		echo "pdfclean: warning: no backend found — run 'make deps' (see README.md#requirements)" >&2; \
	fi

uninstall:
	rm -f "$(BINDIR)/pdfclean"

test:
	bats tests/pdfclean.bats
	@if [ -x "$(VENV)/bin/python" ]; then \
		"$(VENV)/bin/python" -m unittest discover -s tests -v; \
	elif python3 -c "import pikepdf, PIL" >/dev/null 2>&1; then \
		python3 -m unittest discover -s tests -v; \
	else \
		echo "pdfclean: skipping Python unit tests (run 'make deps' to enable)" >&2; \
	fi
