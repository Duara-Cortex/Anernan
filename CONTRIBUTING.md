# Contributing to Anernan

Thank you for contributing to Anernan. All development checks, documentation verification, integration smoke tests,
and release packaging are driven through the repository [Makefile](Makefile) using British English in documentation.
For the design and specifications, see [README.md](README.md), [Architecture](docs/architecture.md),
[Data Model](docs/data-model.md), and [Security](docs/security.md).

## Prerequisites

Install the following tools before running checks locally:

- **Go**: version `1.26` as specified in [go.mod](go.mod).
- **uv**: Python toolchain manager for Python `>=3.12` (see [pyproject.toml](pyproject.toml)); run `uv sync --locked`
  to populate the local virtual environment.
- **Node.js**: required for documentation linting and spell-checking; run `npm ci` once to install the pinned tools in
  [package.json](package.json).

## Make Targets

| Target | Purpose |
| :--- | :--- |
| `build` | Compile all Go packages (`go build ./...`). |
| `test` | Run both Go and Python test suites (`test-go` and `test-py`). |
| `test-go` | Run `go test ./...` and verify both `connector` and `cli` report `ok`. |
| `test-py` | Run the Python test suite with `uv run --locked pytest`. |
| `lint` | Run all Go and Python linters (`lint-go` and `lint-py`). |
| `lint-go` | Run `go vet ./...` and check formatting with `gofmt`. |
| `lint-py` | Run `ruff check`, `ruff format --check`, and strict `mypy`. |
| `schema-check` | Validate JSON Schemas and fixtures with both Python and Go checkers. |
| `docs` | Run all documentation checks (`docs-lint`, `docs-links`, `docs-spell`). |
| `docs-lint` | Check Markdown style with `node_modules/.bin/markdownlint-cli2`. |
| `docs-links` | Check relative file links and heading anchors with `scripts/docs_links.py`. |
| `docs-spell` | Check British English spelling with `node_modules/.bin/cspell`. |
| `integration` | Run the `integration`-tagged Go suite and verify no tests were skipped. |
| `package` | Cross-compile the `connector` (the local MCP server) and `cli` binaries for all supported release platforms. |

## Overridable Variables

You can override the following variables on the `make` command line or in the environment:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SCHEMA_DIR` | `schema` | Directory containing JSON Schema definitions and fixtures. |
| `DOCS` | Tracked/untracked `*.md` | Space-separated list of Markdown files checked by `docs` targets. |
| `VERSION` | `dev` | Version string injected into `main.version` during `make package`. |
| `INTEGRATION_BACKENDS` | `none` | Comma-separated `name=host:port` list for `make integration`. |
| `DIST` | `dist` | Output directory for cross-compiled binaries from `make package`. |

## Continuous Integration Parity

Every pull request and push to `main` triggers [.github/workflows/ci.yml](.github/workflows/ci.yml), which executes
the same `make` targets (`lint-go`, `test-go`, `lint-py`, `test-py`, `schema-check`, `docs`, `integration`, and
`package`). Running these targets locally before pushing ensures your changes match CI behaviour.
