#!/usr/bin/env python3
"""Unified runner that drives mcode / codex / claude CLIs with one interface.

Parameter mappings live in references/agents.md. The agent and the effort
level are fixed at initialization time in config.json; --agent / --effort are
explicit overrides for a single run.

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

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = SKILL_DIR / "config.json"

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


def config_path_str():
    return str(CONFIG_FILE)


def read_config():
    """Read and validate config.json.

    Returns (data, errors). data is the parsed object when the file holds
    readable JSON, otherwise None. errors explains why the config is not
    usable (empty list means the config is fully valid).
    """
    if not CONFIG_FILE.is_file():
        return None, ["config file not found: " + config_path_str()]
    try:
        raw = CONFIG_FILE.read_text(encoding="utf-8")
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
    """Atomically write config.json: temp file in the same dir + os.replace."""
    payload = {"agent": agent, "effort": effort}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n",
            dir=str(CONFIG_FILE.parent), prefix=".config.", suffix=".tmp", delete=False,
        ) as handle:
            tmp_path = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, CONFIG_FILE)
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
        print(" ".join(shlex.quote(t) for t in shown["command"]) + f" < {shlex.quote(Path(payload['brief']).name)}", file=sys.stderr)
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
    payload = write_config(args.agent, args.effort)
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


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-bridge", description=__doc__)
    sub = parser.add_subparsers(dest="verb", required=True)

    run_p = sub.add_parser("run", help="run a brief with one execution agent")
    run_p.add_argument("--agent", choices=AGENTS,
                       help="execution agent; defaults to the agent stored in config.json")
    run_p.usage = ("agent-bridge run [-h] [--agent {mcode,codex,claude,qoder}] --brief BRIEF "
                   "[--cwd CWD] [--model MODEL] [--effort {low,medium,high}] "
                   "[--permission {workspace,readonly,full}] [--resume SESSION_ID] "
                   "[--timeout TIMEOUT] [--dry-run] [--no-verify-tools]")
    run_p.add_argument("--brief", required=True)
    run_p.add_argument("--cwd", default=os.getcwd())
    run_p.add_argument("--model", help="override the model for this run")
    run_p.add_argument("--effort", choices=EFFORT_LEVELS,
                       help="override the effort level stored in config.json")
    run_p.add_argument("--permission", choices=PERMISSIONS, default="workspace")
    run_p.add_argument("--resume", metavar="SESSION_ID",
                       help="continue an earlier session of the same agent in the same cwd")
    run_p.add_argument("--timeout", type=int, default=1800, help="seconds before the run is killed")
    run_p.add_argument("--dry-run", action="store_true", help="print the command without executing")
    run_p.add_argument("--no-verify-tools", action="store_true",
                       help="claude only: do not pre-approve test/build commands; the agent can edit but cannot self-verify")
    run_p.set_defaults(func=run_agent)

    list_p = sub.add_parser("list", help="show which agent CLIs are installed and probe their model lists")
    list_p.add_argument("--no-models", action="store_true",
                         help="only report installation status; do not probe model lists")
    list_p.set_defaults(func=list_agents)

    sub.add_parser("status", help="report whether config.json exists and is valid").set_defaults(func=status_command)

    config_p = sub.add_parser("config", help="read or write the persistent agent/effort settings")
    config_sub = config_p.add_subparsers(dest="config_verb", required=True)
    set_p = config_sub.add_parser("set", help="write agent and effort into config.json")
    set_p.add_argument("--agent", choices=AGENTS, required=True)
    set_p.add_argument("--effort", choices=EFFORT_LEVELS, required=True)
    set_p.set_defaults(func=config_set_command)

    args, unknown = parser.parse_known_args(argv)
    if unknown:
        parser.error("unrecognized arguments: " + " ".join(unknown))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
