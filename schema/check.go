// Package schema provides JSON Schema validation entrypoints for Go parity.
package schema

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/google/jsonschema-go/jsonschema"
)

func schemaName(filename string) string {
	if strings.HasSuffix(filename, ".schema.json") {
		return strings.TrimSuffix(filename, ".schema.json")
	}
	return strings.TrimSuffix(filename, ".json")
}

func listJSONFiles(dir string) ([]string, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}

	var files []string
	for _, entry := range entries {
		name := entry.Name()
		if !strings.HasSuffix(name, ".json") || entry.IsDir() {
			continue
		}
		if entry.Type()&os.ModeSymlink != 0 {
			info, statErr := os.Stat(filepath.Join(dir, name))
			if statErr != nil || info.IsDir() {
				continue
			}
		}
		files = append(files, name)
	}
	sort.Strings(files)
	return files, nil
}

func listFixtures(dir string) []string {
	files, err := listJSONFiles(dir)
	if err != nil {
		return nil
	}
	return files
}

func isAbsoluteURI(raw string) bool {
	if raw == "" {
		return false
	}
	u, err := url.Parse(raw)
	if err != nil {
		return false
	}
	return u.IsAbs() && u.Fragment == ""
}

type definitionRecord struct {
	label string
	id    string
	data  []byte
}

func loadDefinitionsLoader(definitionsDir string) (func(*url.URL) (*jsonschema.Schema, error), string) {
	definitionsData := make(map[string][]byte)
	loader := func(u *url.URL) (*jsonschema.Schema, error) {
		clean := *u
		clean.Fragment = ""
		clean.RawFragment = ""
		raw, ok := definitionsData[clean.String()]
		if !ok {
			return nil, fmt.Errorf("reference %q not found in local schema registry", clean.String())
		}
		var loaded jsonschema.Schema
		if err := json.Unmarshal(raw, &loaded); err != nil {
			return nil, err
		}
		return &loaded, nil
	}

	info, err := os.Stat(definitionsDir)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return loader, ""
		}
		return loader, fmt.Sprintf("FAIL definitions: %v", err)
	}
	if !info.IsDir() {
		return loader, fmt.Sprintf("FAIL definitions: %s exists and is not a directory", definitionsDir)
	}

	files, err := listJSONFiles(definitionsDir)
	if err != nil {
		return loader, fmt.Sprintf("FAIL definitions: %v", err)
	}

	var records []definitionRecord
	for _, fname := range files {
		label := "definitions/" + fname
		data, readErr := os.ReadFile(filepath.Join(definitionsDir, fname))
		if readErr != nil {
			return loader, fmt.Sprintf("FAIL %s: %v", label, readErr)
		}

		var rawObj map[string]any
		if unmarshalErr := json.Unmarshal(data, &rawObj); unmarshalErr != nil || rawObj == nil {
			return loader, fmt.Sprintf("FAIL %s: definition root must be a valid JSON object", label)
		}

		idVal, ok := rawObj["$id"].(string)
		if !ok || !isAbsoluteURI(idVal) {
			return loader, fmt.Sprintf("FAIL %s: definition must define an absolute $id without a fragment", label)
		}

		if _, exists := definitionsData[idVal]; exists {
			return loader, fmt.Sprintf("FAIL %s: duplicate $id %s", label, idVal)
		}

		var s jsonschema.Schema
		if unmarshalErr := json.Unmarshal(data, &s); unmarshalErr != nil {
			return loader, fmt.Sprintf("FAIL %s: invalid schema definition: %v", label, unmarshalErr)
		}

		definitionsData[idVal] = data
		records = append(records, definitionRecord{label: label, id: idVal, data: data})
	}

	for _, rec := range records {
		var s jsonschema.Schema
		if unmarshalErr := json.Unmarshal(rec.data, &s); unmarshalErr != nil {
			return loader, fmt.Sprintf("FAIL %s: invalid schema definition: %v", rec.label, unmarshalErr)
		}
		if _, resolveErr := s.Resolve(&jsonschema.ResolveOptions{Loader: loader}); resolveErr != nil {
			return loader, fmt.Sprintf("FAIL %s: %v", rec.label, resolveErr)
		}
	}

	return loader, ""
}

func validateFixture(
	rs *jsonschema.Resolved,
	name string,
	fixturePath string,
	fname string,
	expectValid bool,
) (bool, string) {
	bucket := "valid"
	if !expectValid {
		bucket = "invalid"
	}

	data, err := os.ReadFile(fixturePath)
	if err != nil {
		return false, fmt.Sprintf("FAIL %s: read %s fixture %s: %v", name, bucket, fname, err)
	}

	var instance any
	if err := json.Unmarshal(data, &instance); err != nil {
		return false, fmt.Sprintf("FAIL %s: invalid JSON in %s fixture %s: %v", name, bucket, fname, err)
	}

	err = rs.Validate(instance)
	if expectValid {
		if err != nil {
			return false, fmt.Sprintf("FAIL %s: valid fixture %s rejected: %v", name, fname, err)
		}
		return true, fmt.Sprintf("ok %s valid/%s accepted", name, fname)
	}

	if err == nil {
		return false, fmt.Sprintf("FAIL %s: invalid fixture %s unexpectedly validated", name, fname)
	}
	return true, fmt.Sprintf("ok %s invalid/%s rejected", name, fname)
}

func validateSingleSchema(
	schemaDir string,
	filename string,
	loader func(*url.URL) (*jsonschema.Schema, error),
) (bool, []string) {
	name := schemaName(filename)
	data, err := os.ReadFile(filepath.Join(schemaDir, filename))
	if err != nil {
		return false, []string{fmt.Sprintf("FAIL %s: read %s: %v", name, filename, err)}
	}

	var s jsonschema.Schema
	if err := json.Unmarshal(data, &s); err != nil {
		return false, []string{fmt.Sprintf("FAIL %s: invalid schema in %s: %v", name, filename, err)}
	}

	rs, err := s.Resolve(&jsonschema.ResolveOptions{Loader: loader})
	if err != nil {
		return false, []string{fmt.Sprintf("FAIL %s: resolve schema: %v", name, err)}
	}

	fixturesRoot := filepath.Join(schemaDir, "fixtures", name)
	validDir := filepath.Join(fixturesRoot, "valid")
	invalidDir := filepath.Join(fixturesRoot, "invalid")
	validFiles := listFixtures(validDir)
	invalidFiles := listFixtures(invalidDir)

	if len(validFiles) == 0 {
		return false, []string{fmt.Sprintf("FAIL %s: missing valid fixtures in %s", name, validDir)}
	}
	if len(invalidFiles) == 0 {
		return false, []string{fmt.Sprintf("FAIL %s: missing invalid fixtures in %s", name, invalidDir)}
	}

	var lines []string
	for _, fname := range validFiles {
		ok, line := validateFixture(rs, name, filepath.Join(validDir, fname), fname, true)
		if !ok {
			return false, []string{line}
		}
		lines = append(lines, line)
	}

	for _, fname := range invalidFiles {
		ok, line := validateFixture(rs, name, filepath.Join(invalidDir, fname), fname, false)
		if !ok {
			return false, []string{line}
		}
		lines = append(lines, line)
	}

	lines = append(lines, fmt.Sprintf("PASS %s: %d valid, %d invalid fixture(s)", name, len(validFiles), len(invalidFiles)))
	return true, lines
}

// CheckWriter validates all *.json schemas in dir and writes the parity report to w.
// It returns an error wrapping os.ErrNotExist when dir does not exist, and nil
// when dir contains no schemas or when all schemas and fixtures pass.
func CheckWriter(dir string, w io.Writer) error {
	schemaFiles, err := listJSONFiles(dir)
	if err != nil {
		return fmt.Errorf("read schema directory %q: %w", dir, err)
	}

	loader, definitionsErr := loadDefinitionsLoader(filepath.Join(dir, "definitions"))
	if definitionsErr != "" {
		fmt.Fprintln(w, definitionsErr)
		return errors.New(definitionsErr)
	}

	if len(schemaFiles) == 0 {
		fmt.Fprintf(w, "schema-check: %s is empty (no schemas found)\n", dir)
		return nil
	}

	passed := 0
	failed := 0
	for _, filename := range schemaFiles {
		ok, lines := validateSingleSchema(dir, filename, loader)
		for _, line := range lines {
			fmt.Fprintln(w, line)
		}
		if ok {
			passed++
		} else {
			failed++
		}
	}

	fmt.Fprintf(w, "Summary: %d passed, %d failed (%d schema(s))\n", passed, failed, len(schemaFiles))
	if failed > 0 {
		return fmt.Errorf("%d schema(s) failed validation", failed)
	}
	return nil
}

// Check inspects dir for *.json schema files and validates them and their fixtures.
// It returns nil when dir has no schemas or when all checks pass.
func Check(dir string) error {
	return CheckWriter(dir, io.Discard)
}
