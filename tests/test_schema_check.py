"""Tests for scripts/schema_check.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import schema_check


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _sample_schema() -> dict[str, object]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["id"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
        },
        "additionalProperties": False,
    }


def test_empty_dir_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An empty schema directory passes with exit code 0 and parity message."""
    assert schema_check.main([str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert captured.out == f"schema-check: {tmp_path} is empty (no schemas found)\n"


def test_missing_dir_returns_two(tmp_path: Path) -> None:
    """A nonexistent schema directory exits with code 2."""
    missing = tmp_path / "does-not-exist"
    assert schema_check.main([str(missing)]) == 2


def test_valid_schema_with_good_fixtures_passes(tmp_path: Path) -> None:
    """A valid schema with valid and invalid fixtures passes."""
    _write_json(tmp_path / "event.schema.json", _sample_schema())
    _write_json(tmp_path / "fixtures" / "event" / "valid" / "ok.json", {"id": "abc"})
    _write_json(tmp_path / "fixtures" / "event" / "invalid" / "empty.json", {})

    assert schema_check.main([str(tmp_path)]) == 0


def test_broken_json_fails(tmp_path: Path) -> None:
    """Malformed JSON in a schema file fails with exit code 1."""
    (tmp_path / "broken.schema.json").write_text("{not valid json", encoding="utf-8")
    _write_json(tmp_path / "fixtures" / "broken" / "valid" / "ok.json", {"id": "a"})
    _write_json(tmp_path / "fixtures" / "broken" / "invalid" / "bad.json", {})

    assert schema_check.main([str(tmp_path)]) == 1


def test_invalid_schema_definition_fails(tmp_path: Path) -> None:
    """Valid JSON that is an invalid JSON Schema (e.g. type: 5) fails."""
    _write_json(tmp_path / "bad.json", {"type": 5})
    _write_json(tmp_path / "fixtures" / "bad" / "valid" / "ok.json", {"id": "a"})
    _write_json(tmp_path / "fixtures" / "bad" / "invalid" / "bad.json", {})

    assert schema_check.main([str(tmp_path)]) == 1


def test_valid_fixture_rejected_fails(tmp_path: Path) -> None:
    """A fixture in valid/ that fails schema validation causes failure."""
    _write_json(tmp_path / "event.schema.json", _sample_schema())
    _write_json(tmp_path / "fixtures" / "event" / "valid" / "bad.json", {"id": 123})
    _write_json(tmp_path / "fixtures" / "event" / "invalid" / "empty.json", {})

    assert schema_check.main([str(tmp_path)]) == 1


def test_invalid_fixture_validated_fails(tmp_path: Path) -> None:
    """A fixture in invalid/ that passes schema validation causes failure."""
    _write_json(tmp_path / "event.schema.json", _sample_schema())
    _write_json(tmp_path / "fixtures" / "event" / "valid" / "ok.json", {"id": "abc"})
    _write_json(
        tmp_path / "fixtures" / "event" / "invalid" / "actually_ok.json",
        {"id": "xyz"},
    )

    assert schema_check.main([str(tmp_path)]) == 1


def test_missing_fixtures_fail(tmp_path: Path) -> None:
    """Schemas without both valid and invalid fixtures fail."""
    _write_json(tmp_path / "event.schema.json", _sample_schema())
    assert schema_check.main([str(tmp_path)]) == 1

    _write_json(tmp_path / "fixtures" / "event" / "valid" / "ok.json", {"id": "abc"})
    assert schema_check.main([str(tmp_path)]) == 1


def test_ref_into_definitions_passes(tmp_path: Path) -> None:
    """A schema resolving $ref into definitions/ via URN $id passes."""
    _write_json(
        tmp_path / "definitions" / "common.json",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "urn:anernan:schema:definitions.common",
            "$defs": {
                "code": {"type": "string", "pattern": "^[a-z]{3}$"},
            },
        },
    )
    _write_json(
        tmp_path / "item.schema.json",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "urn:anernan:schema:item",
            "type": "object",
            "required": ["code"],
            "properties": {
                "code": {"$ref": "urn:anernan:schema:definitions.common#/$defs/code"},
            },
            "additionalProperties": False,
        },
    )
    _write_json(tmp_path / "fixtures" / "item" / "valid" / "ok.json", {"code": "abc"})
    _write_json(
        tmp_path / "fixtures" / "item" / "invalid" / "bad.json", {"code": "123"}
    )

    assert schema_check.main([str(tmp_path)]) == 0


def test_ref_to_unknown_definition_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A schema referencing an unknown external definition fails without network access."""
    _write_json(
        tmp_path / "item.schema.json",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "urn:anernan:schema:item",
            "type": "object",
            "properties": {
                "code": {"$ref": "urn:anernan:schema:definitions.missing#/$defs/code"},
            },
            "additionalProperties": False,
        },
    )
    _write_json(tmp_path / "fixtures" / "item" / "valid" / "ok.json", {})
    _write_json(tmp_path / "fixtures" / "item" / "invalid" / "bad.json", {"extra": 1})

    assert schema_check.main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "FAIL item:" in captured.out


def test_definitions_without_absolute_id_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A definition file in definitions/ without an absolute $id fails."""
    _write_json(
        tmp_path / "definitions" / "bad.json",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "definitions/bad.json",
            "$defs": {"x": {"type": "string"}},
        },
    )
    _write_json(tmp_path / "event.schema.json", _sample_schema())
    _write_json(tmp_path / "fixtures" / "event" / "valid" / "ok.json", {"id": "abc"})
    _write_json(tmp_path / "fixtures" / "event" / "invalid" / "empty.json", {})

    assert schema_check.main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "FAIL definitions/bad.json:" in captured.out


def test_real_repo_schemas_pass() -> None:
    """The repository schema/ directory passes all schema and fixture checks."""
    repo_schema_dir = Path(__file__).resolve().parent.parent / "schema"
    assert schema_check.main([str(repo_schema_dir)]) == 0
