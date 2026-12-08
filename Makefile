# Build, lint, test, and schema-check targets for Anernan.

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c

SCHEMA_DIR ?= schema

.PHONY: build test test-go test-py lint lint-go lint-py schema-check schema-check-py schema-check-go integration package

build:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	go build ./...

test: test-go test-py

test-go:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	go test ./... | awk '{ print } /^ok[ \t].*\/shim[ \t]/ { shim=1 } /^ok[ \t].*\/cli[ \t]/ { cli=1 } END { if (!shim || !cli) { print "error: go test did not report ok for both shim and cli (empty or skipped suite)" > "/dev/stderr"; exit 1 } }'

test-py:
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	uv run --locked pytest

lint: lint-go lint-py

lint-go:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	@command -v gofmt >/dev/null 2>&1 || { echo "error: 'gofmt' not found in PATH" >&2; exit 1; }
	go vet ./...
	go_dirs=$$(go list -f '{{.Dir}}' ./...); \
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

schema-check: schema-check-py schema-check-go

schema-check-py:
	@command -v uv >/dev/null 2>&1 || { echo "error: 'uv' not found in PATH" >&2; exit 1; }
	uv run --locked python scripts/schema_check.py $(SCHEMA_DIR)

schema-check-go:
	@command -v go >/dev/null 2>&1 || { echo "error: 'go' not found in PATH" >&2; exit 1; }
	go run ./schema/cmd/schemacheck $(SCHEMA_DIR)

integration:
	@echo "not implemented yet: filled in by a later task"

package:
	@echo "not implemented yet: filled in by a later task"
