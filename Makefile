# Build, lint, test, and schema-check targets for Anernan.

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
# GNU Make 3.81 (the macOS default) ignores .SHELLFLAGS, so recipes that use a
# pipe or several statements also set the strict flags themselves.
STRICT := set -euo pipefail;

SCHEMA_DIR ?= schema
DOCS ?= $(shell git ls-files --cached --others --exclude-standard '*.md')
INTEGRATION_BACKENDS ?= none
INTEGRATION_LOG ?= build/integration.log
VERSION ?= dev
PLATFORMS := linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64 windows/arm64
DIST ?= dist

.PHONY: build test test-go test-py lint lint-go lint-py schema-check schema-check-py schema-check-go schema-check-parity docs docs-lint docs-links docs-spell integration package

build:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	go build ./...

test: test-go test-py

test-go:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	$(STRICT) go test ./... | awk '{ print } /^ok[ \t].*\/connector[ \t]/ { connector=1 } /^ok[ \t].*\/cli[ \t]/ { cli=1 } END { if (!connector || !cli) { print "error: go test did not report ok for both connector and cli (empty or skipped suite)" > "/dev/stderr"; exit 1 } }'

test-py:
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	uv run --locked pytest

lint: lint-go lint-py

lint-go:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	@command -v gofmt >/dev/null 2>&1 || { echo "error: 'gofmt' not found in PATH" >&2; exit 1; }
	go vet ./...
	$(STRICT) go_dirs=$$(go list -f '{{.Dir}}' ./...); \
	dirs=(); \
	while IFS= read -r d; do \
		if [[ -n "$$d" ]]; then dirs+=("$$d"); fi; \
	done <<< "$$go_dirs"; \
	if [[ $${#dirs[@]} -eq 0 ]]; then \
		echo "error: no Go packages found" >&2; \
		exit 1; \
	fi; \
	unformatted=$$(gofmt -l "$${dirs[@]}"); \
	if [[ -n "$$unformatted" ]]; then \
		echo "error: gofmt check failed; unformatted files:" >&2; \
		printf '%s\n' "$$unformatted" >&2; \
		exit 1; \
	fi

lint-py:
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	uv run --locked ruff check .
	uv run --locked ruff format --check .
	uv run --locked mypy

schema-check: schema-check-py schema-check-go schema-check-parity

schema-check-py:
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	uv run --locked python scripts/schema_check.py $(SCHEMA_DIR)

schema-check-go:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	go run ./schema/cmd/schemacheck $(SCHEMA_DIR)

schema-check-parity:
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	mkdir -p build
	$(STRICT) uv run --locked python scripts/schema_check.py "$(SCHEMA_DIR)" > build/schema-check-py.out; \
	go run ./schema/cmd/schemacheck "$(SCHEMA_DIR)" > build/schema-check-go.out; \
	diff -u build/schema-check-py.out build/schema-check-go.out

docs: docs-lint docs-links docs-spell

docs-lint:
	@if [[ -z "$(strip $(DOCS))" ]]; then echo "error: DOCS is empty (no Markdown files to lint)" >&2; exit 1; fi
	@test -x node_modules/.bin/markdownlint-cli2 || { echo "error: node_modules/.bin/markdownlint-cli2 not found; run 'npm ci'" >&2; exit 1; }
	node_modules/.bin/markdownlint-cli2 $(DOCS)

docs-links:
	@if [[ -z "$(strip $(DOCS))" ]]; then echo "error: DOCS is empty (no Markdown files to check)" >&2; exit 1; fi
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	uv run --locked python scripts/docs_links.py $(DOCS)

docs-spell:
	@if [[ -z "$(strip $(DOCS))" ]]; then echo "error: DOCS is empty (no Markdown files to spell-check)" >&2; exit 1; fi
	@test -x node_modules/.bin/cspell || { echo "error: node_modules/.bin/cspell not found; run 'npm ci'" >&2; exit 1; }
	node_modules/.bin/cspell --no-progress $(DOCS)

integration:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	mkdir -p "$(dir $(INTEGRATION_LOG))"
	$(STRICT) INTEGRATION_BACKENDS=$(INTEGRATION_BACKENDS) go test -tags=integration -count=1 -v ./tests/integration/... 2>&1 | tee "$(INTEGRATION_LOG)"
	@if grep -qE '^[[:space:]]*--- SKIP' "$(INTEGRATION_LOG)"; then \
		echo "error: integration tests reported skipped tests in $(INTEGRATION_LOG)" >&2; \
		exit 1; \
	fi
	@if grep -qF -e '[no test files]' -e 'no tests to run' -e 'build constraints exclude all Go files' "$(INTEGRATION_LOG)"; then \
		echo "error: integration suite executed no tests (see $(INTEGRATION_LOG))" >&2; \
		exit 1; \
	fi
	@if ! grep -qE '^[[:space:]]*--- PASS' "$(INTEGRATION_LOG)"; then \
		echo "error: integration suite produced no passing tests (see $(INTEGRATION_LOG))" >&2; \
		exit 1; \
	fi

package:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	rm -rf "$(DIST)"
	mkdir -p "$(DIST)"
	@$(STRICT) expected=(); \
	for platform in $(PLATFORMS); do \
		os="$${platform%/*}"; \
		arch="$${platform#*/}"; \
		ext=""; \
		if [[ "$$os" == "windows" ]]; then ext=".exe"; fi; \
		for name in connector cli; do \
			out="$(DIST)/anernan-$${name}-$${os}-$${arch}$${ext}"; \
			CGO_ENABLED=0 GOOS="$$os" GOARCH="$$arch" go build -trimpath -ldflags "-X main.version=$(VERSION)" -o "$$out" "./$$name"; \
			expected+=("$$out"); \
		done; \
	done; \
	if [[ $${#expected[@]} -ne 12 ]]; then \
		echo "error: expected 12 packaged binaries, configured $${#expected[@]}" >&2; \
		exit 1; \
	fi; \
	for out in "$${expected[@]}"; do \
		if [[ ! -s "$$out" ]]; then \
			echo "error: missing or empty packaged binary: $$out" >&2; \
			exit 1; \
		fi; \
		printf '%s\n' "$$out"; \
	done
