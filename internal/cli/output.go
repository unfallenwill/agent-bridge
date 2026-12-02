package cli

import "github.com/unfallenwill/yifang/internal/config"

type failureOutput struct {
	ExitCode      int    `json:"exit_code"`
	ErrorCategory string `json:"error_category"`
	Message       string `json:"message"`
}

type dryRunOutput struct {
	Agent       string   `json:"agent"`
	Permission  string   `json:"permission"`
	Effort      string   `json:"effort"`
	Model       *string  `json:"model"`
	CWD         string   `json:"cwd"`
	Command     []string `json:"command"`
	SessionID   *string  `json:"session_id"`
	StdinSource string   `json:"stdin_source"`
}

type timeoutOutput struct {
	Agent         string   `json:"agent"`
	Permission    string   `json:"permission"`
	Effort        string   `json:"effort"`
	Model         *string  `json:"model"`
	CWD           string   `json:"cwd"`
	Brief         string   `json:"brief"`
	Command       []string `json:"command"`
	SessionID     *string  `json:"session_id"`
	ExitCode      int      `json:"exit_code"`
	ErrorCategory string   `json:"error_category"`
	Message       string   `json:"message"`
}

type completedOutput struct {
	Agent           string   `json:"agent"`
	Permission      string   `json:"permission"`
	Effort          string   `json:"effort"`
	Model           *string  `json:"model"`
	CWD             string   `json:"cwd"`
	Brief           string   `json:"brief"`
	Command         []string `json:"command"`
	SessionID       *string  `json:"session_id"`
	DurationSeconds float64  `json:"duration_seconds"`
	AgentExitCode   int      `json:"agent_exit_code"`
	FinalMessage    string   `json:"final_message"`
	Stdout          string   `json:"stdout"`
	Stderr          string   `json:"stderr"`
	ErrorCategory   *string  `json:"error_category"`
	ExitCode        int      `json:"exit_code"`
}

type listOutput struct {
	Agent        string   `json:"agent"`
	Installed    bool     `json:"installed"`
	Path         *string  `json:"path"`
	Supported    bool     `json:"supported"`
	Models       []string `json:"models"`
	ModelsSource string   `json:"models_source"`
	ModelsError  *string  `json:"models_error"`
}

type statusOutput struct {
	Initialized bool           `json:"initialized"`
	Path        string         `json:"path"`
	Config      *config.Config `json:"config"`
	Errors      []string       `json:"errors"`
}

type configSetOutput struct {
	OK     bool          `json:"ok"`
	Path   string        `json:"path"`
	Config config.Config `json:"config"`
}
