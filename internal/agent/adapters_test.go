package agent

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestDefaultRegistryOrder(t *testing.T) {
	registry, err := DefaultRegistry()
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(registry.Names(), ","); got != "mcode,codex,claude,pi,qoder,codebuddy" {
		t.Fatalf("names = %s", got)
	}
	if got := strings.Join(registry.RunnableNames(), ","); got != "mcode,codex,claude,qoder" {
		t.Fatalf("runnable names = %s", got)
	}
	for _, name := range []string{"pi", "codebuddy"} {
		if _, ok := registry.Runnable(name); ok {
			t.Errorf("%s must be discovery-only", name)
		}
	}
}

func TestExtractFinalMessage(t *testing.T) {
	cases := []struct {
		agent, stdout, want string
	}{
		{"mcode", `{"final_message":"done"}`, "done"},
		{"mcode", "raw text", "raw text"},
		{"claude", `{"result":"ok"}`, "ok"},
		{"claude", "boom", "boom"},
		{"codex", `{"type":"item.completed","item":{"type":"agent_message","text":"a"}}` + "\n" + `{"type":"item.completed","item":{"type":"agent_message","text":"b"}}`, "a\nb"},
		{"codex", `{"type":"x"}`, `{"type":"x"}`},
		{"qoder", `{"result":"ok"}`, "ok"},
		{"qoder", "plain text", "plain text"},
	}
	registry, _ := DefaultRegistry()
	for _, tc := range cases {
		adapter, _ := registry.Lookup(tc.agent)
		if got := adapter.ExtractFinalMessage(tc.stdout); got != tc.want {
			t.Errorf("%s final message = %q, want %q", tc.agent, got, tc.want)
		}
	}
}

func TestExtractSessionID(t *testing.T) {
	registry, _ := DefaultRegistry()
	cases := []struct {
		agent, stdout, want string
	}{
		{"mcode", `{"sessionId":"s1"}`, "s1"},
		{"mcode", `{"session_id":"s2"}`, "s2"},
		{"mcode", "not json", ""},
		{"codex", `{"type":"thread.started","thread_id":"t1"}`, "t1"},
		{"codex", `{"type":"item.completed"}`, ""},
		{"claude", `{"session_id":"c1"}`, "c1"},
		{"qoder", `{"session_id":"q1"}`, "q1"},
	}
	for _, tc := range cases {
		adapter, _ := registry.Lookup(tc.agent)
		if got := adapter.ExtractSessionID(tc.stdout); got != tc.want {
			t.Errorf("%s session = %q, want %q", tc.agent, got, tc.want)
		}
	}
}

func TestParseModels(t *testing.T) {
	registry, _ := DefaultRegistry()
	mcodePayload, _ := json.Marshal(map[string]any{"providers": []any{
		map[string]any{"models": []any{"a", map[string]any{"id": "b"}, "a"}},
		map[string]any{"models": []any{map[string]any{"name": "c"}}},
	}})
	cases := []struct {
		agent, input, want string
	}{
		{"mcode", string(mcodePayload), "a,b,c"},
		{"codex", `{"models":[{"slug":"x"},"y"]}`, "x,y"},
		{"claude", "  --model <model>  Model. (e.g., 'fable', 'opus', 'sonnet')\n  --other x", "fable,opus,sonnet"},
		{"pi", "provider model ctx\nopenai gpt-4 8k", "openai/gpt-4"},
		{"qoder", "MODEL\nm1\nm2", "m1,m2"},
		{"codebuddy", "--model  Currently supported: (a, b)", "a,b"},
	}
	for _, tc := range cases {
		adapter, _ := registry.Lookup(tc.agent)
		models, err := adapter.ParseModels(tc.input)
		if err != nil {
			t.Errorf("%s: %v", tc.agent, err)
			continue
		}
		if got := strings.Join(models, ","); got != tc.want {
			t.Errorf("%s models = %s, want %s", tc.agent, got, tc.want)
		}
	}
}

func TestRegistryRejectsDuplicates(t *testing.T) {
	a := mcodeAdapter{baseAdapter{"same", true, "source"}}
	if _, err := NewRegistry(a, a); err == nil {
		t.Fatal("expected duplicate adapter error")
	}
}

func TestRegistrySupportsThirdPartyAdapter(t *testing.T) {
	fake := fakeAdapter{baseAdapter{"fake", true, "fake models"}}
	registry, err := NewRegistry(fake)
	if err != nil {
		t.Fatal(err)
	}
	executable, ok := registry.Runnable("fake")
	if !ok {
		t.Fatal("fake adapter should be runnable")
	}
	args, err := executable.BuildCommand(CommandSpec{CWD: "/tmp", Permission: "workspace", Effort: "low"})
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(args, " ") != "fake run" {
		t.Fatalf("args = %v", args)
	}
}

type fakeAdapter struct{ baseAdapter }

func (fakeAdapter) BuildCommand(CommandSpec) ([]string, error) { return []string{"fake", "run"}, nil }
func (fakeAdapter) ProbeCommand() []string                     { return []string{"fake", "models"} }
func (fakeAdapter) ParseModels(string) ([]string, error)       { return []string{"model"}, nil }
