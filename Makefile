# Build and test targets for Anernan (the CI task will extend this Makefile).

.PHONY: build test test-go test-py

build:
	go build ./...

test: test-go test-py

test-go:
	go test ./...

test-py:
	uv run python -m unittest discover -s tests; \
	rc=$$?; \
	if [ $$rc -ne 0 ] && [ $$rc -ne 5 ]; then exit $$rc; fi
