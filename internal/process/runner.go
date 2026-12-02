package process

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
)

// Command describes one subprocess invocation.
type Command struct {
	Args  []string
	Dir   string
	Stdin []byte
}

// Result captures a completed subprocess.
type Result struct {
	Stdout   string
	Stderr   string
	ExitCode int
}

// Runner locates and executes external commands.
type Runner interface {
	LookPath(name string) (string, bool)
	Prepare(args []string) []string
	Run(ctx context.Context, command Command) (Result, error)
}

// ExecRunner executes commands through os/exec.
type ExecRunner struct {
	IsWindows    bool
	Comspec      string
	LookPathFunc func(string) (string, bool)
}

// NewRunner returns the platform runner.
func NewRunner() *ExecRunner {
	return &ExecRunner{IsWindows: runtime.GOOS == "windows"}
}

// LookPath resolves an executable on PATH.
func (r *ExecRunner) LookPath(name string) (string, bool) {
	if r.LookPathFunc != nil {
		return r.LookPathFunc(name)
	}
	path, err := exec.LookPath(name)
	return path, err == nil
}

// Prepare routes Windows .cmd/.bat shims through cmd.exe.
func (r *ExecRunner) Prepare(args []string) []string {
	if !r.IsWindows || len(args) == 0 {
		return args
	}
	resolved, ok := r.LookPath(args[0])
	if !ok {
		return args
	}
	switch strings.ToLower(filepath.Ext(resolved)) {
	case ".cmd", ".bat":
		interpreter := r.Comspec
		if interpreter == "" {
			interpreter = os.Getenv("COMSPEC")
		}
		if interpreter == "" {
			interpreter = "cmd.exe"
		}
		routed := []string{interpreter, "/d", "/c", resolved}
		return append(routed, args[1:]...)
	}
	return args
}

// Run executes one command and captures stdout and stderr.
func (r *ExecRunner) Run(ctx context.Context, command Command) (Result, error) {
	if len(command.Args) == 0 {
		return Result{}, errors.New("empty command")
	}
	cmd := exec.CommandContext(ctx, command.Args[0], command.Args[1:]...)
	cmd.Dir = command.Dir
	cmd.Stdin = bytes.NewReader(command.Stdin)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	result := Result{Stdout: stdout.String(), Stderr: stderr.String()}
	if ctxErr := ctx.Err(); ctxErr != nil {
		return result, ctxErr
	}
	if err == nil {
		return result, nil
	}
	var exitError *exec.ExitError
	if errors.As(err, &exitError) {
		result.ExitCode = exitError.ExitCode()
		return result, nil
	}
	return result, fmt.Errorf("run %s: %w", command.Args[0], err)
}
