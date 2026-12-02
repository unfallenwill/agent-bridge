package run

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/unfallenwill/yifang/internal/agent"
	"github.com/unfallenwill/yifang/internal/config"
	"github.com/unfallenwill/yifang/internal/process"
)

// Exit codes are part of the public CLI contract.
const (
	ExitOK           = 0
	ExitBadArgs      = 2
	ExitNotInstalled = 3
	ExitAuth         = 4
	ExitUnsupported  = 5
	ExitTimeout      = 6
	ExitAgentFailed  = 7
	ExitBadCWD       = 8
)

var (
	EffortLevels = []string{"low", "medium", "high"}
	Permissions  = []string{"workspace", "readonly", "full"}
)

// Request describes one run invocation.
type Request struct {
	Agent       string
	Effort      string
	BriefPath   string
	CWD         string
	Model       string
	Permission  string
	Resume      string
	Timeout     int
	VerifyTools bool
	DryRun      bool
}

// Outcome describes a completed run.
type Outcome struct {
	Agent         string
	Permission    string
	Effort        string
	Model         string
	CWD           string
	BriefPath     string
	Command       []string
	SessionID     string
	AgentExitCode int
	Duration      time.Duration
	FinalMessage  string
	Stdout        string
	Stderr        string
	ErrorCategory string
	ExitCode      int
	DryRun        bool
}

// ExitError is a user-facing error with a stable category and exit code.
type ExitError struct {
	Code     int
	Category string
	Message  string
}

func (e *ExitError) Error() string { return e.Message }

// ListRow is one row returned by list.
type ListRow struct {
	Agent        string
	Installed    bool
	Path         string
	Supported    bool
	Models       []string
	ModelsSource string
	ModelsError  string
}

// Service coordinates config, agents, and subprocess execution.
type Service struct {
	Registry *agent.Registry
	Config   config.Store
	Runner   process.Runner
}

// Run executes one brief.
func (s *Service) Run(ctx context.Context, request Request) (Outcome, error) {
	cfg, cfgErr := s.Config.Load()
	agentName := request.Agent
	effort := request.Effort
	if agentName == "" && cfgErr == nil {
		agentName = cfg.Agent
	}
	if effort == "" && cfgErr == nil {
		effort = cfg.Effort
	}
	if agentName == "" || effort == "" {
		missing := make([]string, 0, 2)
		if agentName == "" {
			missing = append(missing, "agent")
		}
		if effort == "" {
			missing = append(missing, "effort")
		}
		detail := "missing " + strings.Join(missing, " and ") + " in config"
		if messages := config.Messages(cfgErr); len(messages) > 0 {
			detail = messages[0]
		}
		return Outcome{}, &ExitError{
			Code:     ExitBadArgs,
			Category: "not_initialized",
			Message:  notInitializedMessage(missing, detail),
		}
	}

	adapter, ok := s.Registry.Runnable(agentName)
	if !ok {
		return Outcome{}, &ExitError{
			Code: ExitUnsupported, Category: "unsupported", Message: "unknown agent: " + agentName,
		}
	}

	briefPath, err := resolvePath(request.BriefPath)
	if err != nil {
		return Outcome{}, badArgs("brief not found: " + briefPath)
	}
	info, err := os.Stat(briefPath)
	if err != nil || info.IsDir() {
		return Outcome{}, badArgs("brief not found: " + briefPath)
	}
	brief, err := os.ReadFile(briefPath)
	if err != nil {
		return Outcome{}, badArgs("brief not found: " + briefPath)
	}

	cwd := request.CWD
	if cwd == "" {
		cwd, _ = os.Getwd()
	}
	cwd, err = resolvePath(cwd)
	if err != nil {
		return Outcome{}, badCWD(cwd)
	}
	info, err = os.Stat(cwd)
	if err != nil || !info.IsDir() {
		return Outcome{}, badCWD(cwd)
	}
	if _, ok := s.Runner.LookPath(agentName); !ok {
		return Outcome{}, &ExitError{
			Code: ExitNotInstalled, Category: "not_installed",
			Message: "agent '" + agentName + "' is not installed or not on PATH",
		}
	}

	permission := request.Permission
	if permission == "" {
		permission = "workspace"
	}
	args, err := adapter.BuildCommand(agent.CommandSpec{
		CWD: cwd, Model: request.Model, Permission: permission,
		Timeout: request.Timeout, Effort: effort, VerifyTools: request.VerifyTools,
		Resume: request.Resume,
	})
	if err != nil {
		return Outcome{}, &ExitError{Code: ExitUnsupported, Category: "unsupported", Message: err.Error()}
	}
	args = s.Runner.Prepare(args)
	outcome := Outcome{
		Agent: agentName, Permission: permission, Effort: effort,
		Model: request.Model, CWD: cwd, BriefPath: briefPath,
		Command: args, ExitCode: ExitOK, DryRun: request.DryRun,
	}
	if request.DryRun {
		return outcome, nil
	}

	started := time.Now()
	runCtx, cancel := context.WithTimeout(ctx, time.Duration(request.Timeout)*time.Second)
	defer cancel()
	result, runErr := s.Runner.Run(runCtx, process.Command{Args: args, Dir: cwd, Stdin: brief})
	outcome.Duration = time.Since(started)
	outcome.Stdout = result.Stdout
	outcome.Stderr = result.Stderr
	outcome.AgentExitCode = result.ExitCode
	if errors.Is(runCtx.Err(), context.DeadlineExceeded) || errors.Is(runErr, context.DeadlineExceeded) {
		outcome.ExitCode = ExitTimeout
		outcome.ErrorCategory = "timeout"
		return outcome, nil
	}
	if runErr != nil {
		outcome.ExitCode = ExitAgentFailed
		outcome.ErrorCategory = "agent_failed"
		if outcome.Stderr == "" {
			outcome.Stderr = runErr.Error()
		}
		return outcome, nil
	}
	outcome.FinalMessage = adapter.ExtractFinalMessage(result.Stdout)
	outcome.SessionID = adapter.ExtractSessionID(result.Stdout)
	if result.ExitCode == 0 {
		return outcome, nil
	}
	outcome.ErrorCategory = classifyFailure(result.Stderr)
	if outcome.ErrorCategory == "auth" {
		outcome.ExitCode = ExitAuth
	} else {
		outcome.ExitCode = ExitAgentFailed
	}
	return outcome, nil
}

// List discovers installed agents and optionally probes their model lists.
func (s *Service) List(ctx context.Context, noModels bool) []ListRow {
	rows := make([]ListRow, 0, len(s.Registry.All()))
	for _, adapter := range s.Registry.All() {
		path, installed := s.Runner.LookPath(adapter.Name())
		row := ListRow{
			Agent: adapter.Name(), Installed: installed, Path: path,
			Supported: adapter.Runnable(), ModelsSource: adapter.ModelsSource(),
		}
		if installed && !noModels {
			row.Models, row.ModelsError = s.probe(ctx, adapter)
		}
		rows = append(rows, row)
	}
	return rows
}

func (s *Service) probe(parent context.Context, adapter agent.Adapter) ([]string, string) {
	ctx, cancel := context.WithTimeout(parent, 30*time.Second)
	defer cancel()
	args := s.Runner.Prepare(adapter.ProbeCommand())
	result, err := s.Runner.Run(ctx, process.Command{Args: args})
	if errors.Is(ctx.Err(), context.DeadlineExceeded) {
		return nil, "timed out after 30s"
	}
	if err != nil {
		return nil, "failed to launch " + args[0] + ": " + err.Error()
	}
	if result.ExitCode != 0 {
		detail := strings.TrimSpace(result.Stderr)
		if detail == "" {
			detail = strings.TrimSpace(result.Stdout)
		}
		message := "exit code " + fmt.Sprint(result.ExitCode)
		if lines := strings.Split(detail, "\n"); len(lines) > 0 && strings.TrimSpace(lines[0]) != "" {
			message = strings.TrimSpace(lines[0])
		}
		return nil, fmt.Sprintf("command failed (exit %d): %s", result.ExitCode, message)
	}
	models, err := adapter.ParseModels(result.Stdout)
	if err != nil {
		return nil, "could not parse output: " + err.Error()
	}
	return models, ""
}

func badArgs(message string) error {
	return &ExitError{Code: ExitBadArgs, Category: "bad_args", Message: message}
}

func badCWD(path string) error {
	return &ExitError{Code: ExitBadCWD, Category: "bad_cwd", Message: "cwd is not a directory: " + path}
}

func resolvePath(target string) (string, error) {
	absolute, err := filepath.Abs(target)
	if err != nil {
		return target, err
	}
	resolved, err := filepath.EvalSymlinks(absolute)
	if err == nil {
		return resolved, nil
	}
	return absolute, nil
}

func notInitializedMessage(missing []string, detail string) string {
	return fmt.Sprintf("not initialized: no %s selected (%s). "+
		"Run 'yifang config set --agent <mcode|codex|claude|qoder> --effort <low|medium|high>' "+
		"to persist your choice, or pass --agent / --effort explicitly.",
		strings.Join(missing, " and "), detail)
}

var authMarkers = []string{
	"not logged in", "not signed in", "login required", "invalid api key",
	"needs_auth", "please run /login", "mcode login", "codex login",
	"claude login", "qoder login", "401 unauthorized", "http 401", "status 401",
}

func classifyFailure(stderr string) string {
	text := strings.ToLower(stderr)
	for _, marker := range authMarkers {
		if strings.Contains(text, marker) {
			return "auth"
		}
	}
	return "agent_failed"
}
