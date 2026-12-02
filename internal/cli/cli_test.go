package cli

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/unfallenwill/yifang/internal/agent"
	"github.com/unfallenwill/yifang/internal/config"
	"github.com/unfallenwill/yifang/internal/process"
	"github.com/unfallenwill/yifang/internal/run"
)

type testStore struct {
	dir string
	cfg config.Config
	err error
}

func (s testStore) Path() string                 { return filepath.Join(s.dir, ".yifang", "config.json") }
func (s testStore) Load() (config.Config, error) { return s.cfg, s.err }
func (s testStore) Save(cfg config.Config) error { s.cfg = cfg; return nil }

type testRunner struct {
	paths map[string]string
	run   func(context.Context, process.Command) (process.Result, error)
}

func (r testRunner) LookPath(name string) (string, bool) {
	path, ok := r.paths[name]
	return path, ok
}
func (r testRunner) Prepare(args []string) []string { return args }
func (r testRunner) Run(ctx context.Context, cmd process.Command) (process.Result, error) {
	if r.run == nil {
		return process.Result{}, nil
	}
	return r.run(ctx, cmd)
}

func allPaths() map[string]string {
	return map[string]string{
		"mcode": "/bin/mcode", "codex": "/bin/codex", "claude": "/bin/claude", "qoder": "/bin/qoder",
		"pi": "/bin/pi", "codebuddy": "/bin/codebuddy",
	}
}

func runCLI(args []string, deps Dependencies) (int, string, string) {
	var stdout, stderr bytes.Buffer
	deps.Stdout = &stdout
	deps.Stderr = &stderr
	code := Run(args, deps)
	return code, stdout.String(), stderr.String()
}

func TestStatusUsesInjectedStore(t *testing.T) {
	dir := t.TempDir()
	store := config.NewFileStore(dir, []string{"mcode", "codex"}, []string{"low", "medium"})
	code, stdout, stderr := runCLI([]string{"status"}, Dependencies{
		Store: store, Runner: testRunner{paths: allPaths()},
	})
	if code != run.ExitOK {
		t.Fatalf("code = %d, stderr = %s", code, stderr)
	}
	var payload statusOutput
	if err := json.Unmarshal([]byte(stdout), &payload); err != nil {
		t.Fatal(err)
	}
	if payload.Initialized || payload.Config != nil || len(payload.Errors) == 0 {
		t.Fatalf("payload = %+v", payload)
	}
	if payload.Path != filepath.Join(dir, ".yifang", "config.json") {
		t.Fatalf("path = %s", payload.Path)
	}
}

func TestConfigSetAndStatusRoundTrip(t *testing.T) {
	dir := t.TempDir()
	store := config.NewFileStore(dir, []string{"mcode", "codex"}, []string{"low", "medium"})
	code, stdout, stderr := runCLI([]string{"config", "set", "--agent", "codex", "--effort", "low"}, Dependencies{
		Store: store, Runner: testRunner{paths: allPaths()},
	})
	if code != run.ExitOK {
		t.Fatalf("code = %d, stderr = %s", code, stderr)
	}
	var set configSetOutput
	if err := json.Unmarshal([]byte(stdout), &set); err != nil {
		t.Fatal(err)
	}
	if !set.OK || set.Config.Agent != "codex" || set.Config.Effort != "low" {
		t.Fatalf("set = %+v", set)
	}
	code, stdout, stderr = runCLI([]string{"status"}, Dependencies{Store: store, Runner: testRunner{paths: allPaths()}})
	if code != run.ExitOK {
		t.Fatalf("code = %d, stderr = %s", code, stderr)
	}
	var status statusOutput
	if err := json.Unmarshal([]byte(stdout), &status); err != nil {
		t.Fatal(err)
	}
	if !status.Initialized || status.Config == nil || status.Config.Agent != "codex" {
		t.Fatalf("status = %+v", status)
	}
}

func TestListNoModels(t *testing.T) {
	code, stdout, stderr := runCLI([]string{"list", "--no-models"}, Dependencies{
		Store: testStore{err: errors.New("missing")}, Runner: testRunner{paths: allPaths()},
	})
	if code != run.ExitOK {
		t.Fatalf("code = %d, stderr = %s", code, stderr)
	}
	var rows []listOutput
	if err := json.Unmarshal([]byte(stdout), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 6 || rows[0].Agent != "mcode" || rows[5].Agent != "codebuddy" {
		t.Fatalf("rows = %+v", rows)
	}
	for _, row := range rows {
		if row.Models != nil || row.ModelsError != nil {
			t.Errorf("row should not probe models: %+v", row)
		}
	}
}

func TestRunSuccess(t *testing.T) {
	dir := t.TempDir()
	brief := filepath.Join(dir, "brief.md")
	if err := os.WriteFile(brief, []byte("go\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runner := testRunner{
		paths: allPaths(),
		run: func(context.Context, process.Command) (process.Result, error) {
			return process.Result{Stdout: `{"result":"done","session_id":"s-42"}`}, nil
		},
	}
	code, stdout, stderr := runCLI([]string{"run", "--agent", "claude", "--effort", "medium", "--brief", brief, "--cwd", dir}, Dependencies{
		Store: testStore{dir: dir, err: errors.New("missing")}, Runner: runner,
	})
	if code != run.ExitOK {
		t.Fatalf("code = %d, stderr = %s", code, stderr)
	}
	var payload completedOutput
	if err := json.Unmarshal([]byte(stdout), &payload); err != nil {
		t.Fatal(err)
	}
	if payload.FinalMessage != "done" || payload.SessionID == nil || *payload.SessionID != "s-42" {
		t.Fatalf("payload = %+v", payload)
	}
}

func TestRunValidationAndUnsupported(t *testing.T) {
	dir := t.TempDir()
	brief := filepath.Join(dir, "brief.md")
	if err := os.WriteFile(brief, []byte("go\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	code, _, _ := runCLI([]string{"run", "--agent", "codex", "--effort", "low", "--brief", filepath.Join(dir, "missing.md"), "--cwd", dir}, Dependencies{
		Store: testStore{dir: dir, err: errors.New("missing")}, Runner: testRunner{paths: allPaths()},
	})
	if code != run.ExitBadArgs {
		t.Fatalf("missing brief code = %d", code)
	}
	code, stdout, _ := runCLI([]string{"run", "--agent", "mcode", "--effort", "low", "--permission", "readonly", "--brief", brief, "--cwd", dir}, Dependencies{
		Store: testStore{dir: dir, err: errors.New("missing")}, Runner: testRunner{paths: allPaths()},
	})
	if code != run.ExitUnsupported || !strings.Contains(stdout, `"unsupported"`) {
		t.Fatalf("code = %d stdout = %s", code, stdout)
	}
}

func TestInvalidArgumentsReturnBadArgs(t *testing.T) {
	cases := [][]string{
		{},
		{"run", "--timeout", "soon"},
		{"status", "unexpected"},
		{"list", "--unknown"},
	}
	for _, args := range cases {
		code, _, stderr := runCLI(args, Dependencies{Store: testStore{}, Runner: testRunner{paths: allPaths()}})
		if code != run.ExitBadArgs {
			t.Errorf("%v: code = %d, want %d", args, code, run.ExitBadArgs)
		}
		if stderr == "" {
			t.Errorf("%v: expected an error message", args)
		}
	}
}

func TestConfigSetRejectsInvalidValuesAsJSON(t *testing.T) {
	dir := t.TempDir()
	store := config.NewFileStore(dir, []string{"mcode", "codex"}, []string{"low", "medium"})
	code, stdout, stderr := runCLI([]string{"config", "set", "--agent", "pi", "--effort", "low"}, Dependencies{
		Store: store, Runner: testRunner{paths: allPaths()},
	})
	if code != run.ExitBadArgs {
		t.Fatalf("code = %d, stderr = %s", code, stderr)
	}
	var payload failureOutput
	if err := json.Unmarshal([]byte(stdout), &payload); err != nil {
		t.Fatal(err)
	}
	if payload.ExitCode != run.ExitBadArgs || payload.ErrorCategory != "bad_args" {
		t.Fatalf("payload = %+v", payload)
	}
}

func TestHelpPages(t *testing.T) {
	sections := []string{"NAME", "SYNOPSIS", "DESCRIPTION", "OPTIONS", "EXAMPLES", "EXIT STATUS", "SEE ALSO"}
	pages := map[string][]string{
		"--help": {"run", "list", "status", "config"},
		"run":    {"--resume", "session_id", "--permission", "--dry-run", "--timeout", "--no-verify-tools", "--brief", "--cwd", "--model", "--effort", "--agent", "workspace", "readonly", "full", "isolated environment", "explicit", "config.json"},
		"list":   {"supported", "--no-models", "no child process is started"},
		"status": {"initialized", "path", "config", "errors"},
	}
	for command, required := range pages {
		args := []string{command, "--help"}
		if command == "--help" {
			args = []string{"--help"}
		}
		code, stdout, stderr := runCLI(args, Dependencies{Store: testStore{}, Runner: testRunner{paths: allPaths()}})
		if code != run.ExitOK {
			t.Fatalf("%s code = %d stderr = %s", command, code, stderr)
		}
		for _, section := range sections {
			if !strings.Contains(stdout, section) {
				t.Errorf("%s missing %s", command, section)
			}
		}
		for _, token := range required {
			if !strings.Contains(stdout, token) {
				t.Errorf("%s missing %q", command, token)
			}
		}
	}
}

func TestGoldenDryRun(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("testdata", "dry_run.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Case          string   `json:"case"`
		Argv          []string `json:"argv"`
		ExitCode      int      `json:"exit_code"`
		ErrorCategory *string  `json:"error_category"`
		Args          []string `json:"args"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) != 18 {
		t.Fatalf("cases = %d", len(cases))
	}
	registry, _ := agent.DefaultRegistry()
	for _, tc := range cases {
		t.Run(tc.Case, func(t *testing.T) {
			workdir := t.TempDir()
			brief := filepath.Join(workdir, "brief.md")
			if err := os.WriteFile(brief, []byte("do the thing\n"), 0o644); err != nil {
				t.Fatal(err)
			}
			args := append([]string{"run"}, tc.Argv...)
			args = append(args, "--brief", brief, "--cwd", workdir, "--dry-run")
			code, stdout, stderr := runCLI(args, Dependencies{
				Registry: registry, Store: testStore{dir: workdir, err: errors.New("missing")},
				Runner: testRunner{paths: allPaths()},
			})
			if code != tc.ExitCode {
				t.Fatalf("code = %d, want %d (stderr %s)", code, tc.ExitCode, stderr)
			}
			var payload map[string]any
			if err := json.Unmarshal([]byte(stdout), &payload); err != nil {
				t.Fatal(err)
			}
			category, _ := payload["error_category"].(string)
			if tc.ErrorCategory == nil {
				if _, present := payload["error_category"]; present {
					t.Fatalf("unexpected error_category %q", category)
				}
			} else if category != *tc.ErrorCategory {
				t.Fatalf("error_category = %q, want %q", category, *tc.ErrorCategory)
			}
			if tc.Args == nil {
				return
			}
			commandAny := payload["command"].([]any)
			tokens := make([]string, len(commandAny))
			for i, item := range commandAny {
				tokens[i] = strings.ReplaceAll(item.(string), workdir, "<cwd>")
			}
			tokens = stripExecutable(tokens)
			if strings.Join(tokens, "\x00") != strings.Join(tc.Args, "\x00") {
				t.Fatalf("argv = %v, want %v", tokens, tc.Args)
			}
			if _, present := payload["session_id"]; !present || payload["session_id"] != nil {
				t.Fatalf("session_id = %v", payload["session_id"])
			}
		})
	}
}

func stripExecutable(command []string) []string {
	if len(command) >= 4 && strings.ToLower(filepath.Base(command[0])) == "cmd.exe" && command[1] == "/d" && command[2] == "/c" {
		return command[4:]
	}
	if len(command) == 0 {
		return command
	}
	return command[1:]
}
