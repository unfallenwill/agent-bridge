package process

import (
	"context"
	"strings"
	"testing"
	"time"
)

func TestPrepareWindowsShim(t *testing.T) {
	runner := &ExecRunner{
		IsWindows: true,
		Comspec:   `C:\Windows\System32\cmd.exe`,
		LookPathFunc: func(name string) (string, bool) {
			if name == "claude" {
				return `C:\npm\claude.cmd`, true
			}
			return "", false
		},
	}
	got := runner.Prepare([]string{"claude", "-p", "-"})
	want := []string{`C:\Windows\System32\cmd.exe`, "/d", "/c", `C:\npm\claude.cmd`, "-p", "-"}
	if strings.Join(got, "\x00") != strings.Join(want, "\x00") {
		t.Fatalf("Prepare = %q, want %q", got, want)
	}
}

func TestRunCapturesOutputAndExitCode(t *testing.T) {
	runner := NewRunner()
	result, err := runner.Run(context.Background(), Command{
		Args:  []string{"sh", "-c", "printf out; printf err >&2; exit 3"},
		Stdin: []byte("input"),
	})
	if err != nil {
		t.Fatal(err)
	}
	if result.Stdout != "out" || result.Stderr != "err" || result.ExitCode != 3 {
		t.Fatalf("result = %+v", result)
	}
}

func TestRunHonorsContext(t *testing.T) {
	runner := NewRunner()
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	_, err := runner.Run(ctx, Command{Args: []string{"sh", "-c", "sleep 1"}})
	if err == nil {
		t.Fatal("expected timeout error")
	}
}
