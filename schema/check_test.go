package schema

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCheckEmptyDir(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, ".gitkeep"), nil, 0o600); err != nil {
		t.Fatalf("write .gitkeep: %v", err)
	}

	if err := Check(dir); err != nil {
		t.Fatalf("expected nil for empty schema dir, got: %v", err)
	}
}

func TestCheckWithSchemasReturnsNotWiredError(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "example.schema.json"), []byte(`{}`), 0o600); err != nil {
		t.Fatalf("write schema file: %v", err)
	}

	err := Check(dir)
	if err == nil {
		t.Fatal("expected error when schemas are present, got nil")
	}
	if !strings.Contains(err.Error(), "not wired yet") {
		t.Fatalf("expected error mentioning not wired yet, got: %v", err)
	}
	if !strings.Contains(err.Error(), "example") {
		t.Fatalf("expected error mentioning schema name 'example', got: %v", err)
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
