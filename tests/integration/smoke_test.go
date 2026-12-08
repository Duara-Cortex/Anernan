//go:build integration

package integration

import (
	"net"
	"os"
	"strings"
	"testing"
	"time"
)

const (
	dialTimeout  = 5 * time.Second
	retryBudget  = 30 * time.Second
	retryBackoff = 500 * time.Millisecond
)

// TestHarness verifies that the integration-tagged test suite builds and runs.
func TestHarness(t *testing.T) {
	t.Log("integration test harness ran")
}

// TestBackends verifies TCP reachability of backends listed in INTEGRATION_BACKENDS.
func TestBackends(t *testing.T) {
	raw, ok := os.LookupEnv("INTEGRATION_BACKENDS")
	if !ok || strings.TrimSpace(raw) == "" {
		t.Fatal("INTEGRATION_BACKENDS must be set and non-empty (use 'none' when no backends are running)")
	}

	trimmed := strings.TrimSpace(raw)
	if trimmed == "none" {
		t.Log("no backends requested (INTEGRATION_BACKENDS=none)")
		return
	}

	for _, entry := range strings.Split(trimmed, ",") {
		entry = strings.TrimSpace(entry)
		name, addr, found := strings.Cut(entry, "=")
		name = strings.TrimSpace(name)
		addr = strings.TrimSpace(addr)
		if !found || name == "" || addr == "" {
			t.Fatalf("invalid INTEGRATION_BACKENDS entry %q: expected name=host:port", entry)
		}

		t.Run(name, func(t *testing.T) {
			deadline := time.Now().Add(retryBudget)
			var lastErr error
			for {
				conn, err := net.DialTimeout("tcp", addr, dialTimeout)
				if err == nil {
					_ = conn.Close()
					t.Logf("connected to %s at %s", name, addr)
					return
				}
				lastErr = err
				if time.Now().After(deadline) {
					t.Fatalf("failed to connect to %s at %s within %s: %v", name, addr, retryBudget, lastErr)
				}
				time.Sleep(retryBackoff)
			}
		})
	}
}
