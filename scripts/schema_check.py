"""Validate JSON Schemas and their valid/invalid fixture suites."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import validator_for


def schema_name(path: Path) -> str:
    """Return the logical schema name from a schema filename."""
    if path.name.endswith(".schema.json"):
        return path.name.removesuffix(".schema.json")
    return path.name.removesuffix(".json")


def _load_json(path: Path) -> object:
    """Read and parse a JSON file."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _list_json_files(directory: Path) -> list[Path]:
    """Return sorted *.json files directly inside directory, or [] if missing."""
    if not directory.is_dir():
        return []
    return sorted(
        entry
        for entry in directory.iterdir()
        if entry.is_file() and entry.name.endswith(".json")
    )


def _validate_single_schema(schema_dir: Path, schema_path: Path) -> tuple[bool, str]:
    """Validate one schema file and all its fixtures."""
    name = schema_name(schema_path)
    try:
        raw_schema = _load_json(schema_path)
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"FAIL {name}: invalid JSON in {schema_path.name}: {exc}"

    if not isinstance(raw_schema, (dict, bool)):
        return (
            False,
            f"FAIL {name}: schema root must be a JSON object or boolean",
        )

    try:
        validator_cls = validator_for(raw_schema)
        validator_cls.check_schema(raw_schema)
    except (SchemaError, TypeError, ValueError) as exc:
        return False, f"FAIL {name}: invalid schema definition: {exc}"

    validator = validator_cls(raw_schema)

    fixtures_root = schema_dir / "fixtures" / name
    valid_files = _list_json_files(fixtures_root / "valid")
    invalid_files = _list_json_files(fixtures_root / "invalid")

    if not valid_files:
        return (
            False,
            f"FAIL {name}: missing valid fixtures in {fixtures_root / 'valid'}",
        )
    if not invalid_files:
        return (
            False,
            f"FAIL {name}: missing invalid fixtures in {fixtures_root / 'invalid'}",
        )

    for fixture_path in valid_files:
        try:
            instance = _load_json(fixture_path)
        except (OSError, json.JSONDecodeError) as exc:
            return (
                False,
                f"FAIL {name}: invalid JSON in valid fixture {fixture_path.name}: {exc}",
            )
        try:
            validator.validate(instance)
        except ValidationError as exc:
            return (
                False,
                f"FAIL {name}: valid fixture {fixture_path.name} rejected: {exc.message}",
            )

    for fixture_path in invalid_files:
        try:
            instance = _load_json(fixture_path)
        except (OSError, json.JSONDecodeError) as exc:
            return (
                False,
                f"FAIL {name}: invalid JSON in invalid fixture {fixture_path.name}: {exc}",
            )
        try:
            validator.validate(instance)
        except ValidationError:
            continue
        return (
            False,
            f"FAIL {name}: invalid fixture {fixture_path.name} unexpectedly validated",
        )

    return (
        True,
        f"PASS {name}: {len(valid_files)} valid, {len(invalid_files)} invalid fixture(s)",
    )


def check_schemas(schema_dir: Path) -> int:
    """Validate all *.json schemas in schema_dir and return an exit code."""
    if not schema_dir.is_dir():
        print(
            f"error: schema directory does not exist: {schema_dir}",
            file=sys.stderr,
        )
        return 2

    schema_files = _list_json_files(schema_dir)
    if not schema_files:
        print(f"schema-check: {schema_dir} is empty (no schemas found)")
        return 0

    passed = 0
    failed = 0
    for schema_path in schema_files:
        ok, message = _validate_single_schema(schema_dir, schema_path)
        print(message)
        if ok:
            passed += 1
        else:
            failed += 1

    print(f"Summary: {passed} passed, {failed} failed ({len(schema_files)} schema(s))")
    return 0 if failed == 0 else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and run schema validation."""
    parser = argparse.ArgumentParser(
        description="Validate JSON Schemas and their valid/invalid fixtures.",
    )
    parser.add_argument(
        "schema_dir",
        nargs="?",
        default="schema",
        help="Directory containing *.json schema files (default: schema)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    return check_schemas(Path(str(args.schema_dir)))


if __name__ == "__main__":
    raise SystemExit(main())
