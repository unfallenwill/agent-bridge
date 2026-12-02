package config

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func newTestStore(t *testing.T) (*FileStore, string) {
	t.Helper()
	dir := t.TempDir()
	return NewFileStore(dir, []string{"mcode", "codex"}, []string{"low", "medium"}), dir
}

func TestMissingConfig(t *testing.T) {
	store, dir := newTestStore(t)
	_, err := store.Load()
	if err == nil {
		t.Fatal("expected missing config error")
	}
	if want := filepath.Join(dir, ".yifang", "config.json"); !strings.Contains(err.Error(), want) {
		t.Fatalf("error = %q, want path %q", err, want)
	}
}

func TestSaveAndLoad(t *testing.T) {
	store, dir := newTestStore(t)
	cfg := Config{Agent: "codex", Effort: "low"}
	if err := store.Save(cfg); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join(dir, ".yifang", "config.json"))
	if err != nil {
		t.Fatal(err)
	}
	var stored Config
	if err := json.Unmarshal(raw, &stored); err != nil {
		t.Fatal(err)
	}
	if stored != cfg {
		t.Fatalf("stored = %+v, want %+v", stored, cfg)
	}
	loaded, err := store.Load()
	if err != nil {
		t.Fatal(err)
	}
	if loaded != cfg {
		t.Fatalf("loaded = %+v, want %+v", loaded, cfg)
	}
	entries, err := os.ReadDir(filepath.Join(dir, ".yifang"))
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		if strings.HasSuffix(entry.Name(), ".tmp") {
			t.Errorf("temporary file left behind: %s", entry.Name())
		}
	}
}

func TestLoadValidation(t *testing.T) {
	cases := []struct {
		name, content, want string
	}{
		{"invalid json", "{not json", "invalid JSON in config file"},
		{"trailing data", `{"agent":"codex","effort":"low"} trailing`, "invalid JSON in config file"},
		{"not object", "[]", "config file must contain a JSON object"},
		{"missing agent", `{"effort":"low"}`, "missing field 'agent' in config file"},
		{"bad agent", `{"agent":"nope","effort":"low"}`, "invalid agent value"},
		{"agent type", `{"agent":7,"effort":"low"}`, "invalid agent value"},
		{"bad effort", `{"agent":"codex","effort":"high"}`, "invalid effort value"},
		{"effort null", `{"agent":"codex","effort":null}`, "invalid effort value"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			store, dir := newTestStore(t)
			if err := os.MkdirAll(filepath.Join(dir, ".yifang"), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(dir, ".yifang", "config.json"), []byte(tc.content), 0o644); err != nil {
				t.Fatal(err)
			}
			_, err := store.Load()
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("error = %v, want %q", err, tc.want)
			}
			messages := Messages(err)
			if len(messages) == 0 || !strings.Contains(messages[0], tc.want) {
				t.Fatalf("messages = %v, want %q", messages, tc.want)
			}
		})
	}
}

func TestSaveRejectsInvalidConfig(t *testing.T) {
	store, dir := newTestStore(t)
	if err := store.Save(Config{Agent: "pi", Effort: "low"}); err == nil {
		t.Fatal("expected invalid agent error")
	}
	if _, err := os.Stat(filepath.Join(dir, ".yifang", "config.json")); err == nil {
		t.Fatal("invalid config should not be written")
	}
}
