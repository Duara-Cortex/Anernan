"""Tests for scripts/schema_check.py."""

from __future__ import annotations

import json
from pathlib import Path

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


def test_empty_dir_passes(tmp_path: Path) -> None:
    """An empty schema directory passes with exit code 0."""
    assert schema_check.main([str(tmp_path)]) == 0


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
