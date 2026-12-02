package cli

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"time"

	"github.com/spf13/cobra"

	"github.com/unfallenwill/yifang/internal/agent"
	"github.com/unfallenwill/yifang/internal/config"
	"github.com/unfallenwill/yifang/internal/process"
	"github.com/unfallenwill/yifang/internal/run"
)

// Dependencies are the injectable seams used by the command tree.
type Dependencies struct {
	Registry *agent.Registry
	Store    config.Store
	Runner   process.Runner
	Version  string
	Stdout   io.Writer
	Stderr   io.Writer
}

type exitCodeError struct{ code int }

func (e *exitCodeError) Error() string { return "" }

// Run builds and executes the command tree, returning the process exit code.
func Run(args []string, deps Dependencies) int {
	normalizeDependencies(&deps)
	command := NewCommand(deps)
	command.SetArgs(args)
	if err := command.Execute(); err != nil {
		var codeError *exitCodeError
		if errors.As(err, &codeError) {
			return codeError.code
		}
		fmt.Fprintf(deps.Stderr, "yifang: error: %v\n", err)
		return run.ExitBadArgs
	}
	return run.ExitOK
}

func normalizeDependencies(deps *Dependencies) {
	if deps.Stdout == nil {
		deps.Stdout = os.Stdout
	}
	if deps.Stderr == nil {
		deps.Stderr = os.Stderr
	}
	if deps.Runner == nil {
		deps.Runner = process.NewRunner()
	}
	if deps.Registry == nil {
		deps.Registry, _ = agent.DefaultRegistry()
	}
	if deps.Store == nil {
		deps.Store = config.NewFileStore(".", deps.Registry.RunnableNames(), run.EffortLevels)
	}
}

// NewCommand constructs the Cobra command tree.
func NewCommand(deps Dependencies) *cobra.Command {
	normalizeDependencies(&deps)
	service := &run.Service{Registry: deps.Registry, Config: deps.Store, Runner: deps.Runner}
	root := &cobra.Command{
		Use:           "yifang",
		Version:       deps.Version,
		Short:         "route coding tasks to a cheaper executing agent",
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return errors.New("the following arguments are required: command")
		},
	}
	root.SetOut(deps.Stdout)
	root.SetErr(deps.Stderr)
	root.SetHelpFunc(func(cmd *cobra.Command, _ []string) { fmt.Fprint(cmd.OutOrStdout(), topLevelHelp) })
	root.CompletionOptions.DisableDefaultCmd = true
	root.AddCommand(newRunCommand(deps, service))
	root.AddCommand(newListCommand(deps, service))
	root.AddCommand(newStatusCommand(deps))
	root.AddCommand(newConfigCommand(deps))
	return root
}

type runFlags struct {
	agent, effort, brief, cwd, model, permission, resume string
	timeout                                              int
	dryRun, noVerifyTools                                bool
}

func newRunCommand(deps Dependencies, service *run.Service) *cobra.Command {
	var flags runFlags
	cmd := &cobra.Command{
		Use:   "run",
		Short: "run one brief with one execution agent",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			if flags.brief == "" {
				return errors.New("the following arguments are required: --brief")
			}
			if flags.agent != "" && !contains(deps.Registry.RunnableNames(), flags.agent) {
				return fmt.Errorf("argument --agent: invalid choice: %q (choose from %s)", flags.agent, strings.Join(deps.Registry.RunnableNames(), ", "))
			}
			if flags.effort != "" && !contains(run.EffortLevels, flags.effort) {
				return fmt.Errorf("argument --effort: invalid choice: %q (choose from %s)", flags.effort, strings.Join(run.EffortLevels, ", "))
			}
			if !contains(run.Permissions, flags.permission) {
				return fmt.Errorf("argument --permission: invalid choice: %q (choose from %s)", flags.permission, strings.Join(run.Permissions, ", "))
			}
			outcome, err := service.Run(cmd.Context(), run.Request{
				Agent: flags.agent, Effort: flags.effort, BriefPath: flags.brief,
				CWD: flags.cwd, Model: flags.model, Permission: flags.permission,
				Resume: flags.resume, Timeout: flags.timeout,
				VerifyTools: !flags.noVerifyTools, DryRun: flags.dryRun,
			})
			if err != nil {
				var exitError *run.ExitError
				if errors.As(err, &exitError) {
					if writeErr := writeJSON(deps.Stdout, failureOutput{ExitCode: exitError.Code, ErrorCategory: exitError.Category, Message: exitError.Message}); writeErr != nil {
						return writeErr
					}
					return &exitCodeError{code: exitError.Code}
				}
				return err
			}
			if outcome.DryRun {
				fmt.Fprintln(deps.Stderr, shellQuoteCommand(outcome.Command)+" < "+shellQuote(outcome.BriefPath))
				if err := writeJSON(deps.Stdout, dryRunOutput{
					Agent: outcome.Agent, Permission: outcome.Permission, Effort: outcome.Effort,
					Model: optional(outcome.Model), CWD: outcome.CWD, Command: outcome.Command,
					SessionID: optional(outcome.SessionID), StdinSource: outcome.BriefPath,
				}); err != nil {
					return err
				}
				return nil
			}
			if outcome.ErrorCategory == "timeout" {
				if err := writeJSON(deps.Stdout, timeoutOutput{
					Agent: outcome.Agent, Permission: outcome.Permission, Effort: outcome.Effort,
					Model: optional(outcome.Model), CWD: outcome.CWD, Brief: outcome.BriefPath,
					Command: outcome.Command, SessionID: optional(outcome.SessionID),
					ExitCode: outcome.ExitCode, ErrorCategory: "timeout",
					Message: fmt.Sprintf("agent timed out after %ds", flags.timeout),
				}); err != nil {
					return err
				}
				return &exitCodeError{code: outcome.ExitCode}
			}
			output := completedOutput{
				Agent: outcome.Agent, Permission: outcome.Permission, Effort: outcome.Effort,
				Model: optional(outcome.Model), CWD: outcome.CWD, Brief: outcome.BriefPath,
				Command: outcome.Command, SessionID: optional(outcome.SessionID),
				DurationSeconds: roundSeconds(outcome.Duration), AgentExitCode: outcome.AgentExitCode,
				FinalMessage: outcome.FinalMessage, Stdout: outcome.Stdout, Stderr: outcome.Stderr,
				ExitCode: outcome.ExitCode,
			}
			if outcome.ErrorCategory != "" {
				output.ErrorCategory = optional(outcome.ErrorCategory)
			}
			if err := writeJSON(deps.Stdout, output); err != nil {
				return err
			}
			if outcome.ExitCode != run.ExitOK {
				return &exitCodeError{code: outcome.ExitCode}
			}
			return nil
		},
	}
	cmd.Flags().StringVar(&flags.agent, "agent", "", "execution agent")
	cmd.Flags().StringVar(&flags.brief, "brief", "", "path to the brief file")
	cmd.Flags().StringVar(&flags.cwd, "cwd", "", "working directory of the agent process")
	cmd.Flags().StringVar(&flags.model, "model", "", "model id for this run")
	cmd.Flags().StringVar(&flags.effort, "effort", "", "reasoning effort")
	cmd.Flags().StringVar(&flags.permission, "permission", "workspace", "permission mode")
	cmd.Flags().StringVar(&flags.resume, "resume", "", "session id to continue")
	cmd.Flags().IntVar(&flags.timeout, "timeout", 1800, "seconds before the agent subprocess is killed")
	cmd.Flags().BoolVar(&flags.dryRun, "dry-run", false, "print the generated command line without executing the agent")
	cmd.Flags().BoolVar(&flags.noVerifyTools, "no-verify-tools", false, "claude only: do not pre-approve test and build commands")
	cmd.SetHelpFunc(func(cmd *cobra.Command, _ []string) { fmt.Fprint(cmd.OutOrStdout(), runHelp) })
	return cmd
}

func newListCommand(deps Dependencies, service *run.Service) *cobra.Command {
	var noModels bool
	cmd := &cobra.Command{
		Use:   "list",
		Short: "show installed agent CLIs and their models",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			rows := service.List(cmd.Context(), noModels)
			out := make([]listOutput, 0, len(rows))
			for _, row := range rows {
				out = append(out, listOutput{
					Agent: row.Agent, Installed: row.Installed, Path: optional(row.Path),
					Supported: row.Supported, Models: row.Models, ModelsSource: row.ModelsSource,
					ModelsError: optional(row.ModelsError),
				})
			}
			return writeJSON(deps.Stdout, out)
		},
	}
	cmd.Flags().BoolVar(&noModels, "no-models", false, "only report whether each agent CLI is installed")
	cmd.SetHelpFunc(func(cmd *cobra.Command, _ []string) { fmt.Fprint(cmd.OutOrStdout(), listHelp) })
	return cmd
}

func newStatusCommand(deps Dependencies) *cobra.Command {
	cmd := &cobra.Command{
		Use:   "status",
		Short: "report whether the project config exists and is valid",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			cfg, err := deps.Store.Load()
			output := statusOutput{Path: deps.Store.Path(), Errors: []string{}}
			if err == nil {
				output.Initialized = true
				output.Config = &cfg
			} else {
				output.Errors = config.Messages(err)
			}
			return writeJSON(deps.Stdout, output)
		},
	}
	cmd.SetHelpFunc(func(cmd *cobra.Command, _ []string) { fmt.Fprint(cmd.OutOrStdout(), statusHelp) })
	return cmd
}

func newConfigCommand(deps Dependencies) *cobra.Command {
	configCmd := &cobra.Command{
		Use:   "config",
		Short: "read or write persistent settings",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			return errors.New("the following arguments are required: command")
		},
	}
	configCmd.SetHelpFunc(func(cmd *cobra.Command, _ []string) { fmt.Fprint(cmd.OutOrStdout(), configHelp) })
	setCmd := &cobra.Command{
		Use:   "set",
		Short: "store the execution agent and effort level",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			agentName, _ := cmd.Flags().GetString("agent")
			effort, _ := cmd.Flags().GetString("effort")
			if agentName == "" {
				return errors.New("the following arguments are required: --agent")
			}
			if effort == "" {
				return errors.New("the following arguments are required: --effort")
			}
			if !contains(deps.Registry.RunnableNames(), agentName) {
				return writeAndExit(deps.Stdout, failureOutput{
					ExitCode: run.ExitBadArgs, ErrorCategory: "bad_args",
					Message: "--agent must be one of " + strings.Join(deps.Registry.RunnableNames(), ", "),
				}, run.ExitBadArgs)
			}
			if !contains(run.EffortLevels, effort) {
				return writeAndExit(deps.Stdout, failureOutput{
					ExitCode: run.ExitBadArgs, ErrorCategory: "bad_args",
					Message: "--effort must be one of " + strings.Join(run.EffortLevels, ", "),
				}, run.ExitBadArgs)
			}
			cfg := config.Config{Agent: agentName, Effort: effort}
			if err := deps.Store.Save(cfg); err != nil {
				return writeAndExit(deps.Stdout, failureOutput{ExitCode: run.ExitBadArgs, ErrorCategory: "bad_args", Message: "cannot write config file: " + err.Error()}, run.ExitBadArgs)
			}
			return writeJSON(deps.Stdout, configSetOutput{OK: true, Path: deps.Store.Path(), Config: cfg})
		},
	}
	setCmd.Flags().String("agent", "", "execution agent")
	setCmd.Flags().String("effort", "", "default effort level")
	setCmd.SetHelpFunc(func(cmd *cobra.Command, _ []string) { fmt.Fprint(cmd.OutOrStdout(), configSetHelp) })
	configCmd.AddCommand(setCmd)
	return configCmd
}

func writeAndExit(w io.Writer, value any, code int) error {
	if err := writeJSON(w, value); err != nil {
		return err
	}
	return &exitCodeError{code: code}
}

func writeJSON(w io.Writer, value any) error {
	encoder := json.NewEncoder(w)
	encoder.SetIndent("", "  ")
	encoder.SetEscapeHTML(false)
	return encoder.Encode(value)
}

func optional(value string) *string {
	if value == "" {
		return nil
	}
	return &value
}

func roundSeconds(duration time.Duration) float64 {
	return float64(int64(duration.Seconds()*100+0.5)) / 100
}

func contains(values []string, target string) bool {
	for _, value := range values {
		if value == target {
			return true
		}
	}
	return false
}

func shellQuote(value string) string {
	if value == "" {
		return "''"
	}
	safe := true
	for _, r := range value {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9':
		case strings.ContainsRune("@%+=:,./-_", r):
		default:
			safe = false
		}
	}
	if safe {
		return value
	}
	return "'" + strings.ReplaceAll(value, "'", `'"'"'`) + "'"
}

func shellQuoteCommand(command []string) string {
	parts := make([]string, len(command))
	for i, part := range command {
		parts[i] = shellQuote(part)
	}
	return strings.Join(parts, " ")
}
