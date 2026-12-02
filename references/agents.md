# Executing-agent argument mappings

The `scripts/agent_bridge.py` script constructs command lines according to this document. The executing agent and effort are fixed during initialization and stored in `.agent-bridge/config.json` under the invoking working directory; `--agent` and `--effort` are per-invocation overrides.

The `references/models.json` file is retained but no longer participates in model selection: the script does not select models by tier. It uses a model only when `--model` is explicitly supplied; otherwise each CLI uses its default model.

Verified versions: mcode 0.7.10 / codex-cli 0.172.0 / claude 2.1.332 / qodercli 1.1.95.

## `list`: discovery and model probing

`list` lists locally installed agent CLIs in this fixed order: **mcode, codex, claude, pi, qoder, codebuddy**, and probes available models for installed entries.

| agent | supported | Probe command | Parsing method |
|---|---|---|---|
| mcode | Yes (`run` supported) | `mcode provider list --json` | JSON `providers[].models`; extract each model id. An empty array on the local machine is normal. |
| codex | Yes (`run` supported) | `codex debug models` | JSON `models[].slug`; extract the slug list. |
| claude | Yes (`run` supported) | `claude --help` | Aliases `fable` / `opus` / `sonnet` in the `--model` option description. |
| pi | **No (discovery only)** | `pi --list-models` | Table; skip the header and combine the first two columns of each row as `provider/model`. |
| qoder | Yes (`run` supported) | `qoder --list-models` | Skip the initial `MODEL` header; each remaining row contains one model. |
| codebuddy | **No (discovery only)** | `codebuddy --help` | Comma-separated list inside `Currently supported: (...)` on the `--model` line. |

**pi and codebuddy support discovery and model probing only; `run` does not support them**: `run --agent` accepts only mcode / codex / claude / qoder.

### Output fields

`list` writes a JSON **array** to stdout and always exits 0. Each entry contains:

| Field | Meaning |
|---|---|
| `agent` | Agent name |
| `installed` | Whether the executable was found on PATH |
| `path` | Absolute executable path; `null` if not installed |
| `supported` | Whether `run` can execute it; `true` for mcode / codex / claude / qoder, `false` for pi / codebuddy |
| `models` | Array of model ids; `null` if not probed, probing failed, or not installed |
| `models_source` | Command used for probing (also recorded for uninstalled entries) |
| `models_error` | Why probing failed; `null` on success |

### Behavioral constraints

- `--no-models`: perform installation detection only, **starting no subprocesses**; every `models` value is `null`.
- Probe installed entries only; for uninstalled entries, both `path` and `models` are `null`.
- Subprocess timeout is 30 seconds. On Windows, `.cmd` / `.bat` files are launched through `cmd.exe /d /c <resolved>`; output is decoded as UTF-8 with `errors="replace"`, and ANSI control sequences are removed.
- Probe failures, timeouts, and parse failures **do not** make `list` fail: the affected entry has `models` set to `null` and `models_error` explaining why; all other entries are returned normally, and the exit code remains 0.

## Unified interface

```
agent_bridge.py run [--agent <mcode|codex|claude|qoder>] --brief <file.md> --cwd <dir>
                    [--model <id>] [--effort <low|medium|high>] [--permission <workspace|readonly|full>]
                    [--resume <session_id>] [--timeout <seconds>] [--no-verify-tools] [--dry-run]
agent_bridge.py list [--no-models]
agent_bridge.py status
agent_bridge.py config set --agent <mcode|codex|claude|qoder> --effort <low|medium|high>
agent_bridge.py -h
agent_bridge.py run -h
agent_bridge.py list -h
agent_bridge.py status -h
agent_bridge.py config -h
agent_bridge.py config set -h
```

Every command supports `-h` / `--help`, producing a man-style plain-text page: `SYNOPSIS` (invocation syntax), `NAME` (one-line description), `DESCRIPTION` (behavior), `OPTIONS` (all arguments), `EXAMPLES` (invocation examples), `EXIT STATUS` (exit codes), and `SEE ALSO` (related commands and documentation); the top-level page also includes `COMMANDS` and `FILES`. The `-h` output is authoritative for argument semantics, valid values, and exit codes; this document is only an overview and does not reproduce the full help text.

- The entire brief is supplied through **stdin**. mcode uses `--input -`; codex and claude end with `-`; qoder's `-p` reads stdin directly without a positional argument. Long briefs therefore do not exceed argument-length limits or appear in `ps`.
- `--agent` and `--effort` are both **optional**; when omitted, the script reads them from `./.agent-bridge/config.json` (relative to the current working directory, not the skill directory). If either value is unavailable, the script reports an error; there are no fallback defaults.
- `status` always exits 0 and writes `{"initialized": bool, "path": str, "config": obj|null, "errors": [str]}` to stdout. A missing file, malformed JSON, missing fields, and invalid values all produce `initialized=false` with an explanation in `errors`.
- Both `config set` arguments are required. Invalid values exit 2 without writing the file. On success, the script writes a temporary file in the same directory, then atomically commits it with `os.replace`, and outputs `{"ok": true, "path": ..., "config": {...}}`.
- `--dry-run` does not execute the agent, but **still validates** the brief, cwd, and whether the agent is installed. stderr prints one complete command whose stdin redirection uses the absolute brief path; stdout prints JSON (`command` is an array). Run it from the target `--cwd`: claude has no `--cwd` argument, so its working directory otherwise differs from the real run.
- `--resume <session_id>` is optional: omit it for a new session or supply it to continue that session (see "Session reuse").

## Agent / effort resolution order

| Value | Order (first available wins) |
|---|---|
| agent | Explicit `--agent` > `agent` in config.json > missing (error) |
| effort | Explicit `--effort` > `effort` in config.json > missing (error) |

- Without a valid config and without `--agent` / `--effort`, `run` exits 2 with `error_category` set to `not_initialized`; the message says to run `config set` first.
- When `--model` is omitted, the CLI's default model is used; only an explicit `--model` overrides it. The script does not select models by tier.
- Complete explicit arguments do not depend on config.json: `run` proceeds even if the configuration file is malformed or invalid.

## Permissions

| Unified policy | mcode | codex | claude | qoder |
|---|---|---|---|---|
| `workspace` (default) | `--permission smart` | `--sandbox workspace-write` | `--permission-mode acceptEdits` + `--allowedTools <verification allowlist>` | `--permission-mode accept_edits` |
| `readonly` | **Not supported**; exit code 5 | `--sandbox read-only` | `--permission-mode plan` | `--permission-mode default` (file writes denied in print mode) |
| `full` | `--permission full` | `--dangerously-bypass-approvals-and-sandbox` | `--permission-mode bypassPermissions --allow-dangerously-skip-permissions` | `--permission-mode bypass_permissions` |

`full` must be explicitly supplied; the script never infers it.

The claude `--allowedTools` allowlist is: `Bash(python3:*), Bash(python:*), Bash(pytest:*), Bash(npm:*), Bash(pnpm:*), Bash(npx:*), Bash(yarn:*), Bash(node:*), Bash(go:*), Bash(cargo:*), Bash(make:*), Bash(git diff:*), Bash(git status:*), Bash(git ls-files:*)`. It allows test, build, and inspection commands only, not arbitrary Bash. `--no-verify-tools` disables the allowlist; claude can then edit but cannot verify its own work.

## Complete command line for each agent

**mcode**
```
mcode exec --cwd <dir> --output-format json --effort <effort> --permission <policy> --prompt-mode coding --timeout <n>s [--model <id>] --input -
```
`--prompt-mode coding` is fixed; `readonly` is not supported.

**codex**
```
codex exec --cd <dir> --json --skip-git-repo-check [--sandbox <mode> | --dangerously-bypass-approvals-and-sandbox] -c model_reasoning_effort=<effort> [--model <id>] -
```
`--skip-git-repo-check` allows execution outside a git directory. Effort is passed as a `-c` configuration override.

**claude**
```
claude -p --output-format json --permission-prompts none --permission-mode <mode> [--allow-dangerously-skip-permissions] --effort <effort> [--model <id>] [--allowedTools <allowlist>] -
```
There is no `--cwd` argument; the subprocess cwd determines the working directory. The script starts the subprocess with `cwd=<dir>`; copying and running the dry-run command line from another directory **does not** change directories.

**qoder**
```
qoder -p --output-format json --permission-mode <mode> --reasoning-effort <effort> --cwd <dir> [--model <id>]
```
The prompt is read from **stdin** (`-p` mode); there is no positional argument or trailing `-`. The script passes `--cwd` directly. All three permission modes are supported; no `UnsupportedPermission` handling is needed.

## Session reuse (`--resume <session_id>`)

The `run` output for all four executing agents contains `session_id`: the id of the session in which the execution ran (`null` for `--dry-run`). Supplying it to the next `run --resume <id>` continues the same session.

| agent | Resume syntax |
|---|---|
| mcode | Add `--session <id>` after `--prompt-mode coding` |
| codex | Change to `codex exec resume <id> --json --skip-git-repo-check ...`, **without `--cd`** |
| claude | Add `--resume <id>` after `--effort <effort>` |
| qoder | Append `--resume <id>` to the command |

Key points:

- **Reuse only with the same agent + same cwd**: a session id is bound to a particular CLI and working directory; changing either invalidates it.
- **Reuse accumulates context**: more turns mean longer context, greater token consumption, and potentially irrelevant history.
- **New sessions remain the default**: the script never resumes implicitly; every `run` starts a new session unless `--resume` is explicitly supplied.
- When resuming codex, the sandbox is expressed as `-c sandbox_mode=workspace-write` / `-c sandbox_mode=read-only` (rather than `--sandbox`); `full` still uses `--dangerously-bypass-approvals-and-sandbox`.

## Output

The script writes **one JSON object to stdout** and does not write a file. Fields:

| Field | Meaning |
|---|---|
| `exit_code` | The script's own exit code; values appear in the table below |
| `agent_exit_code` | Original return code from the executing-agent subprocess (0 on success) |
| `error_category` | `null` / `bad_args` / `bad_cwd` / `not_initialized` / `not_installed` / `unsupported` / `auth` / `agent_failed` / `timeout` |
| `final_message` | Final message extracted from the agent output |
| `session_id` | Id of the session in which this execution ran; `null` for `--dry-run` or when the agent does not report one |
| `duration_seconds` | Elapsed runtime |
| `stdout` / `stderr` | Raw output from the agent subprocess |
| `agent` / `permission` / `effort` / `model` / `cwd` / `brief` / `command` | Echo of this invocation's arguments. For `--dry-run`, `brief` is replaced by `stdin_source`, containing the absolute brief path used in the shell redirection. |

`final_message` extraction: claude uses the JSON `result`; qoder uses the JSON `result` (falling back to raw stdout if JSON parsing fails); codex uses `item.completed / agent_message` from the JSONL event stream; mcode tries `final_message` / `finalMessage` / `result` / `message` / `text` / `output` in order, falling back to raw stdout if none exists.

`session_id` extraction: mcode uses the JSON `sessionId` (then falls back to `session_id`); codex reads JSONL line by line and takes `thread_id` from the event with `type == "thread.started"`; claude / qoder use the JSON `session_id`. The result is `null` whenever extraction fails; extraction never raises an exception.

## Exit codes

| Exit code | Meaning | When it occurs |
|---|---|---|
| 0 | Success | Agent returns 0 |
| 2 | Argument error | Brief does not exist, `--effort` is invalid, argparse reports an error, or initialization is incomplete (`not_initialized`: agent or effort is missing and there is no valid config.json) |
| 3 | Agent not installed | `shutil.which` cannot find it |
| 4 | Authentication failure | Agent exits nonzero and stderr contains login/401-like markers |
| 5 | Unsupported arguments | Currently only mcode + `readonly` |
| 6 | Timeout | Exceeds `--timeout` |
| 7 | Execution failed | Agent exits nonzero for a reason other than authentication |
| 8 | Invalid working directory | `--cwd` is not a directory |

When the agent returns nonzero, the script's own exit code is 4 or 7, and the agent's original code is preserved in `agent_exit_code`.

## Extension: add an agent

In `scripts/agent_bridge.py`, each agent has one adapter class; the module-level `ADAPTERS` registry is the single source of truth.
To add an executable agent, write a class that inherits `ExecutableAdapter`, implement `name` / `models_source` / `build_command(...)` / `extract_final_message(...)` / `probe_command()` / `parse_models(text)`, and register it in `ADAPTERS`. If the CLI supports session resumption, also implement `extract_session_id(stdout_text)` (return `None` if extraction fails; never raise an exception) and handle the `resume` argument in `build_command`.
For a discovery-only agent, inherit `AgentAdapter` without implementing `build_command`.
Define permission mappings in the adapter's own `PERMISSION` dictionary; raise `UnsupportedPermission` for unsupported permission modes, and `run` maps this consistently to exit code 5 / `unsupported`.
Both `AGENTS` (executable) and `DISCOVERY_AGENTS` (discovery order) derive from the registry; the `run` / `list` main flows require no further changes.
