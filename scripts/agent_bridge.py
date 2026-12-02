#!/usr/bin/env python3
"""Unified runner that drives mcode / codex / claude CLIs with one interface.

Parameter mappings live in references/agents.md. The agent and the effort
level are fixed at initialization time in .agent-bridge/config.json under the
invoking working directory; --agent / --effort are explicit overrides for a
single run.

Every supported CLI is described by one adapter class. The module-level
ADAPTERS registry is the single source of truth: the runnable agents, the
discovery order, the probe commands and the permission mappings are all
derived from it, so adding an agent means adding a class and registering it.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CONFIG_DIR_NAME = ".agent-bridge"
CONFIG_FILE_NAME = "config.json"

EXIT_OK = 0
EXIT_BAD_ARGS = 2
EXIT_NOT_INSTALLED = 3
EXIT_AUTH = 4
EXIT_UNSUPPORTED = 5
EXIT_TIMEOUT = 6
EXIT_AGENT_FAILED = 7
EXIT_BAD_CWD = 8

PERMISSIONS = ("workspace", "readonly", "full")

PROBE_TIMEOUT = 30
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

EFFORT_LEVELS = ("low", "medium", "high")

AUTH_MARKERS = (
    "not logged in",
    "not signed in",
    "login required",
    "invalid api key",
    "needs_auth",
    "please run /login",
    "mcode login",
    "codex login",
    "claude login",
    "qoder login",
    "401 unauthorized",
    "http 401",
    "status 401",
)


class UnsupportedPermission(ValueError):
    """An adapter cannot honour the requested permission mode."""


# --------------------------------------------------------------------------
# Adapters
# --------------------------------------------------------------------------


class AgentAdapter:
    """One agent CLI.

    Subclasses describe how the CLI is executed, how its final message is
    read and how its model list is probed. Discovery-only agents implement
    probe_command()/parse_models() but no build_command().
    """

    name = ""
    runnable = False
    models_source = ""

    def extract_final_message(self, stdout_text):
        """Return the agent's final message from its raw stdout."""
        return stdout_text.strip()

    def extract_session_id(self, stdout_text):
        """Return the id of the session the agent just ran in, or None.

        Never raises: output that cannot be parsed simply means the agent
        did not report a session id.
        """
        return None

    def probe_command(self):
        """Return the argv used to list this agent's models."""
        raise NotImplementedError

    def parse_models(self, text):
        """Parse the probe output into a list of model ids."""
        raise NotImplementedError


class ExecutableAdapter(AgentAdapter):
    """Base class for adapters the `run` subcommand can execute."""

    runnable = True

    def build_command(self, cwd, model, permission, timeout, effort, verify_tools, resume=None):
        """Return the argv for one execution of this agent.

        `resume` is the id of an earlier session to continue; None starts a
        fresh session.
        """
        raise NotImplementedError


class McodeAdapter(ExecutableAdapter):
    name = "mcode"
    models_source = "mcode provider list --json"

    PERMISSION = {"workspace": "smart", "full": "full"}

    def build_command(self, cwd, model, permission, timeout, effort, verify_tools, resume=None):
        if permission == "readonly":
            raise UnsupportedPermission(
                "mcode has no read-only mode; use --permission workspace with a brief "
                "that forbids edits, or pick another agent"
            )
        cmd = [
            "mcode", "exec",
            "--cwd", str(cwd),
            "--output-format", "json",
            "--effort", effort,
            "--permission", self.PERMISSION[permission],
            "--prompt-mode", "coding",
        ]
        if resume:
            cmd += ["--session", resume]
        if model:
            cmd += ["--model", model]
        if timeout:
            cmd += ["--timeout", f"{timeout}s"]
        cmd += ["--input", "-"]
        return cmd

    def extract_final_message(self, stdout_text):
        text = stdout_text.strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return text
        for key in ("final_message", "finalMessage", "result", "message", "text", "output"):
            value = data.get(key) if isinstance(data, dict) else None
            if isinstance(value, str) and value:
                return value
        return text

    def extract_session_id(self, stdout_text):
        try:
            data = json.loads(stdout_text.strip())
        except (json.JSONDecodeError, AttributeError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        for key in ("sessionId", "session_id"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
        return None

    def probe_command(self):
        return ["mcode", "provider", "list", "--json"]

    def parse_models(self, text):
        data = json.loads(text)
        providers = data.get("providers") if isinstance(data, dict) else None
        if not isinstance(providers, list):
            raise ValueError("no 'providers' array in mcode provider list output")
        models = []
        for provider in providers:
            if not isinstance(provider, dict):
                continue
            entries = provider.get("models")
            if not isinstance(entries, list):
                continue
            for entry in entries:
                model_id = model_id_of(entry)
                if model_id and model_id not in models:
                    models.append(model_id)
        return models


class CodexAdapter(ExecutableAdapter):
    name = "codex"
    models_source = "codex debug models"

    PERMISSION = {
        "workspace": "workspace-write",
        "readonly": "read-only",
        "full": "danger-full-access",
    }

    def build_command(self, cwd, model, permission, timeout, effort, verify_tools, resume=None):
        if resume:
            # `codex exec resume` takes the thread id as a positional
            # argument and has no --cd; the sandbox is selected with
            # -c sandbox_mode=... instead of --sandbox.
            cmd = [
                "codex", "exec", "resume", resume,
                "--json",
                "--skip-git-repo-check",
            ]
            if permission == "full":
                cmd += ["--dangerously-bypass-approvals-and-sandbox"]
            else:
                cmd += ["-c", f"sandbox_mode={self.PERMISSION[permission]}"]
            if model:
                cmd += ["--model", model]
            cmd += ["-c", f"model_reasoning_effort={effort}"]
            cmd.append("-")
            return cmd
        cmd = [
            "codex", "exec",
            "--cd", str(cwd),
            "--json",
            "--skip-git-repo-check",
        ]
        if permission == "full":
            cmd += ["--dangerously-bypass-approvals-and-sandbox"]
        else:
            cmd += ["--sandbox", self.PERMISSION[permission]]
        if model:
            cmd += ["--model", model]
        cmd += ["-c", f"model_reasoning_effort={effort}"]
        cmd.append("-")
        return cmd

    def extract_final_message(self, stdout_text):
        messages = []
        for line in stdout_text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = event.get("item", {})
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                messages.append(item.get("text", ""))
        return "\n".join(messages).strip() or stdout_text.strip()

    def extract_session_id(self, stdout_text):
        for line in (stdout_text or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and event.get("type") == "thread.started":
                thread_id = event.get("thread_id")
                if isinstance(thread_id, str) and thread_id:
                    return thread_id
        return None

    def probe_command(self):
        return ["codex", "debug", "models"]

    def parse_models(self, text):
        data = json.loads(text)
        entries = data.get("models") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ValueError("no 'models' array in codex debug models output")
        models = []
        for entry in entries:
            model_id = model_id_of(entry)
            if model_id and model_id not in models:
                models.append(model_id)
        return models


class ClaudeAdapter(ExecutableAdapter):
    name = "claude"
    models_source = "claude --help"

    PERMISSION = {
        "workspace": "acceptEdits",
        "readonly": "plan",
        "full": "bypassPermissions",
    }
    VERIFY_TOOLS = (
        "Bash(python3:*),Bash(python:*),Bash(pytest:*),Bash(npm:*),Bash(pnpm:*),"
        "Bash(npx:*),Bash(yarn:*),Bash(node:*),Bash(go:*),Bash(cargo:*),Bash(make:*),"
        "Bash(git diff:*),Bash(git status:*),Bash(git ls-files:*)"
    )

    def build_command(self, cwd, model, permission, timeout, effort, verify_tools, resume=None):
        cmd = [
            "claude", "-p",
            "--output-format", "json",
            "--permission-prompts", "none",
            "--permission-mode", self.PERMISSION[permission],
        ]
        if permission == "full":
            cmd.append("--allow-dangerously-skip-permissions")
        cmd += ["--effort", effort]
        if resume:
            cmd += ["--resume", resume]
        if model:
            cmd += ["--model", model]
        if verify_tools and permission == "workspace":
            cmd += ["--allowedTools", self.VERIFY_TOOLS]
        cmd.append("-")
        return cmd

    def extract_final_message(self, stdout_text):
        try:
            return json.loads(stdout_text).get("result", "")
        except json.JSONDecodeError:
            return stdout_text.strip()

    def extract_session_id(self, stdout_text):
        try:
            data = json.loads(stdout_text)
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        value = data.get("session_id")
        return value if isinstance(value, str) and value else None

    def probe_command(self):
        return ["claude", "--help"]

    def parse_models(self, text):
        """Claude --help lists the latest-model aliases under the --model option."""
        flat = re.sub(r"\s+", " ", strip_ansi(text))
        match = re.search(r"--model\s+<model>(.*?)(?=\s--[A-Za-z][A-Za-z-]*\b)", flat)
        desc = match.group(1) if match else flat
        clause = re.search(r"\((?:e\.g\.|for example)[,:]?\s*(.*?)\)", desc)
        candidates = clause.group(1) if clause else desc
        aliases = []
        for alias in re.findall(r"'([A-Za-z][A-Za-z0-9_.-]*)'", candidates):
            if alias not in aliases:
                aliases.append(alias)
        if not aliases:
            raise ValueError("could not find model aliases in claude --help output")
        return aliases


class PiAdapter(AgentAdapter):
    """Discovery-only agent: no build_command()."""

    name = "pi"
    models_source = "pi --list-models"

    def probe_command(self):
        return ["pi", "--list-models"]

    def parse_models(self, text):
        """pi --list-models prints a table; first two columns are provider/model."""
        models = []
        for line in strip_ansi(text).splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            provider, model = parts[0], parts[1]
            if provider.lower() == "provider" or model.lower() == "model":
                continue  # header row
            entry = provider + "/" + model
            if entry not in models:
                models.append(entry)
        if not models:
            raise ValueError("no model rows parsed from pi --list-models output")
        return models


class QoderAdapter(ExecutableAdapter):
    """qoder CLI: print mode, JSON output, prompt on stdin."""

    name = "qoder"
    models_source = "qoder --list-models"

    PERMISSION = {
        "workspace": "accept_edits",
        "readonly": "default",
        "full": "bypass_permissions",
    }

    def build_command(self, cwd, model, permission, timeout, effort, verify_tools, resume=None):
        cmd = [
            "qoder", "-p",
            "--output-format", "json",
            "--permission-mode", self.PERMISSION[permission],
            "--reasoning-effort", effort,
            "--cwd", str(cwd),
        ]
        if model:
            cmd += ["--model", model]
        if resume:
            cmd += ["--resume", resume]
        return cmd

    def extract_final_message(self, stdout_text):
        text = stdout_text.strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return text
        value = data.get("result") if isinstance(data, dict) else None
        if isinstance(value, str) and value:
            return value
        return text

    def extract_session_id(self, stdout_text):
        try:
            data = json.loads(stdout_text)
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        value = data.get("session_id")
        return value if isinstance(value, str) and value else None

    def probe_command(self):
        return ["qoder", "--list-models"]

    def parse_models(self, text):
        """qoder --list-models prints a MODEL header then one model per line."""
        models = []
        for line in strip_ansi(text).splitlines():
            line = line.strip()
            if not line:
                continue
            if line.upper() == "MODEL":
                continue
            if line not in models:
                models.append(line)
        if not models:
            raise ValueError("no model rows parsed from qoder --list-models output")
        return models


class CodebuddyAdapter(AgentAdapter):
    """Discovery-only agent: no build_command()."""

    name = "codebuddy"
    models_source = "codebuddy --help"

    def probe_command(self):
        return ["codebuddy", "--help"]

    def parse_models(self, text):
        match = re.search(r"Currently supported:\s*\(([^)]*)\)", strip_ansi(text))
        if not match:
            raise ValueError("no 'Currently supported: (...)' in codebuddy --help output")
        models = []
        for item in match.group(1).split(","):
            item = item.strip()
            if item and item not in models:
                models.append(item)
        if not models:
            raise ValueError("empty model list in codebuddy --help output")
        return models


# Single source of truth. Insertion order is the canonical agent order.
ADAPTERS = {
    "mcode": McodeAdapter(),
    "codex": CodexAdapter(),
    "claude": ClaudeAdapter(),
    "pi": PiAdapter(),
    "qoder": QoderAdapter(),
    "codebuddy": CodebuddyAdapter(),
}

# Agents the `run` subcommand can execute.
AGENTS = tuple(name for name, adapter in ADAPTERS.items() if adapter.runnable)
# Agents the `list` subcommand discovers.
DISCOVERY_AGENTS = tuple(ADAPTERS)


def adapter_for(name):
    """Return the adapter registered under `name`, or None."""
    return ADAPTERS.get(name)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def model_id_of(value):
    """Normalize one model entry that may be a string or a dict."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("id", "model", "name", "slug", "modelId"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


def strip_ansi(text):
    return ANSI_RE.sub("", text or "")


def route_windows_shim(cmd):
    """Route a .cmd/.bat launcher through cmd.exe on Windows.

    npm/pip CLI shims are .cmd/.bat files that CreateProcess cannot launch
    directly. The resolved executable path replaces the bare command name
    so the interpreter sees a real path.
    """
    cmd = list(cmd)
    if os.name != "nt" or not cmd:
        return cmd
    exe = shutil.which(cmd[0])
    if exe and Path(exe).suffix.lower() in (".cmd", ".bat"):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", exe, *cmd[1:]]
    return cmd


def config_file():
    """Return the config path in the invoking project.

    The path is resolved against the process working directory, so the
    invoking agent and its config file share one project directory. It is
    deliberately not relative to this script's location.
    """
    return Path.cwd() / CONFIG_DIR_NAME / CONFIG_FILE_NAME


def config_path_str():
    return str(config_file())


def read_config():
    """Read and validate the project config file.

    Returns (data, errors). data is the parsed object when the file holds
    readable JSON, otherwise None. errors explains why the config is not
    usable (empty list means the config is fully valid).
    """
    path = config_file()
    if not path.is_file():
        return None, ["config file not found: " + str(path)]
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, ["cannot read config file: " + str(exc)]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, ["invalid JSON in config file: " + str(exc)]
    if not isinstance(data, dict):
        return None, ["config file must contain a JSON object"]
    errors = []
    for field in ("agent", "effort"):
        if field not in data:
            errors.append("missing field '" + field + "' in config file")
    if "agent" in data and data["agent"] not in AGENTS:
        errors.append("invalid agent value " + repr(data["agent"]) + "; expected one of " + ", ".join(AGENTS))
    if "effort" in data and data["effort"] not in EFFORT_LEVELS:
        errors.append("invalid effort value " + repr(data["effort"]) + "; expected one of " + ", ".join(EFFORT_LEVELS))
    return data, errors


def config_value(data, field):
    """Return one validated field from config data, or None."""
    if not isinstance(data, dict):
        return None
    value = data.get(field)
    allowed = AGENTS if field == "agent" else EFFORT_LEVELS
    if isinstance(value, str) and value in allowed:
        return value
    return None


def write_config(agent, effort):
    """Atomically write the project config: temp file in the same dir + os.replace."""
    payload = {"agent": agent, "effort": effort}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n",
            dir=str(path.parent), prefix=".config.", suffix=".tmp", delete=False,
        ) as handle:
            tmp_path = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)
    return payload


def dump_json(payload):
    """Serialize JSON, escaping non-ASCII only if stdout cannot encode it."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        text = json.dumps(payload, ensure_ascii=True, indent=2)
    return text


def emit(payload, code, dry_run=False):
    if dry_run:
        shown = {**payload, "stdin_source": payload["brief"]}
        shown.pop("brief", None)
        print(" ".join(shlex.quote(t) for t in shown["command"]) + f" < {shlex.quote(payload['brief'])}", file=sys.stderr)
        print(dump_json(shown))
    else:
        print(dump_json(payload))
    return code


def fail(code, message, category):
    return emit({"exit_code": code, "error_category": category, "message": message}, code)


def classify_failure(stderr_text, stdout_text):
    text = stderr_text.lower()
    for marker in AUTH_MARKERS:
        if marker in text:
            return "auth"
    return "agent_failed"


# --------------------------------------------------------------------------
# Subcommands
# --------------------------------------------------------------------------


def status_command(_args):
    data, errors = read_config()
    initialized = (not errors) and data is not None
    print(dump_json({
        "initialized": initialized,
        "path": config_path_str(),
        "config": data if initialized else None,
        "errors": errors,
    }))
    return EXIT_OK


def config_set_command(args):
    if args.agent not in AGENTS:
        return fail(EXIT_BAD_ARGS, "--agent must be one of " + ", ".join(AGENTS), "bad_args")
    if args.effort not in EFFORT_LEVELS:
        return fail(EXIT_BAD_ARGS, "--effort must be one of " + ", ".join(EFFORT_LEVELS), "bad_args")
    try:
        payload = write_config(args.agent, args.effort)
    except OSError as exc:
        return fail(EXIT_BAD_ARGS, "cannot write config file: " + str(exc), "bad_args")
    print(dump_json({"ok": True, "path": config_path_str(), "config": payload}))
    return EXIT_OK


def run_agent(args):
    config_data, config_errors = read_config()
    agent = args.agent or config_value(config_data, "agent")
    effort = args.effort or config_value(config_data, "effort")
    if not agent or not effort:
        missing = []
        if not agent:
            missing.append("agent")
        if not effort:
            missing.append("effort")
        detail = config_errors[0] if config_errors else ("missing " + " and ".join(missing) + " in config")
        return fail(
            EXIT_BAD_ARGS,
            "not initialized: no " + " and ".join(missing) + " selected (" + detail + "). "
            "Run 'agent_bridge.py config set --agent <mcode|codex|claude|qoder> --effort <low|medium|high>' "
            "to persist your choice, or pass --agent / --effort explicitly.",
            "not_initialized",
        )

    adapter = adapter_for(agent)
    if adapter is None or not adapter.runnable:
        return fail(EXIT_UNSUPPORTED, f"unknown agent: {agent}", "unsupported")

    brief_path = Path(args.brief).resolve()
    if not brief_path.is_file():
        return fail(EXIT_BAD_ARGS, f"brief not found: {brief_path}", "bad_args")
    brief_text = brief_path.read_text(encoding="utf-8")
    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        return fail(EXIT_BAD_CWD, f"cwd is not a directory: {cwd}", "bad_cwd")
    if not shutil.which(agent):
        return fail(EXIT_NOT_INSTALLED, f"agent '{agent}' is not installed or not on PATH", "not_installed")

    model = args.model
    try:
        cmd = adapter.build_command(
            cwd=cwd,
            model=model,
            permission=args.permission,
            timeout=args.timeout,
            effort=effort,
            verify_tools=not args.no_verify_tools,
            resume=args.resume,
        )
    except UnsupportedPermission as exc:
        return fail(EXIT_UNSUPPORTED, str(exc), "unsupported")
    except (ValueError, KeyError) as exc:
        return fail(EXIT_UNSUPPORTED, str(exc), "unsupported")

    cmd = route_windows_shim(cmd)

    base = {
        "agent": agent,
        "permission": args.permission,
        "effort": effort,
        "model": model,
        "cwd": str(cwd),
        "brief": str(brief_path),
        "command": cmd,
        "session_id": None,
    }

    if args.dry_run:
        return emit(base, EXIT_OK, dry_run=True)

    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            input=brief_text,
            capture_output=True,
            text=True,
            timeout=args.timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return emit({**base, "exit_code": EXIT_TIMEOUT, "error_category": "timeout",
                     "message": f"agent timed out after {args.timeout}s"}, EXIT_TIMEOUT)

    result = {
        **base,
        "duration_seconds": round(time.monotonic() - started, 2),
        "agent_exit_code": proc.returncode,
        "final_message": adapter.extract_final_message(proc.stdout),
        "session_id": adapter.extract_session_id(proc.stdout),
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }
    if proc.returncode == 0:
        result["error_category"] = None
        result["exit_code"] = EXIT_OK
        return emit(result, EXIT_OK)

    result["error_category"] = classify_failure(proc.stderr, proc.stdout)
    result["exit_code"] = EXIT_AUTH if result["error_category"] == "auth" else EXIT_AGENT_FAILED
    return emit(result, result["exit_code"])


def run_probe(command, timeout=PROBE_TIMEOUT):
    """Run a discovery command and return (returncode, stdout, stderr).

    On Windows the npm/pip shims are .cmd/.bat files that CreateProcess
    cannot launch directly, so they are routed through the command
    interpreter, same as the `run` path does.
    """
    cmd = route_windows_shim(command)
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def probe_models(adapter):
    """Probe one agent's model list.

    Returns (models, error). models is None when the probe failed, in
    which case error explains why. This function never raises.
    """
    command = adapter.probe_command()
    try:
        returncode, stdout, stderr = run_probe(command)
    except subprocess.TimeoutExpired:
        return None, "timed out after " + str(PROBE_TIMEOUT) + "s"
    except OSError as exc:
        return None, "failed to launch " + command[0] + ": " + str(exc)
    try:
        if returncode != 0:
            detail = (stderr or stdout or "").strip().splitlines()
            message = detail[0].strip() if detail else "exit code " + str(returncode)
            return None, "command failed (exit " + str(returncode) + "): " + message
        return adapter.parse_models(stdout), None
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return None, "could not parse output: " + str(exc)


def list_agents(args):
    """List locally installed agent CLIs and probe their model lists.

    Never fails: a probe that errors, times out or cannot be parsed leaves
    models=null with models_error explaining why.
    """
    rows = []
    for name in DISCOVERY_AGENTS:
        adapter = ADAPTERS[name]
        path = shutil.which(name)
        row = {
            "agent": name,
            "installed": path is not None,
            "path": path,
            "supported": adapter.runnable,
            "models": None,
            "models_source": adapter.models_source,
            "models_error": None,
        }
        if path is not None and not args.no_models:
            models, error = probe_models(adapter)
            row["models"] = models
            row["models_error"] = error
        rows.append(row)
    print(dump_json(rows))
    return EXIT_OK


# --------------------------------------------------------------------------
# Help pages
# --------------------------------------------------------------------------

MAN_SECTIONS = ("NAME", "SYNOPSIS", "DESCRIPTION", "OPTIONS", "EXAMPLES", "EXIT STATUS", "SEE ALSO")


class ManHelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Render argparse output as a man style page.

    The usage line is labelled SYNOPSIS instead of "usage:" and every
    section heading is upper cased, so the page reads like a manual
    page: NAME, SYNOPSIS, DESCRIPTION, OPTIONS, EXAMPLES, EXIT STATUS
    and SEE ALSO.
    """

    def add_usage(self, usage, actions, groups, prefix=None):
        """Label the usage line SYNOPSIS unless the caller gave a prefix."""
        if prefix is None:
            prefix = "SYNOPSIS: "
        super().add_usage(usage, actions, groups, prefix)

    def start_section(self, heading):
        """Upper case the heading, e.g. "options" becomes "OPTIONS"."""
        super().start_section(heading.upper())


def man_epilog(examples, exit_status, see_also, files=None):
    """Assemble the trailing part of a man style page.

    The parts are EXAMPLES, EXIT STATUS, an optional FILES block and
    SEE ALSO, each as a section of its own.
    """
    parts = ["EXAMPLES\n" + examples, exit_status]
    if files:
        parts.append("FILES\n" + files)
    parts.append("SEE ALSO\n" + see_also)
    return "\n\n".join(parts)


EXIT_STATUS_COMMON = """\
EXIT STATUS
    0   success
    2   bad arguments, not initialized, or missing brief
    3   the agent CLI is not installed
    4   authentication failed
    5   the request is not supported by the selected agent
    6   the agent run timed out
    7   the agent run failed
    8   the working directory is invalid
"""

EXIT_STATUS_ALWAYS_OK = """\
EXIT STATUS
    0   always; the command never fails
"""

EXIT_STATUS_CONFIG_GROUP = """\
EXIT STATUS
    0   success
    2   no subcommand given, or an invalid value for --agent or --effort
"""

EXIT_STATUS_CONFIG_SET = """\
EXIT STATUS
    0   success
    2   invalid value for --agent or --effort
"""

TOP_DESCRIPTION = """\
NAME
    agent-bridge - run briefs on mcode, codex, claude or qoder through
    one interface

DESCRIPTION
    agent-bridge drives the mcode, codex, claude and qoder command line
    agents through a single interface. The execution agent and the
    effort level are chosen once at initialization time and stored in
    .agent-bridge/config.json under the working directory; the --agent
    and --effort flags are per-call overrides.

    The brief is a UTF-8 text file whose full content is handed to the
    agent on stdin, so long briefs never hit the command line length
    limit and never show up in the process list.

    Every subcommand accepts -h/--help and prints a man style page
    with the sections NAME, SYNOPSIS, DESCRIPTION, OPTIONS, EXAMPLES,
    EXIT STATUS and SEE ALSO.
"""

TOP_EXAMPLES = """\
    agent-bridge status
    agent-bridge list --no-models
    agent-bridge config set --agent codex --effort medium
    agent-bridge run --brief brief.md --cwd /path/to/project
    agent-bridge run -h
"""

TOP_FILES = """\
    ./.agent-bridge/config.json
        Persistent selection of the execution agent and the effort
        level, resolved against the current working directory (the
        invoking project, not the skill directory). The file is created
        by "agent-bridge config set" and is read by "agent-bridge run"
        and "agent-bridge status". It holds personal settings; add
        .agent-bridge/ to the project's .gitignore.
"""

TOP_SEE_ALSO = """\
    agent-bridge run -h - run one brief with one execution agent
    agent-bridge list -h - list the installed agent CLIs and models
    agent-bridge status -h - check the persistent configuration
    agent-bridge config -h - read or write the persistent settings
    SKILL.md - the workflow of this skill
    references/agents.md - agent flags, output fields and exit codes
"""

RUN_DESCRIPTION = """\
NAME
    agent-bridge run - run one brief with one execution agent

DESCRIPTION
    Runs a single brief file with a single execution agent and prints
    the result as JSON on stdout.

    The agent and the effort level are resolved in this order: an
    explicit --agent or --effort wins, then the value stored in the
    project config (.agent-bridge/config.json), and a missing value is
    an error (exit code 2, error_category "not_initialized").

    --brief is required. The file must exist and be readable as UTF-8
    text; its full content is passed to the agent on stdin. --cwd must
    be an existing directory; it is the working directory of the agent
    process and the directory a resumed session is bound to.

    The output JSON carries "session_id": the id of the session the
    agent ran in, to be handed to a later --resume. It is null for a
    dry run and for agents that report no session id.

    --dry-run still validates the brief, the cwd and the agent
    installation. It prints the generated command line on stderr and
    the JSON payload on stdout, but never starts the agent.
"""

RUN_EXAMPLES = """\
    agent-bridge run --brief brief.md --cwd /path/to/project
    agent-bridge run --brief brief.md --cwd . --agent codex --effort high
    agent-bridge run --brief brief.md --cwd . --model gpt-5-codex
    agent-bridge run --brief brief.md --cwd . --permission readonly
    agent-bridge run --brief brief.md --cwd . --dry-run
    agent-bridge run --brief brief.md --cwd . --resume 0199abcd
"""

RUN_SEE_ALSO = """\
    agent-bridge status - check whether the configuration is usable
    agent-bridge list - list the installed agent CLIs and their models
    agent-bridge config set - store the agent and the effort level
    SKILL.md - the workflow of this skill
    references/agents.md - agent flags, output fields and exit codes
"""

LIST_DESCRIPTION = """\
NAME
    agent-bridge list - show the installed agent CLIs and their models

DESCRIPTION
    Prints a JSON array to stdout with one row per known agent CLI, in
    the fixed order mcode, codex, claude, pi, qoder, codebuddy.

    The "supported" field says whether the agent can be executed by
    "agent-bridge run": true for mcode, codex, claude and qoder, false
    for pi and codebuddy, which are discovery only.

    With --no-models no child process is started at all; the command
    only checks whether each CLI is on PATH. Without it the model list
    of every installed agent is probed with the agent's own command,
    and a probe that fails or times out leaves models null with
    models_error explaining why.

    The command never fails.
"""

LIST_EXAMPLES = """\
    agent-bridge list
    agent-bridge list --no-models
"""

LIST_SEE_ALSO = """\
    agent-bridge run -h - run one brief with one execution agent
    agent-bridge status -h - check the persistent configuration
    references/agents.md - the discovery table and the output fields
"""

STATUS_DESCRIPTION = """\
NAME
    agent-bridge status - report whether the project config exists and is valid

DESCRIPTION
    Prints a JSON object to stdout describing the persistent
    configuration in ./.agent-bridge/config.json.

    The object has four keys: "initialized", true when the file exists
    and holds valid values; "path", the absolute path of the
    configuration file; "config", the parsed object, or null when the
    configuration is unusable; and "errors", the list of reasons why
    the configuration is unusable, empty when it is valid.

    A missing file, broken JSON, a missing field or an invalid value
    all count as not initialized and are explained in "errors".

    The command never fails.
"""

STATUS_EXAMPLES = """\
    agent-bridge status
"""

STATUS_SEE_ALSO = """\
    agent-bridge config set -h - store the agent and the effort level
    agent-bridge run -h - run one brief with one execution agent
    references/agents.md - the configuration fields and their values
"""

CONFIG_DESCRIPTION = """\
NAME
    agent-bridge config - read or write the persistent agent settings

DESCRIPTION
    Groups the operations on the configuration file that stores the
    execution agent and the default effort level.

    "agent-bridge config set" writes the file, "agent-bridge status"
    reports whether it is usable.

    This command is a group only: it has no action of its own and
    exits with code 2 when no subcommand is given.
"""

CONFIG_EXAMPLES = """\
    agent-bridge config set --agent codex --effort medium
    agent-bridge config set -h
"""

CONFIG_SEE_ALSO = """\
    agent-bridge config set -h - store the agent and the effort level
    agent-bridge status -h - check the persistent configuration
    references/agents.md - the configuration fields and their values
"""

CONFIG_SET_DESCRIPTION = """\
NAME
    agent-bridge config set - store the execution agent and effort level

DESCRIPTION
    Writes the execution agent and the default effort level into the
    configuration file and prints the stored values as JSON.

    Both options are required and their values are validated before
    anything is written. --agent must be one of mcode, codex, claude
    or qoder, --effort must be one of low, medium or high. An invalid
    value exits with code 2 and leaves the file untouched.

    The file is written atomically: the content goes to a temporary
    file in the same directory and is then moved into place with an
    atomic rename, so the configuration is never left half written.
"""

CONFIG_SET_EXAMPLES = """\
    agent-bridge config set --agent mcode --effort low
    agent-bridge config set --agent codex --effort medium
    agent-bridge config set --agent claude --effort high
    agent-bridge config set --agent qoder --effort medium
"""

CONFIG_SET_SEE_ALSO = """\
    agent-bridge status -h - check the persistent configuration
    agent-bridge run -h - run one brief with one execution agent
    references/agents.md - the configuration fields and their values
"""


def add_help_option(parser):
    """Add the -h/--help flag with man page wording."""
    parser.add_argument(
        "-h", "--help",
        action="help",
        default="show this help page and exit",
        help="show this help page and exit",
    )


def build_parser():
    """Build the CLI parser; every page uses the man style formatter."""
    parser = argparse.ArgumentParser(
        prog="agent-bridge",
        add_help=False,
        formatter_class=ManHelpFormatter,
        description=TOP_DESCRIPTION,
        epilog=man_epilog(TOP_EXAMPLES, EXIT_STATUS_COMMON, TOP_SEE_ALSO, TOP_FILES),
    )
    add_help_option(parser)
    sub = parser.add_subparsers(dest="verb", required=True, title="COMMANDS")

    run_p = sub.add_parser(
        "run",
        add_help=False,
        formatter_class=ManHelpFormatter,
        description=RUN_DESCRIPTION,
        epilog=man_epilog(RUN_EXAMPLES, EXIT_STATUS_COMMON, RUN_SEE_ALSO),
        help="run one brief with one execution agent",
    )
    add_help_option(run_p)
    run_p.add_argument(
        "--agent", choices=AGENTS,
        help="execution agent; an explicit value wins over the agent stored in "
             "the project config (.agent-bridge/config.json); one of mcode, "
             "codex, claude, qoder",
    )
    run_p.add_argument(
        "--brief", required=True, metavar="BRIEF",
        help="path to the brief file; required; UTF-8 text, its full content is "
             "passed to the agent on stdin",
    )
    run_p.add_argument(
        "--cwd", default=os.getcwd(), metavar="CWD",
        help="working directory of the agent process; defaults to the current "
             "directory; a resumed session must use the same cwd",
    )
    run_p.add_argument(
        "--model", metavar="MODEL",
        help="model id for this run; when omitted the agent CLI uses its own "
             "default model",
    )
    run_p.add_argument(
        "--effort", choices=EFFORT_LEVELS,
        help="reasoning effort; an explicit value wins over the effort stored in "
             "the project config (.agent-bridge/config.json); one of low, "
             "medium, high",
    )
    run_p.add_argument(
        "--permission", choices=PERMISSIONS, default="workspace",
        help="permission mode: workspace (default, the agent may edit inside the "
             "workspace), readonly (no writes; rejected by mcode with exit code 5) "
             "or full (no sandbox at all; use only in an isolated environment)",
    )
    run_p.add_argument(
        "--resume", metavar="SESSION_ID",
        help="id of an earlier session to continue; the session must belong to the "
             "same agent and the same cwd; without it a new session is started",
    )
    run_p.add_argument(
        "--timeout", type=int, default=1800, metavar="SECONDS",
        help="seconds before the agent subprocess is killed; default 1800",
    )
    run_p.add_argument(
        "--dry-run", action="store_true",
        help="print the generated command line without executing the agent; the "
             "brief, the cwd and the agent installation are still validated",
    )
    run_p.add_argument(
        "--no-verify-tools", action="store_true",
        help="claude only: do not pre-approve the test and build commands; the "
             "agent can edit but cannot verify its own work",
    )
    run_p.set_defaults(func=run_agent)

    list_p = sub.add_parser(
        "list",
        add_help=False,
        formatter_class=ManHelpFormatter,
        description=LIST_DESCRIPTION,
        epilog=man_epilog(LIST_EXAMPLES, EXIT_STATUS_ALWAYS_OK, LIST_SEE_ALSO),
        help="show which agent CLIs are installed and probe their model lists",
    )
    add_help_option(list_p)
    list_p.add_argument(
        "--no-models", action="store_true",
        help="only report whether each agent CLI is installed; do not probe the "
             "model lists and do not start any child process",
    )
    list_p.set_defaults(func=list_agents)

    status_p = sub.add_parser(
        "status",
        add_help=False,
        formatter_class=ManHelpFormatter,
        description=STATUS_DESCRIPTION,
        epilog=man_epilog(STATUS_EXAMPLES, EXIT_STATUS_ALWAYS_OK, STATUS_SEE_ALSO),
        help="report whether the project config (.agent-bridge/config.json) "
             "exists and is valid",
    )
    add_help_option(status_p)
    status_p.set_defaults(func=status_command)

    config_p = sub.add_parser(
        "config",
        add_help=False,
        formatter_class=ManHelpFormatter,
        description=CONFIG_DESCRIPTION,
        epilog=man_epilog(CONFIG_EXAMPLES, EXIT_STATUS_CONFIG_GROUP, CONFIG_SEE_ALSO),
        help="read or write the persistent agent/effort settings",
    )
    add_help_option(config_p)
    config_sub = config_p.add_subparsers(dest="config_verb", required=True, title="COMMANDS")

    set_p = config_sub.add_parser(
        "set",
        add_help=False,
        formatter_class=ManHelpFormatter,
        description=CONFIG_SET_DESCRIPTION,
        epilog=man_epilog(CONFIG_SET_EXAMPLES, EXIT_STATUS_CONFIG_SET, CONFIG_SET_SEE_ALSO),
        help="write agent and effort into .agent-bridge/config.json",
    )
    add_help_option(set_p)
    set_p.add_argument(
        "--agent", choices=AGENTS, required=True,
        help="execution agent to store; one of mcode, codex, claude, qoder",
    )
    set_p.add_argument(
        "--effort", choices=EFFORT_LEVELS, required=True,
        help="default effort level to store; one of low, medium, high",
    )
    set_p.set_defaults(func=config_set_command)

    return parser


def main(argv=None):
    parser = build_parser()
    args, unknown = parser.parse_known_args(argv)
    if unknown:
        parser.error("unrecognized arguments: " + " ".join(unknown))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
