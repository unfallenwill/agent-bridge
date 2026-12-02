package run

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/unfallenwill/yifang/internal/agent"
	"github.com/unfallenwill/yifang/internal/config"
	"github.com/unfallenwill/yifang/internal/process"
)

type fakeStore struct {
	cfg config.Config
	err error
}

func (s fakeStore) Path() string                 { return "/tmp/.yifang/config.json" }
func (s fakeStore) Load() (config.Config, error) { return s.cfg, s.err }
func (s fakeStore) Save(config.Config) error     { return nil }

type fakeRunner struct {
	paths map[string]string
	run   func(context.Context, process.Command) (process.Result, error)
}

type extensionAdapter struct{}

func (extensionAdapter) Name() string                      { return "extension" }
func (extensionAdapter) Runnable() bool                    { return true }
func (extensionAdapter) ModelsSource() string              { return "extension models" }
func (extensionAdapter) ExtractFinalMessage(string) string { return "extension done" }
func (extensionAdapter) ExtractSessionID(string) string    { return "extension-session" }
func (extensionAdapter) ProbeCommand() []string            { return []string{"extension", "models"} }
func (extensionAdapter) ParseModels(string) ([]string, error) {
	return []string{"extension-model"}, nil
}
func (extensionAdapter) BuildCommand(spec agent.CommandSpec) ([]string, error) {
	return []string{"extension", "run", "--cwd", spec.CWD}, nil
}

func (r fakeRunner) LookPath(name string) (string, bool) {
	path, ok := r.paths[name]
	return path, ok
}
func (r fakeRunner) Prepare(args []string) []string { return args }
func (r fakeRunner) Run(ctx context.Context, cmd process.Command) (process.Result, error) {
	if r.run == nil {
		return process.Result{}, nil
	}
	return r.run(ctx, cmd)
}

func newService(t *testing.T) (*Service, string, string) {
	t.Helper()
	registry, err := agent.DefaultRegistry()
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	brief := filepath.Join(dir, "brief.md")
	if err := os.WriteFile(brief, []byte("go\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	return &Service{
		Registry: registry,
		Config:   fakeStore{err: errors.New("missing config")},
		Runner: fakeRunner{paths: map[string]string{
			"mcode": "/bin/mcode", "codex": "/bin/codex", "claude": "/bin/claude", "qoder": "/bin/qoder",
		}},
	}, dir, brief
}

func TestRunSuccess(t *testing.T) {
	service, dir, brief := newService(t)
	var stdin string
	service.Runner = fakeRunner{
		paths: map[string]string{"claude": "/bin/claude"},
		run: func(ctx context.Context, cmd process.Command) (process.Result, error) {
			stdin = string(cmd.Stdin)
			return process.Result{Stdout: `{"result":"done","session_id":"s-42"}`}, nil
		},
	}
	outcome, err := service.Run(context.Background(), Request{
		Agent: "claude", Effort: "medium", BriefPath: brief, CWD: dir, Timeout: 10,
	})
	if err != nil {
		t.Fatal(err)
	}
	if stdin != "go\n" || outcome.FinalMessage != "done" || outcome.SessionID != "s-42" {
		t.Fatalf("outcome = %+v, stdin = %q", outcome, stdin)
	}
	if outcome.ExitCode != ExitOK || outcome.ErrorCategory != "" {
		t.Fatalf("outcome = %+v", outcome)
	}
}

func TestRunFailures(t *testing.T) {
	cases := []struct {
		name     string
		result   process.Result
		runErr   error
		exitCode int
		category string
	}{
		{"timeout", process.Result{}, context.DeadlineExceeded, ExitTimeout, "timeout"},
		{"auth", process.Result{Stderr: "Error: please run /login", ExitCode: 1}, nil, ExitAuth, "auth"},
		{"nonzero", process.Result{Stderr: "boom", ExitCode: 3}, nil, ExitAgentFailed, "agent_failed"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			service, dir, brief := newService(t)
			service.Runner = fakeRunner{
				paths: map[string]string{"codex": "/bin/codex"},
				run: func(ctx context.Context, cmd process.Command) (process.Result, error) {
					if tc.name == "timeout" {
						<-ctx.Done()
						return process.Result{}, ctx.Err()
					}
					return tc.result, tc.runErr
				},
			}
			timeout := 10
			if tc.name == "timeout" {
				timeout = 0
			}
			outcome, err := service.Run(context.Background(), Request{
				Agent: "codex", Effort: "low", BriefPath: brief, CWD: dir, Timeout: timeout,
			})
			if err != nil {
				t.Fatal(err)
			}
			if outcome.ExitCode != tc.exitCode || outcome.ErrorCategory != tc.category {
				t.Fatalf("outcome = %+v, want code %d category %s", outcome, tc.exitCode, tc.category)
			}
		})
	}
}

func TestRunNotInstalledAndUnsupported(t *testing.T) {
	service, dir, brief := newService(t)
	service.Runner = fakeRunner{paths: map[string]string{}}
	_, err := service.Run(context.Background(), Request{Agent: "codex", Effort: "low", BriefPath: brief, CWD: dir, Timeout: 10})
	var exitErr *ExitError
	if !errors.As(err, &exitErr) || exitErr.Code != ExitNotInstalled {
		t.Fatalf("error = %v, want not installed", err)
	}

	service.Runner = fakeRunner{paths: map[string]string{"mcode": "/bin/mcode"}}
	_, err = service.Run(context.Background(), Request{
		Agent: "mcode", Effort: "low", Permission: "readonly", BriefPath: brief, CWD: dir, Timeout: 10,
	})
	if !errors.As(err, &exitErr) || exitErr.Code != ExitUnsupported {
		t.Fatalf("error = %v, want unsupported", err)
	}
}

func TestRunNotInitialized(t *testing.T) {
	service, dir, brief := newService(t)
	_, err := service.Run(context.Background(), Request{BriefPath: brief, CWD: dir, Timeout: 10})
	var exitErr *ExitError
	if !errors.As(err, &exitErr) || exitErr.Code != ExitBadArgs || exitErr.Category != "not_initialized" {
		t.Fatalf("error = %v", err)
	}
}

func TestDryRunDoesNotExecute(t *testing.T) {
	service, dir, brief := newService(t)
	executed := false
	service.Runner = fakeRunner{
		paths: map[string]string{"mcode": "/bin/mcode"},
		run: func(context.Context, process.Command) (process.Result, error) {
			executed = true
			return process.Result{}, nil
		},
	}
	outcome, err := service.Run(context.Background(), Request{
		Agent: "mcode", Effort: "medium", BriefPath: brief, CWD: dir, Timeout: 10, DryRun: true,
	})
	if err != nil {
		t.Fatal(err)
	}
	if executed || outcome.DryRun == false || strings.Join(outcome.Command[:2], " ") != "mcode exec" {
		t.Fatalf("outcome = %+v, executed = %v", outcome, executed)
	}
}

func TestListProbesModels(t *testing.T) {
	service, _, _ := newService(t)
	service.Runner = fakeRunner{
		paths: map[string]string{"mcode": "/bin/mcode"},
		run: func(context.Context, process.Command) (process.Result, error) {
			return process.Result{Stdout: `{"providers":[{"models":["m1"]}]}`}, nil
		},
	}
	rows := service.List(context.Background(), false)
	if len(rows) != 6 || rows[0].Models[0] != "m1" {
		t.Fatalf("rows = %+v", rows)
	}
}

func TestThirdPartyAdapterWorksWithoutCoreChanges(t *testing.T) {
	registry, err := agent.NewRegistry(extensionAdapter{})
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	brief := filepath.Join(dir, "brief.md")
	if err := os.WriteFile(brief, []byte("extension brief\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	service := &Service{
		Registry: registry,
		Config:   fakeStore{err: errors.New("missing config")},
		Runner:   fakeRunner{paths: map[string]string{"extension": "/bin/extension"}},
	}
	outcome, err := service.Run(context.Background(), Request{
		Agent: "extension", Effort: "low", BriefPath: brief, CWD: dir, Timeout: 10, DryRun: true,
	})
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(outcome.Command, " "); got != "extension run --cwd "+dir {
		t.Fatalf("command = %q", got)
	}
}
