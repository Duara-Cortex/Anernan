"""Validate JSON Schemas and their valid/invalid fixture suites."""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import referencing
import referencing.exceptions
import referencing.jsonschema
from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import Draft202012Validator, validator_for

_OBJECT_SCHEMA_MAP_KEYS = (
    "$defs",
    "definitions",
    "properties",
    "patternProperties",
    "dependentSchemas",
)
_LIST_SCHEMA_KEYS = ("allOf", "anyOf", "oneOf", "prefixItems")
_SINGLE_SCHEMA_KEYS = (
    "items",
    "additionalProperties",
    "unevaluatedProperties",
    "contains",
    "propertyNames",
    "if",
    "then",
    "else",
    "not",
    "contentSchema",
)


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
        (
            entry
            for entry in directory.iterdir()
            if entry.is_file() and entry.name.endswith(".json")
        ),
        key=lambda item: item.name,
    )


def _is_absolute_uri(uri: str) -> bool:
    """Return True if uri is an absolute URI (such as a URN or URL) without a fragment."""
    if not uri:
        return False
    parts = urllib.parse.urlsplit(uri)
    return bool(parts.scheme) and not parts.fragment


def _validate_schema_keywords(
    node: object,
    resolver: referencing._core.Resolver[Any],
) -> None:
    """Walk a schema tree to compile regex patterns and resolve all $ref targets."""
    if not isinstance(node, dict):
        return

    active_resolver = resolver
    sub_id = node.get("$id")
    if isinstance(sub_id, str) and sub_id:
        active_resolver = resolver.in_subresource(
            referencing.jsonschema.DRAFT202012.create_resource(node)
        )

    pattern = node.get("pattern")
    if isinstance(pattern, str):
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"invalid regex pattern {pattern!r}: {exc}") from exc

    ref = node.get("$ref")
    if isinstance(ref, str):
        active_resolver.lookup(ref)

    for key in _OBJECT_SCHEMA_MAP_KEYS:
        mapping = node.get(key)
        if isinstance(mapping, dict):
            for subschema in mapping.values():
                _validate_schema_keywords(subschema, active_resolver)

    for key in _LIST_SCHEMA_KEYS:
        items = node.get(key)
        if isinstance(items, list):
            for subschema in items:
                _validate_schema_keywords(subschema, active_resolver)

    for key in _SINGLE_SCHEMA_KEYS:
        if key in node:
            _validate_schema_keywords(node[key], active_resolver)


def _load_definitions_registry(
    definitions_dir: Path,
) -> tuple[referencing.Registry[Any], str | None]:
    """Load shared definition schemas from definitions_dir into an offline registry."""
    registry: referencing.Registry[Any] = referencing.Registry()
    if not definitions_dir.exists():
        return registry, None
    if not definitions_dir.is_dir():
        return (
            registry,
            f"FAIL definitions: {definitions_dir} exists and is not a directory",
        )

    loaded: list[tuple[str, str, dict[str, Any]]] = []
    seen_ids: set[str] = set()

    for definition_path in _list_json_files(definitions_dir):
        definition_label = f"definitions/{definition_path.name}"
        try:
            raw_definition = _load_json(definition_path)
        except (OSError, json.JSONDecodeError) as exc:
            return registry, f"FAIL {definition_label}: invalid JSON: {exc}"

        if not isinstance(raw_definition, dict):
            return (
                registry,
                f"FAIL {definition_label}: definition root must be a JSON object",
            )

        schema_id = raw_definition.get("$id")
        if not isinstance(schema_id, str) or not _is_absolute_uri(schema_id):
            return (
                registry,
                f"FAIL {definition_label}: definition must define an absolute $id without a fragment",
            )

        if schema_id in seen_ids:
            return registry, f"FAIL {definition_label}: duplicate $id {schema_id}"
        seen_ids.add(schema_id)

        try:
            Draft202012Validator.check_schema(raw_definition)
        except (SchemaError, TypeError, ValueError) as exc:
            return (
                registry,
                f"FAIL {definition_label}: invalid schema definition: {exc}",
            )

        resource = referencing.jsonschema.DRAFT202012.create_resource(raw_definition)
        registry = registry.with_resource(uri=schema_id, resource=resource)
        loaded.append((definition_label, schema_id, raw_definition))

    registry = registry.crawl()
    for definition_label, schema_id, raw_definition in loaded:
        try:
            _validate_schema_keywords(
                raw_definition,
                registry.resolver(base_uri=schema_id),
            )
        except (referencing.exceptions.Unresolvable, ValueError) as exc:
            return registry, f"FAIL {definition_label}: {exc}"

    return registry, None


def _validate_fixture(
    validator: Any,
    name: str,
    fixture_path: Path,
    *,
    expect_valid: bool,
) -> tuple[bool, str]:
    """Validate one fixture against validator and format its output line."""
    bucket = "valid" if expect_valid else "invalid"
    try:
        instance = _load_json(fixture_path)
    except (OSError, json.JSONDecodeError) as exc:
        return (
            False,
            f"FAIL {name}: invalid JSON in {bucket} fixture {fixture_path.name}: {exc}",
        )

    try:
        validator.validate(instance)
    except referencing.exceptions.Unresolvable as exc:
        return False, f"FAIL {name}: unresolvable reference: {exc}"
    except ValidationError as exc:
        if expect_valid:
            return (
                False,
                f"FAIL {name}: valid fixture {fixture_path.name} rejected: {exc.message}",
            )
        return True, f"ok {name} invalid/{fixture_path.name} rejected"

    if not expect_valid:
        return (
            False,
            f"FAIL {name}: invalid fixture {fixture_path.name} unexpectedly validated",
        )
    return True, f"ok {name} valid/{fixture_path.name} accepted"


def _validate_single_schema(
    schema_dir: Path,
    schema_path: Path,
    registry: referencing.Registry[Any],
) -> tuple[bool, list[str]]:
    """Validate one schema file and all its fixtures."""
    name = schema_name(schema_path)
    try:
        raw_schema = _load_json(schema_path)
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"FAIL {name}: invalid JSON in {schema_path.name}: {exc}"]

    if not isinstance(raw_schema, (dict, bool)):
        return (
            False,
            [f"FAIL {name}: schema root must be a JSON object or boolean"],
        )

    try:
        validator_cls = validator_for(raw_schema)
        validator_cls.check_schema(raw_schema)
    except (SchemaError, TypeError, ValueError) as exc:
        return False, [f"FAIL {name}: invalid schema definition: {exc}"]

    if isinstance(raw_schema, dict):
        root_resource = referencing.jsonschema.DRAFT202012.create_resource(raw_schema)
        try:
            _validate_schema_keywords(
                raw_schema,
                registry.resolver_with_root(root_resource),
            )
        except (referencing.exceptions.Unresolvable, ValueError) as exc:
            return False, [f"FAIL {name}: {exc}"]

    validator = validator_cls(raw_schema, registry=registry)

    fixtures_root = schema_dir / "fixtures" / name
    valid_files = _list_json_files(fixtures_root / "valid")
    invalid_files = _list_json_files(fixtures_root / "invalid")

    if not valid_files:
        return (
            False,
            [f"FAIL {name}: missing valid fixtures in {fixtures_root / 'valid'}"],
        )
    if not invalid_files:
        return (
            False,
            [f"FAIL {name}: missing invalid fixtures in {fixtures_root / 'invalid'}"],
        )

    lines: list[str] = []
    for fixture_path in valid_files:
        ok, line = _validate_fixture(validator, name, fixture_path, expect_valid=True)
        if not ok:
            return False, [line]
        lines.append(line)

    for fixture_path in invalid_files:
        ok, line = _validate_fixture(validator, name, fixture_path, expect_valid=False)
        if not ok:
            return False, [line]
        lines.append(line)

    lines.append(
        f"PASS {name}: {len(valid_files)} valid, {len(invalid_files)} invalid fixture(s)"
    )
    return True, lines


def check_schemas(schema_dir: Path) -> int:
    """Validate all *.json schemas in schema_dir and return an exit code."""
    if not schema_dir.is_dir():
        print(
            f"error: schema directory does not exist: {schema_dir}",
            file=sys.stderr,
        )
        return 2

    registry, definitions_error = _load_definitions_registry(schema_dir / "definitions")
    if definitions_error is not None:
        print(definitions_error)
        return 1

    schema_files = _list_json_files(schema_dir)
    if not schema_files:
        print(f"schema-check: {schema_dir} is empty (no schemas found)")
        return 0

    passed = 0
    failed = 0
    for schema_path in schema_files:
        ok, lines = _validate_single_schema(schema_dir, schema_path, registry)
        for line in lines:
            print(line)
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
