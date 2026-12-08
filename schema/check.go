// Package schema provides JSON Schema validation entrypoints for Go parity.
package schema

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

func schemaName(filename string) string {
	if strings.HasSuffix(filename, ".schema.json") {
		return strings.TrimSuffix(filename, ".schema.json")
	}
	return strings.TrimSuffix(filename, ".json")
}

// Check inspects dir for *.json schema files and validates them.
// It returns nil when dir has no schemas; when schemas exist, it returns an
// explicit error until a Go JSON Schema library is wired in.
func Check(dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return fmt.Errorf("read schema directory %q: %w", dir, err)
	}

	var schemas []string
	for _, entry := range entries {
		name := entry.Name()
		if !strings.HasSuffix(name, ".json") {
			continue
		}
		if entry.IsDir() {
			continue
		}
		if entry.Type()&os.ModeSymlink != 0 {
			info, statErr := os.Stat(filepath.Join(dir, name))
			if statErr != nil || info.IsDir() {
				continue
			}
		}
		schemas = append(schemas, schemaName(name))
	}

	if len(schemas) == 0 {
		return nil
	}

	sort.Strings(schemas)
	return fmt.Errorf(
		"Go validator is not wired yet and needs a JSON Schema library (found %d schema(s): %s)",
		len(schemas),
		strings.Join(schemas, ", "),
	)
}
