package agent

import (
	"encoding/json"
	"fmt"
	"regexp"
	"strings"
)

// Adapter describes one agent CLI.
//
// Every supported CLI is described by one adapter. The Adapters registry is
// the single source of truth: the runnable agents, the discovery order, the
// probe commands and the permission mappings are all derived from it.
type Adapter interface {
	// Name is the CLI name, also the binary that is executed.
	Name() string
	// Runnable reports whether "run" can execute this adapter.
	Runnable() bool
	// ModelsSource documents how the model list is probed.
	ModelsSource() string
	// ExtractFinalMessage reads the agent's final message from its stdout.
	ExtractFinalMessage(stdout string) string
	// ExtractSessionID reads the id of the session the agent ran in.
	// It never fails: output that cannot be parsed means "no session id".
	ExtractSessionID(stdout string) string
	// ProbeCommand returns the argv that lists this agent's models.
	ProbeCommand() []string
	// ParseModels parses probe output into a list of model ids.
	ParseModels(text string) ([]string, error)
}

// CommandSpec carries everything an adapter needs to build one command line.
type CommandSpec struct {
	CWD         string
	Model       string
	Permission  string
	Timeout     int
	Effort      string
	VerifyTools bool
	Resume      string
}

// UnsupportedPermission reports that an adapter cannot honour the
// requested permission mode.
type UnsupportedPermission struct {
	Message string
}

func (e *UnsupportedPermission) Error() string { return e.Message }

// ExecutableAdapter is an adapter that the "run" subcommand can execute.
type ExecutableAdapter interface {
	Adapter
	// BuildCommand returns the argv for one execution.
	BuildCommand(spec CommandSpec) ([]string, error)
}

// baseAdapter provides the shared defaults.
type baseAdapter struct {
	name         string
	runnable     bool
	modelsSource string
}

func (a baseAdapter) Name() string         { return a.name }
func (a baseAdapter) Runnable() bool       { return a.runnable }
func (a baseAdapter) ModelsSource() string { return a.modelsSource }

func (a baseAdapter) ExtractFinalMessage(stdout string) string {
	return strings.TrimSpace(stdout)
}

func (a baseAdapter) ExtractSessionID(string) string { return "" }

// --------------------------------------------------------------------------
// mcode
// --------------------------------------------------------------------------

type mcodeAdapter struct {
	baseAdapter
}

func (a mcodeAdapter) BuildCommand(spec CommandSpec) ([]string, error) {
	if spec.Permission == "readonly" {
		return nil, &UnsupportedPermission{
			Message: "mcode has no read-only mode; use --permission workspace with a brief " +
				"that forbids edits, or pick another agent",
		}
	}
	permission, ok := map[string]string{"workspace": "smart", "full": "full"}[spec.Permission]
	if !ok {
		return nil, fmt.Errorf("unsupported permission %q for mcode", spec.Permission)
	}
	cmd := []string{
		"mcode", "exec",
		"--cwd", spec.CWD,
		"--output-format", "json",
		"--effort", spec.Effort,
		"--permission", permission,
		"--prompt-mode", "coding",
	}
	if spec.Resume != "" {
		cmd = append(cmd, "--session", spec.Resume)
	}
	if spec.Model != "" {
		cmd = append(cmd, "--model", spec.Model)
	}
	if spec.Timeout != 0 {
		cmd = append(cmd, "--timeout", fmt.Sprintf("%ds", spec.Timeout))
	}
	cmd = append(cmd, "--input", "-")
	return cmd, nil
}

func (a mcodeAdapter) ExtractFinalMessage(stdout string) string {
	text := strings.TrimSpace(stdout)
	var data map[string]any
	if err := json.Unmarshal([]byte(text), &data); err != nil {
		return text
	}
	for _, key := range []string{"final_message", "finalMessage", "result", "message", "text", "output"} {
		if value, ok := data[key].(string); ok && value != "" {
			return value
		}
	}
	return text
}

func (a mcodeAdapter) ExtractSessionID(stdout string) string {
	var data map[string]any
	if err := json.Unmarshal([]byte(strings.TrimSpace(stdout)), &data); err != nil {
		return ""
	}
	for _, key := range []string{"sessionId", "session_id"} {
		if value, ok := data[key].(string); ok && value != "" {
			return value
		}
	}
	return ""
}

func (a mcodeAdapter) ProbeCommand() []string {
	return []string{"mcode", "provider", "list", "--json"}
}

func (a mcodeAdapter) ParseModels(text string) ([]string, error) {
	var data map[string]any
	if err := json.Unmarshal([]byte(text), &data); err != nil {
		return nil, err
	}
	providers, ok := data["providers"].([]any)
	if !ok {
		return nil, fmt.Errorf("no 'providers' array in mcode provider list output")
	}
	models := []string{}
	for _, provider := range providers {
		entries, ok := provider.(map[string]any)["models"].([]any)
		if !ok {
			continue
		}
		for _, entry := range entries {
			if id := modelIDOf(entry); id != "" && !contains(models, id) {
				models = append(models, id)
			}
		}
	}
	return models, nil
}

// --------------------------------------------------------------------------
// codex
// --------------------------------------------------------------------------

type codexAdapter struct {
	baseAdapter
}

func (a codexAdapter) BuildCommand(spec CommandSpec) ([]string, error) {
	if spec.Resume != "" {
		// `codex exec resume` takes the thread id as a positional
		// argument and has no --cd; the sandbox is selected with
		// -c sandbox_mode=... instead of --sandbox.
		cmd := []string{
			"codex", "exec", "resume", spec.Resume,
			"--json",
			"--skip-git-repo-check",
		}
		if spec.Permission == "full" {
			cmd = append(cmd, "--dangerously-bypass-approvals-and-sandbox")
		} else {
			permission, ok := codexPermissions[spec.Permission]
			if !ok {
				return nil, fmt.Errorf("unsupported permission %q for codex", spec.Permission)
			}
			cmd = append(cmd, "-c", "sandbox_mode="+permission)
		}
		if spec.Model != "" {
			cmd = append(cmd, "--model", spec.Model)
		}
		cmd = append(cmd, "-c", "model_reasoning_effort="+spec.Effort)
		return append(cmd, "-"), nil
	}
	cmd := []string{
		"codex", "exec",
		"--cd", spec.CWD,
		"--json",
		"--skip-git-repo-check",
	}
	if spec.Permission == "full" {
		cmd = append(cmd, "--dangerously-bypass-approvals-and-sandbox")
	} else {
		permission, ok := codexPermissions[spec.Permission]
		if !ok {
			return nil, fmt.Errorf("unsupported permission %q for codex", spec.Permission)
		}
		cmd = append(cmd, "--sandbox", permission)
	}
	if spec.Model != "" {
		cmd = append(cmd, "--model", spec.Model)
	}
	cmd = append(cmd, "-c", "model_reasoning_effort="+spec.Effort)
	return append(cmd, "-"), nil
}

func (a codexAdapter) ExtractFinalMessage(stdout string) string {
	messages := []string{}
	for _, line := range strings.Split(stdout, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		var event map[string]any
		if err := json.Unmarshal([]byte(line), &event); err != nil {
			continue
		}
		item, _ := event["item"].(map[string]any)
		if event["type"] == "item.completed" && item["type"] == "agent_message" {
			text, _ := item["text"].(string)
			messages = append(messages, text)
		}
	}
	if len(messages) == 0 {
		return strings.TrimSpace(stdout)
	}
	return strings.TrimSpace(strings.Join(messages, "\n"))
}

func (a codexAdapter) ExtractSessionID(stdout string) string {
	for _, line := range strings.Split(stdout, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		var event map[string]any
		if err := json.Unmarshal([]byte(line), &event); err != nil {
			continue
		}
		if event["type"] == "thread.started" {
			if threadID, ok := event["thread_id"].(string); ok && threadID != "" {
				return threadID
			}
		}
	}
	return ""
}

func (a codexAdapter) ProbeCommand() []string {
	return []string{"codex", "debug", "models"}
}

func (a codexAdapter) ParseModels(text string) ([]string, error) {
	var data map[string]any
	if err := json.Unmarshal([]byte(text), &data); err != nil {
		return nil, err
	}
	entries, ok := data["models"].([]any)
	if !ok {
		return nil, fmt.Errorf("no 'models' array in codex debug models output")
	}
	models := []string{}
	for _, entry := range entries {
		if id := modelIDOf(entry); id != "" && !contains(models, id) {
			models = append(models, id)
		}
	}
	return models, nil
}

// --------------------------------------------------------------------------
// claude
// --------------------------------------------------------------------------

type claudeAdapter struct {
	baseAdapter
}

// claudeVerifyTools pre-approves the test and build commands so the agent
// can verify its own work under the workspace permission.
const claudeVerifyTools = "Bash(python3:*),Bash(python:*),Bash(pytest:*),Bash(npm:*),Bash(pnpm:*)," +
	"Bash(npx:*),Bash(yarn:*),Bash(node:*),Bash(go:*),Bash(cargo:*),Bash(make:*)," +
	"Bash(git diff:*),Bash(git status:*),Bash(git ls-files:*)"

var claudePermissions = map[string]string{
	"workspace": "acceptEdits",
	"readonly":  "plan",
	"full":      "bypassPermissions",
}

func (a claudeAdapter) BuildCommand(spec CommandSpec) ([]string, error) {
	permission, ok := claudePermissions[spec.Permission]
	if !ok {
		return nil, fmt.Errorf("unsupported permission %q for claude", spec.Permission)
	}
	cmd := []string{
		"claude", "-p",
		"--output-format", "json",
		"--permission-prompts", "none",
		"--permission-mode", permission,
	}
	if spec.Permission == "full" {
		cmd = append(cmd, "--allow-dangerously-skip-permissions")
	}
	cmd = append(cmd, "--effort", spec.Effort)
	if spec.Resume != "" {
		cmd = append(cmd, "--resume", spec.Resume)
	}
	if spec.Model != "" {
		cmd = append(cmd, "--model", spec.Model)
	}
	if spec.VerifyTools && spec.Permission == "workspace" {
		cmd = append(cmd, "--allowedTools", claudeVerifyTools)
	}
	return append(cmd, "-"), nil
}

func (a claudeAdapter) ExtractFinalMessage(stdout string) string {
	var data map[string]any
	if err := json.Unmarshal([]byte(strings.TrimSpace(stdout)), &data); err != nil {
		return strings.TrimSpace(stdout)
	}
	result, ok := data["result"]
	if !ok {
		return ""
	}
	if text, ok := result.(string); ok {
		return text
	}
	encoded, err := json.Marshal(result)
	if err != nil {
		return ""
	}
	return string(encoded)
}

func (a claudeAdapter) ExtractSessionID(stdout string) string {
	var data map[string]any
	if err := json.Unmarshal([]byte(strings.TrimSpace(stdout)), &data); err != nil {
		return ""
	}
	if value, ok := data["session_id"].(string); ok && value != "" {
		return value
	}
	return ""
}

func (a claudeAdapter) ProbeCommand() []string {
	return []string{"claude", "--help"}
}

var (
	whitespaceRunRe = regexp.MustCompile(`\s+`)
	// The --model option text runs until the next option starts.
	optionBoundaryRe = regexp.MustCompile(`\s--[A-Za-z][A-Za-z-]*\b`)
	modelOptionRe    = regexp.MustCompile(`--model\s+<model>`)
	modelClauseRe    = regexp.MustCompile(`\((?:e\.g\.|for example)[,:]?\s*(.*?)\)`)
	modelAliasRe     = regexp.MustCompile(`'([A-Za-z][A-Za-z0-9_.-]*)'`)
)

func (a claudeAdapter) ParseModels(text string) ([]string, error) {
	// Claude --help lists the latest-model aliases under the --model option.
	flat := whitespaceRunRe.ReplaceAllString(stripANSI(text), " ")
	description := flat
	if location := modelOptionRe.FindStringIndex(flat); location != nil {
		rest := flat[location[1]:]
		description = rest
		if boundary := optionBoundaryRe.FindStringIndex(rest); boundary != nil {
			description = rest[:boundary[0]]
		}
	}
	candidates := description
	if clause := modelClauseRe.FindStringSubmatch(description); clause != nil {
		candidates = clause[1]
	}
	aliases := []string{}
	for _, match := range modelAliasRe.FindAllStringSubmatch(candidates, -1) {
		if !contains(aliases, match[1]) {
			aliases = append(aliases, match[1])
		}
	}
	if len(aliases) == 0 {
		return nil, fmt.Errorf("could not find model aliases in claude --help output")
	}
	return aliases, nil
}

// --------------------------------------------------------------------------
// qoder
// --------------------------------------------------------------------------

type qoderAdapter struct {
	baseAdapter
}

var qoderPermissions = map[string]string{
	"workspace": "accept_edits",
	"readonly":  "default",
	"full":      "bypass_permissions",
}

func (a qoderAdapter) BuildCommand(spec CommandSpec) ([]string, error) {
	permission, ok := qoderPermissions[spec.Permission]
	if !ok {
		return nil, fmt.Errorf("unsupported permission %q for qoder", spec.Permission)
	}
	cmd := []string{
		"qoder", "-p",
		"--output-format", "json",
		"--permission-mode", permission,
		"--reasoning-effort", spec.Effort,
		"--cwd", spec.CWD,
	}
	if spec.Model != "" {
		cmd = append(cmd, "--model", spec.Model)
	}
	if spec.Resume != "" {
		cmd = append(cmd, "--resume", spec.Resume)
	}
	return cmd, nil
}

func (a qoderAdapter) ExtractFinalMessage(stdout string) string {
	text := strings.TrimSpace(stdout)
	var data map[string]any
	if err := json.Unmarshal([]byte(text), &data); err != nil {
		return text
	}
	if value, ok := data["result"].(string); ok && value != "" {
		return value
	}
	return text
}

func (a qoderAdapter) ExtractSessionID(stdout string) string {
	var data map[string]any
	if err := json.Unmarshal([]byte(strings.TrimSpace(stdout)), &data); err != nil {
		return ""
	}
	if value, ok := data["session_id"].(string); ok && value != "" {
		return value
	}
	return ""
}

func (a qoderAdapter) ProbeCommand() []string {
	return []string{"qoder", "--list-models"}
}

func (a qoderAdapter) ParseModels(text string) ([]string, error) {
	// qoder --list-models prints a MODEL header then one model per line.
	models := []string{}
	for _, line := range strings.Split(stripANSI(text), "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		if strings.ToUpper(line) == "MODEL" {
			continue
		}
		if !contains(models, line) {
			models = append(models, line)
		}
	}
	if len(models) == 0 {
		return nil, fmt.Errorf("no model rows parsed from qoder --list-models output")
	}
	return models, nil
}

// --------------------------------------------------------------------------
// pi (discovery only)
// --------------------------------------------------------------------------

type piAdapter struct {
	baseAdapter
}

func (a piAdapter) ProbeCommand() []string {
	return []string{"pi", "--list-models"}
}

func (a piAdapter) ParseModels(text string) ([]string, error) {
	// pi --list-models prints a table; first two columns are provider/model.
	models := []string{}
	for _, line := range strings.Split(stripANSI(text), "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		parts := strings.Fields(line)
		if len(parts) < 2 {
			continue
		}
		provider, model := parts[0], parts[1]
		if strings.EqualFold(provider, "provider") || strings.EqualFold(model, "model") {
			continue // header row
		}
		entry := provider + "/" + model
		if !contains(models, entry) {
			models = append(models, entry)
		}
	}
	if len(models) == 0 {
		return nil, fmt.Errorf("no model rows parsed from pi --list-models output")
	}
	return models, nil
}

// --------------------------------------------------------------------------
// codebuddy (discovery only)
// --------------------------------------------------------------------------

type codebuddyAdapter struct {
	baseAdapter
}

func (a codebuddyAdapter) ProbeCommand() []string {
	return []string{"codebuddy", "--help"}
}

var codebuddyModelsRe = regexp.MustCompile(`Currently supported:\s*\(([^)]*)\)`)

func (a codebuddyAdapter) ParseModels(text string) ([]string, error) {
	match := codebuddyModelsRe.FindStringSubmatch(stripANSI(text))
	if match == nil {
		return nil, fmt.Errorf("no 'Currently supported: (...)' in codebuddy --help output")
	}
	models := []string{}
	for _, item := range strings.Split(match[1], ",") {
		item = strings.TrimSpace(item)
		if item != "" && !contains(models, item) {
			models = append(models, item)
		}
	}
	if len(models) == 0 {
		return nil, fmt.Errorf("empty model list in codebuddy --help output")
	}
	return models, nil
}

// --------------------------------------------------------------------------
// Registry
// --------------------------------------------------------------------------

var codexPermissions = map[string]string{
	"workspace": "workspace-write",
	"readonly":  "read-only",
	"full":      "danger-full-access",
}

// DefaultAdapters returns the built-in adapters in display order.
func DefaultAdapters() []Adapter {
	return []Adapter{
		mcodeAdapter{baseAdapter{"mcode", true, "mcode provider list --json"}},
		codexAdapter{baseAdapter{"codex", true, "codex debug models"}},
		claudeAdapter{baseAdapter{"claude", true, "claude --help"}},
		piAdapter{baseAdapter{"pi", false, "pi --list-models"}},
		qoderAdapter{baseAdapter{"qoder", true, "qoder --list-models"}},
		codebuddyAdapter{baseAdapter{"codebuddy", false, "codebuddy --help"}},
	}
}

// --------------------------------------------------------------------------
// Helpers
// --------------------------------------------------------------------------

// modelIDOf normalizes one model entry that may be a string or an object.
func modelIDOf(value any) string {
	switch typed := value.(type) {
	case string:
		return strings.TrimSpace(typed)
	case map[string]any:
		for _, key := range []string{"id", "model", "name", "slug", "modelId"} {
			candidate, ok := typed[key].(string)
			if ok && strings.TrimSpace(candidate) != "" {
				return strings.TrimSpace(candidate)
			}
		}
	}
	return ""
}

func contains(values []string, value string) bool {
	for _, item := range values {
		if item == value {
			return true
		}
	}
	return false
}

var ansiRe = regexp.MustCompile("\x1b\\[[0-9;?]*[A-Za-z]")

// stripANSI removes ANSI escape sequences from CLI output.
func stripANSI(text string) string {
	return ansiRe.ReplaceAllString(text, "")
}
