package schema

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writeJSONFixture(t *testing.T, path string, payload any) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatalf("mkdir %s: %v", path, err)
	}
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatalf("marshal %s: %v", path, err)
	}
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatalf("write %s: %v", path, err)
	}
}

func sampleSchemaMap() map[string]any {
	return map[string]any{
		"$schema": "https://json-schema.org/draft/2020-12/schema",
		"type":    "object",
		"required": []string{
			"id",
		},
		"properties": map[string]any{
			"id": map[string]any{
				"type":      "string",
				"minLength": 1,
			},
		},
		"additionalProperties": false,
	}
}

func TestCheckEmptyDir(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, ".gitkeep"), nil, 0o600); err != nil {
		t.Fatalf("write .gitkeep: %v", err)
	}

	var buf bytes.Buffer
	if err := CheckWriter(dir, &buf); err != nil {
		t.Fatalf("expected nil for empty schema dir, got: %v", err)
	}
	want := fmt.Sprintf("schema-check: %s is empty (no schemas found)\n", dir)
	if buf.String() != want {
		t.Fatalf("expected %q, got %q", want, buf.String())
	}
}

func TestCheckMissingDir(t *testing.T) {
	missing := filepath.Join(t.TempDir(), "does-not-exist")
	err := Check(missing)
	if err == nil {
		t.Fatal("expected error for missing directory, got nil")
	}
	if !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expected os.ErrNotExist, got: %v", err)
	}
}

func TestCheckPassingSchema(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "event.schema.json"), sampleSchemaMap())
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "valid", "ok.json"), map[string]any{"id": "abc"})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "invalid", "empty.json"), map[string]any{})

	var buf bytes.Buffer
	if err := CheckWriter(dir, &buf); err != nil {
		t.Fatalf("expected passing schema to succeed, got: %v", err)
	}
	out := buf.String()
	if !strings.Contains(out, "PASS event: 1 valid, 1 invalid fixture(s)") {
		t.Fatalf("unexpected output: %s", out)
	}
}

func TestCheckValidFixtureRejected(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "event.schema.json"), sampleSchemaMap())
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "valid", "bad.json"), map[string]any{"id": 123})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "invalid", "empty.json"), map[string]any{})

	if err := Check(dir); err == nil {
		t.Fatal("expected error when valid fixture is rejected, got nil")
	}
}

func TestCheckInvalidFixtureAccepted(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "event.schema.json"), sampleSchemaMap())
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "valid", "ok.json"), map[string]any{"id": "abc"})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "invalid", "actually_ok.json"), map[string]any{"id": "xyz"})

	if err := Check(dir); err == nil {
		t.Fatal("expected error when invalid fixture is accepted, got nil")
	}
}

func TestCheckMissingFixtures(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "event.schema.json"), sampleSchemaMap())

	if err := Check(dir); err == nil {
		t.Fatal("expected error when fixtures are missing, got nil")
	}

	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "valid", "ok.json"), map[string]any{"id": "abc"})
	if err := Check(dir); err == nil {
		t.Fatal("expected error when invalid fixtures are missing, got nil")
	}
}

func TestCheckMalformedSchema(t *testing.T) {
	t.Run("broken JSON", func(t *testing.T) {
		dir := t.TempDir()
		if err := os.WriteFile(filepath.Join(dir, "broken.schema.json"), []byte("{not valid json"), 0o600); err != nil {
			t.Fatalf("write broken schema: %v", err)
		}
		writeJSONFixture(t, filepath.Join(dir, "fixtures", "broken", "valid", "ok.json"), map[string]any{"id": "a"})
		writeJSONFixture(t, filepath.Join(dir, "fixtures", "broken", "invalid", "bad.json"), map[string]any{})

		if err := Check(dir); err == nil {
			t.Fatal("expected error for broken JSON schema, got nil")
		}
	})

	t.Run("invalid keyword", func(t *testing.T) {
		dir := t.TempDir()
		writeJSONFixture(t, filepath.Join(dir, "bad.json"), map[string]any{"type": 5})
		writeJSONFixture(t, filepath.Join(dir, "fixtures", "bad", "valid", "ok.json"), map[string]any{"id": "a"})
		writeJSONFixture(t, filepath.Join(dir, "fixtures", "bad", "invalid", "bad.json"), map[string]any{})

		if err := Check(dir); err == nil {
			t.Fatal("expected error for invalid schema keyword, got nil")
		}
	})
}

func TestCheckRefIntoDefinitions(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "definitions", "common.json"), map[string]any{
		"$schema": "https://json-schema.org/draft/2020-12/schema",
		"$id":     "urn:anernan:schema:definitions.common",
		"$defs": map[string]any{
			"code": map[string]any{
				"type":    "string",
				"pattern": "^[a-z]{3}$",
			},
		},
	})
	writeJSONFixture(t, filepath.Join(dir, "item.schema.json"), map[string]any{
		"$schema":  "https://json-schema.org/draft/2020-12/schema",
		"$id":      "urn:anernan:schema:item",
		"type":     "object",
		"required": []string{"code"},
		"properties": map[string]any{
			"code": map[string]any{"$ref": "urn:anernan:schema:definitions.common#/$defs/code"},
		},
		"additionalProperties": false,
	})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "item", "valid", "ok.json"), map[string]any{"code": "abc"})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "item", "invalid", "bad.json"), map[string]any{"code": "123"})

	if err := Check(dir); err != nil {
		t.Fatalf("expected $ref into definitions/ to pass, got: %v", err)
	}
}

func TestCheckRefToUnknownDefinitionFails(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "item.schema.json"), map[string]any{
		"$schema": "https://json-schema.org/draft/2020-12/schema",
		"$id":     "urn:anernan:schema:item",
		"type":    "object",
		"properties": map[string]any{
			"code": map[string]any{"$ref": "urn:anernan:schema:definitions.missing#/$defs/code"},
		},
		"additionalProperties": false,
	})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "item", "valid", "ok.json"), map[string]any{})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "item", "invalid", "bad.json"), map[string]any{"extra": 1})

	var buf bytes.Buffer
	if err := CheckWriter(dir, &buf); err == nil {
		t.Fatal("expected error for $ref to unknown definition, got nil")
	}
	if !strings.Contains(buf.String(), "FAIL item:") {
		t.Fatalf("expected FAIL item line, got: %s", buf.String())
	}
}

func TestCheckDefinitionsWithoutAbsoluteIDFails(t *testing.T) {
	dir := t.TempDir()
	writeJSONFixture(t, filepath.Join(dir, "definitions", "bad.json"), map[string]any{
		"$schema": "https://json-schema.org/draft/2020-12/schema",
		"$id":     "definitions/bad.json",
		"$defs": map[string]any{
			"x": map[string]any{"type": "string"},
		},
	})
	writeJSONFixture(t, filepath.Join(dir, "event.schema.json"), sampleSchemaMap())
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "valid", "ok.json"), map[string]any{"id": "abc"})
	writeJSONFixture(t, filepath.Join(dir, "fixtures", "event", "invalid", "empty.json"), map[string]any{})

	var buf bytes.Buffer
	if err := CheckWriter(dir, &buf); err == nil {
		t.Fatal("expected error for definitions file without absolute $id, got nil")
	}
	if !strings.Contains(buf.String(), "FAIL definitions/bad.json:") {
		t.Fatalf("expected FAIL definitions/bad.json line, got: %s", buf.String())
	}
}

func TestCheckRealRepoSchemas(t *testing.T) {
	if err := Check("."); err != nil {
		t.Fatalf("expected real repo schema/ directory to pass, got: %v", err)
	}
}
