# Yifang

**Decide with your strongest model. Execute with your cheapest.**

Yifang is a Claude Code skill that splits a coding task into two roles. The **decision agent** — the model you are talking to — reads the request, decides whether delegation is worth it, writes a Markdown brief, and reviews the result. The **executing agent** — `mcode`, `codex`, `claude`, or `qoder` — implements the task from the brief alone.

One executable hides the differences between the four CLIs behind a single interface, so the decision agent never has to remember each tool's flags, sandbox model, session format, or output shape.

![Yifang workflow: route the task, write a brief, run one of four CLIs, review the JSON result, then accept or rework](assets/yifang-flow.svg)

## Why

- **Lower token cost.** Most tokens in a coding task go to implementation. Moving that work to a cheaper CLI cuts the bill without lowering the quality of the plan or the review.
- **Judgment stays where it belongs.** Scope, acceptance criteria, and verification are decided by the stronger model; naming and local implementation are left to the executor.
- **One interface, four tools.** Switch executing agents without rewriting commands. Agent and effort are chosen once and persisted.
- **Verification is not delegated.** The decision agent runs the acceptance commands itself instead of trusting the executor's summary.

## Supported agents

| CLI | `run` | Read-only mode | How it is driven |
|---|---|---|---|
| `mcode` | Yes | No — exits with code 5 | `mcode exec --permission smart` under `workspace` |
| `codex` | Yes | Yes | `codex exec` with `workspace-write` / `read-only` sandbox |
| `claude` | Yes | Yes | `claude -p` with `acceptEdits` + a test/build allowlist, or `plan` |
| `qoder` | Yes | Yes | `qoder -p` with `accept_edits` / `default` |
| `pi` | Discovery only | — | Listed and model-probed, but not runnable |
| `codebuddy` | Discovery only | — | Listed and model-probed, but not runnable |

The mappings in [`references/agents.md`](references/agents.md) were last verified against: mcode 0.7.10, codex-cli 0.172.0, claude 2.1.332, qodercli 1.1.95. Re-check them after upgrading a CLI.

## Requirements

- **No Go, Python, or Node.js runtime is needed** to use a released executable. **Go 1.24+** is needed only when building from source.
- A POSIX shell with `curl` or `wget` on Unix, or PowerShell on Windows, is needed only for the first download.
- **At least one executing CLI** installed and authenticated: `mcode`, `codex`, `claude`, or `qoder`.
- **Claude Code**, for the skill to activate automatically. The executable also works on its own.

## Install

Install the skill at user scope:

```bash
git clone git@github.com:unfallenwill/yifang.git ~/.claude/skills/yifang
~/.claude/skills/yifang/scripts/yifang list --no-models
```

Or vendor it into one project:

```bash
git clone git@github.com:unfallenwill/yifang.git .claude/skills/yifang
.claude/skills/yifang/scripts/yifang list --no-models
```

Check that the executable can see your CLIs:

```bash
~/.claude/skills/yifang/scripts/yifang list --no-models
```

The output is a JSON array with `installed`, `path`, and `supported` for each known CLI. `--no-models` performs installation detection only and starts no subprocesses.

> **Windows:** use `scripts\yifang.ps1`; the launcher downloads the binary on first use. The binary is cached under `%LOCALAPPDATA%\Yifang`.

## First run

Agent and effort are stored once per project in `.yifang/config.json`, resolved against the current working directory — the project you invoke the skill from, not the skill directory. Run the examples below from the project root.

```bash
# Define $AB for the examples below.
AB=~/.claude/skills/yifang/scripts/yifang

# Is initialization complete?
"$AB" status

# Pick an executor and a default effort.
"$AB" config set --agent codex --effort medium
```

`status` always exits 0 and prints:

```json
{
  "initialized": true,
  "path": "C:\\Users\\you\\project\\.yifang\\config.json",
  "config": { "agent": "codex", "effort": "medium" },
  "errors": []
}
```

To change the defaults, run `config set` again. To be prompted from scratch, delete `.yifang/config.json`. The file contains personal settings; add `.yifang/` to the project's `.gitignore` and do not commit it.

## Usage

### 1. Write the brief

The brief is a Markdown file passed to the executor on stdin. It must stand alone: the executor cannot see your conversation. Follow the template in [`references/brief-guide.md`](references/brief-guide.md).

```markdown
# Task: Add input validation to clamp()

## Goal
`clamp(value, low, high)` rejects invalid bounds instead of silently returning a wrong value.

## Scope
- In scope: `src/clamp.py`, `tests/test_clamp.py`
- Out of scope: callers in `src/pipeline.py`

## Acceptance criteria
1. `clamp(5, 0, 3) == 3`, `clamp(-1, 0, 3) == 0`, and `clamp(2, 0, 3) == 2`.
2. `clamp(1, 5, 2)` raises `ValueError`.

## Verification
- `python3 -m pytest tests/test_clamp.py -q` — exits 0 and prints `4 passed`.
```

### 2. Run the executor

```bash
# Always inspect the generated command line the first time.
"$AB" run --brief ./brief.md --cwd ./project --dry-run

# Then execute.
"$AB" run --brief ./brief.md --cwd ./project
```

`--dry-run` validates the brief, the working directory, and the agent installation, then prints the exact command it would run — without invoking the agent. Run it from the target `--cwd`, because `claude` has no `--cwd` flag and inherits the process directory.

### 3. Review the result

The executable writes one JSON object to stdout:

```json
{
  "exit_code": 0,
  "agent_exit_code": 0,
  "error_category": null,
  "final_message": "Added validation and four tests...",
  "session_id": "…",
  "duration_seconds": 42.7,
  "stdout": "…",
  "stderr": "",
  "agent": "codex",
  "permission": "workspace",
  "effort": "medium",
  "model": null,
  "cwd": "C:\\path\\to\\project",
  "brief": "C:\\path\\to\\brief.md",
  "command": ["codex", "exec", "..."]
}
```

Check every acceptance criterion in the brief and **run the verification commands yourself**. `exit_code` is the wrapper's code; the executor's original code is `agent_exit_code`. If the result fails, write the failed criteria and the actual output into a rework brief and run again.

## Commands

| Command | Purpose |
|---|---|
| `run` | Execute one brief with one agent |
| `list` | Show installed CLIs; probe their model lists unless `--no-models` |
| `status` | Report whether the project config exists and is valid |
| `config set` | Persist the default agent and effort |

Every command has a man-style `-h` page (`SYNOPSIS`, `NAME`, `DESCRIPTION`, `OPTIONS`, `EXAMPLES`, `EXIT STATUS`, `SEE ALSO`). The help text is authoritative for argument semantics.

### `run` options

| Option | Default | Meaning |
|---|---|---|
| `--brief PATH` | required | UTF-8 Markdown file; its full content is sent on stdin |
| `--cwd DIR` | current directory | Working directory of the executor process |
| `--agent` | project config | `mcode` \| `codex` \| `claude` \| `qoder`; explicit value wins |
| `--effort` | project config | `low` \| `medium` \| `high`; explicit value wins |
| `--model ID` | CLI default | Pass a specific model; no tier-based model selection is done |
| `--permission` | `workspace` | `workspace` \| `readonly` \| `full` |
| `--timeout SECONDS` | `1800` | Kill the executor after this many seconds |
| `--resume ID` | new session | Continue an earlier session with the same agent and cwd |
| `--dry-run` | off | Validate and print the command without executing |
| `--no-verify-tools` | off | `claude` only: do not pre-approve test/build commands |

## Permissions

| Policy | `mcode` | `codex` | `claude` | `qoder` |
|---|---|---|---|---|
| `workspace` (default) | `--permission smart` | `workspace-write` | `acceptEdits` + allowlist | `accept_edits` |
| `readonly` | **unsupported** (exit 5) | `read-only` | `plan` | `default` |
| `full` | `--permission full` | sandbox bypass | permissions bypass | `bypass_permissions` |

`full` is never inferred; it must be requested explicitly. Use it only in an isolated environment.

Under `workspace`, `claude` may run an allowlist of test, build, and inspection commands (`python3`, `python`, `pytest`, `npm`, `pnpm`, `npx`, `yarn`, `node`, `go`, `cargo`, `make`, `git diff`, `git status`, `git ls-files`). Use `--no-verify-tools` to remove the allowlist, but then the decision agent must perform verification itself.

## Routing in 30 seconds

Before any delegation, [`references/routing.md`](references/routing.md) is applied in order: exclude non-delegable work, check whether delegation is cost-effective, then assign a tier.

| Tier | Use when | Resource |
|---|---|---|
| **L0** | 1–2 edits, location known, no interface change, no verification beyond tests | Do it yourself |
| **L1** | ≥3 edits or commands, confined to one module or a few files, acceptance expressible as commands | One executor, one brief |
| **L2** | Cross-module change, interface/data migration, or needs multiple subtasks | One executor per subtask |

Non-delegable work is excluded before tier assignment and is also handled by the decision agent: architectural decisions, requirements clarification, reviewing someone else's work, irreversible or high-impact changes, and work that requires reading most of the codebase before it can be described.

A single brief should not exceed 80 lines. If it must, the task is not understood well enough yet — explore it yourself first.

## Session reuse

`run` returns a `session_id`. Pass it to `--resume` to continue the same executor session:

```bash
"$AB" run --brief ./fix.md --cwd ./project --resume <session_id>
```

- A session is bound to one agent **and** one working directory. Changing either invalidates it.
- Reuse accumulates context, tokens, and potentially irrelevant history.
- Every `run` starts a new session unless `--resume` is supplied.
- Rework a failed task at most twice; after the third failure, the decision agent takes over.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `2` | Argument error, missing brief, invalid effort, or `not_initialized` |
| `3` | Executing CLI not installed |
| `4` | Authentication failure |
| `5` | Unsupported combination (currently `mcode` + `readonly`) |
| `6` | Timeout |
| `7` | Executor exited nonzero for a reason other than authentication |
| `8` | `--cwd` is not a directory |

## Extending

Each CLI is one adapter in [`internal/agent/adapters.go`](internal/agent/adapters.go). `agent.DefaultAdapters` supplies the built-in display order; `agent.NewRegistry` owns lookup and runnable filtering without package-level mutable state.

To add an executable agent:

1. Implement the `ExecutableAdapter` interface: `Name()`, `Runnable()`, `ModelsSource()`, `BuildCommand(spec)`, `ExtractFinalMessage(stdout)`, `ExtractSessionID(stdout)`, `ProbeCommand()`, and `ParseModels(text)`.
2. Implement `ExtractSessionID` so it returns `""` on unparseable output — it must never fail.
3. Add the adapter to `DefaultAdapters`, or pass it to `agent.NewRegistry` from a custom entry point.

For a discovery-only tool, implement `Adapter` without `BuildCommand` and register it the same way; the discovery order is derived automatically. See [`references/agents.md`](references/agents.md) for the full mapping tables.

## Repository layout

```text
yifang/
├── SKILL.md                  # Skill instructions loaded by Claude Code
├── README.md
├── Makefile                  # Build, install, and cross-compile targets
├── go.mod
├── assets/
│   └── yifang-flow.svg # Workflow diagram used in this README
├── cmd/yifang/main.go        # Thin process entry point
├── scripts/
│   ├── yifang                # Universal Unix launcher
│   ├── yifang.ps1            # Universal Windows launcher
│   ├── install.sh            # Release downloader for Unix
│   └── install.ps1           # Release downloader for Windows
├── internal/
│   ├── agent/                # Agent adapters and immutable registry
│   ├── cli/                  # Cobra commands, output models, help, and tests
│   ├── config/               # Typed config store and validation
│   ├── process/              # os/exec runner and platform shims
│   └── run/                  # Run orchestration and model probing
├── references/
│   ├── routing.md            # When to delegate, and at which tier
│   ├── brief-guide.md        # Brief template and acceptance criteria
│   └── agents.md             # Per-CLI mappings, outputs, exit codes
└── internal/cli/testdata/dry_run.json # Pinned command lines
```

`.yifang/config.json` is created in the project you invoke the skill from, so it never lives in this repository.

## Development

Tests use Go's standard `testing` package with injected fakes and temporary directories. Run them from the skill root:

```bash
go test ./...
```

`internal/cli/testdata/dry_run.json` pins the exact command line each adapter builds, and the Go tests replay every case against it. Update it deliberately when an argument mapping changes.

Build the executable for the current platform with `make build`; `make build-all` cross-compiles for every supported platform.

## Releasing

Pushing a `v*` tag runs the GoReleaser workflow and publishes archives for Linux, macOS, and Windows on amd64 and arm64, plus `checksums.txt`. The launchers download the matching archive and verify its SHA-256 checksum. Update the default version in `scripts/yifang`, `scripts/install.sh`, `scripts/yifang.ps1`, and `scripts/install.ps1` when the default install version changes, or set `YIFANG_VERSION`/pass an explicit version.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `yifang: command not found` | Run `./scripts/yifang --help` from the skill root (Windows: `scripts\yifang.ps1 --help`), or `make build && make install` if you have Go |
| `error_category: not_initialized` (exit 2) | Run `config set --agent … --effort …` |
| Exit 3 | Install the CLI or put it on `PATH`; check with `list --no-models` |
| Exit 4 | Authenticate the CLI as you normally would, then retry |
| Exit 5 | `mcode` has no read-only mode; choose `codex`, `claude`, or `qoder` |
| Exit 6 | Raise `--timeout` for long builds |
| `--resume` fails | Reuse a session only with the same agent and the same `--cwd` |

## Documentation

| File | Contents |
|---|---|
| [`SKILL.md`](SKILL.md) | The workflow Claude Code follows when the skill triggers |
| [`references/routing.md`](references/routing.md) | Non-delegable cases, cost rules, tiers, worked examples |
| [`references/brief-guide.md`](references/brief-guide.md) | Brief template, observable acceptance criteria, pre-delivery checks |
| [`references/agents.md`](references/agents.md) | Per-CLI commands, permissions, output extraction, exit codes |

## Safety notes

- The default `workspace` policy lets the executor edit inside the working directory. `full` disables the sandbox entirely.
- Executing agents are instructed not to commit or push. Review the diff before you do.
- Briefs travel on stdin, so they do not hit argument-length limits or appear in `ps`.
- `.yifang/config.json` holds personal settings; add `.yifang/` to the project's `.gitignore` and keep it out of commits.
