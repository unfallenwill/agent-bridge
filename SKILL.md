---
name: yifang
description: >-
  For coding-change requests—new features, bug fixes, refactors/optimizations,
  migrations/upgrades, bulk replacements, tests, scripts—especially multi-file or
  ≥3 edits: load this skill as the first tool call, before ls/read/grep. It
  decides whether to delegate to a cheaper CLI (mcode/codex/claude/qoder) or do
  it directly, writes the brief, runs it, and reviews the result. Also trigger
  when asked to delegate, use a cheaper model, save tokens, or let codex/mcode
  write; prefer it over built-in subagents for delegated coding. Do NOT trigger
  for investigation, research, planning, design discussion, documentation, code
  review, or Q&A; nor for comment-only or trivial one- or two-line edits (typos,
  formatting, translation) or when the user says to do it yourself.
---

# Yifang

Separate decision-making from execution: the current agent understands the requirements, decides whether delegation is worthwhile, writes the brief, and reviews the result; the executing agent works solely from the brief. The goal is to reduce total token cost while maintaining delivery quality.

Select the executing agent and effort once during initialization and save them to `.yifang/config.json` in the invoking project's working directory; keep these defaults thereafter. `--agent` and `--effort` are explicit overrides for individual invocations only.

The stable entry point is `scripts/yifang` in this skill directory (`scripts/yifang.ps1` on Windows). `$AB` below denotes that launcher's absolute path. On first invocation it checks the user cache for `bin/yifang`; when the binary is missing or the requested version changes, it downloads the matching GitHub Release archive, verifies its SHA-256 checksum, installs it atomically, and then executes it. The cache defaults to `$XDG_CACHE_HOME/yifang` or `$HOME/.cache/yifang` on Unix, and `%LOCALAPPDATA%\\Yifang` on Windows. Override it with `YIFANG_CACHE_DIR` and select a release with `YIFANG_VERSION`. No Go toolchain is needed for this path; `make build` (Go 1.24+) remains a developer fallback. The cwd when the skill loads is the user's project directory; do not invoke the launcher through a relative path. The config file (`.yifang/config.json`) is resolved against that working directory, not against the skill directory.

## Bootstrap (first run)

Before the initialization step, run `$AB status`. The launcher performs the platform/version check and first-use download automatically. If the download fails because the release is unavailable or the network is blocked, report the installer's error and stop; do not continue the workflow with a missing binary.

## Initialization (persist preferences)

1. On every invocation of this skill, run `$AB status` first and let the executable determine whether initialization is complete. **The decision-making agent (the current agent) must perform this step itself; do not delegate it to the executing agent**—the executing agent has no AskUserQuestion tool and cannot choose preferences on the user's behalf.

   ```bash
   $AB status
   ```

   stdout is JSON: `{"initialized": bool, "path": str, "config": obj|null, "errors": [str]}`. The exit code is always 0.

   - `initialized=true`: `<working directory>/.yifang/config.json` (resolved against the invoking agent's current working directory, i.e. the user's project, not the skill directory) exists and contains valid values; proceed directly to "Workflow".
   - `initialized=false`: the file is missing, the JSON is malformed, required fields are absent, or values are invalid; `errors` explains why.
2. If `initialized=false`, use the **AskUserQuestion tool to ask both questions at once** (do not ask them across multiple turns):
   - **Executing agent**:
     - `mcode`: no read-only mode; uses smart permissions under `workspace`; suitable for routine coding tasks.
     - `codex`: supports read-only / workspace-write sandboxes; suitable for tasks requiring isolation or read-only review.
     - `claude`: allows common test/build commands by default under `workspace`, so it can verify its own work; suitable for tasks requiring validation.
     - `qoder`: uses `accept_edits` to allow file writes under `workspace` and `default` for read-only access under `readonly`; suitable for strict read-only work or continuing an existing session.
   - **Default effort**: `low` (saves tokens; suitable for mechanical tasks) / `medium` (default; complex changes) / `high` (high-risk or difficult tasks).
   Include a description and suitable use cases for every option.
   If AskUserQuestion is unavailable in the current environment, ask both questions together in ordinary conversation instead, then persist the answers normally.
3. Use the executable to write the answers to the configuration (do not edit the file manually; it validates values and writes atomically):

   ```bash
   $AB config set --agent <mcode|codex|claude|qoder> --effort <low|medium|high>
   ```

   Both arguments are required. Valid values: `agent` ∈ mcode|codex|claude|qoder; `effort` ∈ low|medium|high. Success outputs `{"ok": true, "path": ..., "config": {...}}` and exits 0; invalid values exit 2 without writing the file. The executable creates `.yifang/` in the current working directory; the file holds personal settings, so add `.yifang/` to the project's `.gitignore` and do not commit it.
4. Tell the user the configuration path (`path` in the `status` output) and explain how to change it: run `config set` again to overwrite it, or delete `.yifang/config.json` to be prompted again the next time the skill triggers.


## Workflow

Before the first use, verify that the executing agent is available: `$AB list --no-models` (installation detection only; fast). Run `$AB list` only when you need the available models for each agent (it invokes each CLI in turn to probe them; slower). Then:

1. **Decide whether to delegate**: follow `references/routing.md` in order to determine whether the current task's cost and risk justify delegation, splitting the task as directed when necessary.
2. **If delegation is not worthwhile, do it yourself**: edit and verify it yourself; stop here.
3. **Write the brief**: follow `references/brief-guide.md`. Split complex tasks into subtasks first, with an independent brief for each subtask.
4. **Delegate execution**: the executable resolves the agent and effort itself. **Do not manually read config.json or pass `--agent` / `--effort` in the command**:

   ```bash
   $AB run --brief <brief.md> --cwd <working-directory>
   ```

   Effort comes from the `config.json` written during initialization by default; no argument is needed ordinarily. Add `--agent` / `--effort` only to temporarily switch the agent or effort; explicit arguments take precedence over config.json. Resolution order: for agent, explicit `--agent` > config.json > error if missing; for effort, explicit `--effort` > config.json > error if missing. If either is missing and there is no valid configuration, the executable exits 2 with `error_category=not_initialized`; follow "Initialization".


   The first time you use an agent, or after changing its argument mappings, add `--dry-run` first to inspect the generated command line (run it from the target `--cwd`; its stderr line can then be copied and executed directly). The executable encapsulates all CLI argument differences; see `references/agents.md` for the mapping tables.
5. **Review the result**: read `final_message`, `session_id`, and `exit_code` in the executable's stdout JSON (the latter is Yifang's own exit code; see the exit-code table in `references/agents.md`; the executing agent's original return code is in `agent_exit_code`). `session_id` identifies this execution's session; use `run --resume <id>` to continue it across multiple turns (see "Session reuse"). Check every acceptance criterion in the brief and **run its verification commands yourself**; do not rely solely on the executing agent's report.
6. **Rework or accept**: if the result fails, write the failed criteria and actual output into a rework brief and invoke `run` again (every invocation starts a new session by default; the executing agent has no memory across invocations, so the rework brief must contain its own context). Add `--resume <session_id>` only when you specifically need to continue the same session, at the cost of accumulated context and more tokens. **Rework the same task at most twice**; the decision-making agent takes over after the third failure.

### Session reuse (optional)

The JSON output of `run` contains `session_id` (`null` for `--dry-run`): the id of the session in which this execution ran. Pass it to the next `run --resume <id>` to continue the same session.

- **Reuse only with the same agent + same cwd**: session ids are bound to a particular CLI and working directory; changing either invalidates the session.
- **Reuse accumulates context**: more turns mean longer context, greater token consumption, and potentially irrelevant history.
- **New sessions remain the default**: the executable never resumes implicitly; every `run` starts a new session unless `--resume` is explicitly supplied.
- When reusing a session, `--agent` must match the initial invocation (it can be omitted, in which case the agent in `config.json` is used), and `--cwd` must also match.

## Boundaries

- Specify the executing agent's permissions with `--permission`; the default is `workspace`. Use `full` only in an isolated environment.
- Under `workspace`, `claude` allows file edits and common test/build commands by default (`python3`, `pytest`, `npm`, `go`, etc.; see the allowlist in `references/agents.md`). Add `--no-verify-tools` to tighten this, but then claude can edit without verifying; the decision-making agent must perform the verification.
- `mcode` has no read-only mode; `--permission readonly` returns an error (exit code 5).
- Executing agents do not commit or push; state this in the brief.
- A session id can be reused only by the **same agent + same cwd**. Reuse accumulates context and increases token use, so a new session remains the default for every invocation.
- The decision-making agent determines task decomposition, subtask order, and acceptance criteria; do not delegate these decisions to the executing agent.
- Honor the user's choice when they specify an executing agent; still apply the routing rules to decide whether to delegate.

## Help

Every command supports `-h` / `--help`, producing a man-style plain-text page with a fixed structure:

- `SYNOPSIS` — invocation syntax (generated by Cobra/pflag).
- `NAME` — one-line description: command name + purpose.
- `DESCRIPTION` — behavior: argument resolution, output, and boundaries.
- `OPTIONS` — all arguments, with valid values and meanings.
- `EXAMPLES` — copy-ready invocation examples.
- `EXIT STATUS` — exit-code meanings.
- `SEE ALSO` — related commands and documentation.

The top-level page also has `COMMANDS` (subcommand overview) and `FILES` (location and purpose of `config.json`).

The `-h` output is authoritative for exact argument semantics, valid values, and exit codes; this document is only an overview.

## References

- `references/routing.md` — non-delegable cases, cost rules, delegation criteria, and worked examples.
- `references/brief-guide.md` — brief template, observable acceptance criteria, and pre-delivery self-check.
- `references/agents.md` — argument mappings, permission mappings, output formats, exit codes, and session reuse for the four CLIs, plus `list` discovery and model probing.

## `list` discovery scope

`list` lists locally installed agent CLIs in this fixed order: **mcode, codex, claude, pi, qoder, codebuddy**. **mcode, codex, claude, and qoder are this skill's executing agents** (`run --agent` accepts only these four); **pi and codebuddy are discovery/model-probing only and are not supported by `run`**, so their output has `supported` set to `false`.

Each entry has these fields: `agent`, `installed`, `path`, `supported`, `models`, `models_source`, and `models_error`. With `--no-models`, only installation detection runs (no subprocesses), and every `models` value is `null`. By default, models are probed for installed entries; if probing fails or times out, `models` is `null`, `models_error` explains why, and `list` still exits 0.
