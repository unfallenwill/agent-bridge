#!/usr/bin/env python3
"""Unified runner that drives mcode / codex / claude CLIs with one interface.

Parameter mappings live in references/agents.md. The agent and the effort
level are fixed at initialization time in config.json; --agent / --effort are
explicit overrides for a single run.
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

AGENTS = ("mcode", "codex", "claude")
PERMISSIONS = ("workspace", "readonly", "full")

# Agents the `list` subcommand discovers. Only the first three can be
# executed by `run` (see AGENTS above); the rest are discovery-only.
DISCOVERY_AGENTS = ("mcode", "codex", "claude", "pi", "qoder", "codebuddy")
RUNNABLE_AGENTS = AGENTS

PROBE_TIMEOUT = 30
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

EFFORT_LEVELS = ("low", "medium", "high")

MCODE_PERMISSION = {"workspace": "smart", "full": "full"}
CODEX_SANDBOX = {"workspace": "workspace-write", "readonly": "read-only", "full": "danger-full-access"}
CLAUDE_PERMISSION = {"workspace": "acceptEdits", "readonly": "plan", "full": "bypassPermissions"}
CLAUDE_VERIFY_TOOLS = "Bash(python3:*),Bash(python:*),Bash(pytest:*),Bash(npm:*),Bash(pnpm:*),Bash(npx:*),Bash(yarn:*),Bash(node:*),Bash(go:*),Bash(cargo:*),Bash(make:*),Bash(git diff:*),Bash(git status:*),Bash(git ls-files:*)"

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
    "401 unauthorized",
    "http 401",
    "status 401",
)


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


def build_command(agent, cwd, model, permission, timeout, effort, verify_tools):
    if agent == "mcode":
        if permission == "readonly":
            raise ValueError("mcode has no read-only mode; use --permission workspace with a brief that forbids edits, or pick another agent")
        cmd = [
            "mcode", "exec",
            "--cwd", str(cwd),
            "--output-format", "json",
            "--effort", effort,
            "--permission", MCODE_PERMISSION[permission],
            "--prompt-mode", "coding",
        ]
        if model:
            cmd += ["--model", model]
        if timeout:
            cmd += ["--timeout", f"{timeout}s"]
        cmd += ["--input", "-"]
        return cmd

    if agent == "codex":
        cmd = [
            "codex", "exec",
            "--cd", str(cwd),
            "--json",
            "--skip-git-repo-check",
        ]
        if permission == "full":
            cmd += ["--dangerously-bypass-approvals-and-sandbox"]
        else:
            cmd += ["--sandbox", CODEX_SANDBOX[permission]]
        if model:
            cmd += ["--model", model]
        cmd += ["-c", f"model_reasoning_effort={effort}"]
        cmd.append("-")
        return cmd

    if agent == "claude":
        cmd = [
            "claude", "-p",
            "--output-format", "json",
            "--permission-prompts", "none",
            "--permission-mode", CLAUDE_PERMISSION[permission],
        ]
        if permission == "full":
            cmd.append("--allow-dangerously-skip-permissions")
        cmd += ["--effort", effort]
        if model:
            cmd += ["--model", model]
        if verify_tools and permission == "workspace":
            cmd += ["--allowedTools", CLAUDE_VERIFY_TOOLS]
        cmd.append("-")
        return cmd

    raise ValueError(f"unknown agent: {agent}")


def classify_failure(stderr_text, stdout_text):
    text = stderr_text.lower()
    for marker in AUTH_MARKERS:
        if marker in text:
            return "auth"
    return "agent_failed"


def extract_final_message(agent, stdout_text):
    if agent == "mcode":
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
    if agent == "claude":
        try:
            return json.loads(stdout_text).get("result", "")
        except json.JSONDecodeError:
            return stdout_text.strip()
    if agent == "codex":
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
    return stdout_text.strip()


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
            "Run 'agent_bridge.py config set --agent <mcode|codex|claude> --effort <low|medium|high>' "
            "to persist your choice, or pass --agent / --effort explicitly.",
            "not_initialized",
        )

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
        cmd = build_command(
            agent=agent,
            cwd=cwd,
            model=model,
            permission=args.permission,
            timeout=args.timeout,
            effort=effort,
            verify_tools=not args.no_verify_tools,
        )
    except (ValueError, KeyError) as exc:
        return fail(EXIT_UNSUPPORTED, str(exc), "unsupported")

    # On Windows, npm/pip CLI shims are .cmd/.bat files; CreateProcess cannot
    # launch them directly, so route them through the command interpreter.
    if os.name == "nt" and cmd:
        exe = shutil.which(cmd[0])
        if exe and Path(exe).suffix.lower() in (".cmd", ".bat"):
            cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", exe, *cmd[1:]]

    base = {
        "agent": agent,
        "permission": args.permission,
        "effort": effort,
        "model": model,
        "cwd": str(cwd),
        "brief": str(brief_path),
        "command": cmd,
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
        "final_message": extract_final_message(agent, proc.stdout),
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


MODEL_SOURCES = {
    "mcode": "mcode provider list --json",
    "codex": "codex debug models",
    "claude": "claude --help",
    "pi": "pi --list-models",
    "qoder": "qoder --list-models",
    "codebuddy": "codebuddy --help",
}


def strip_ansi(text):
    return ANSI_RE.sub("", text or "")


def run_probe(command, timeout=PROBE_TIMEOUT):
    """Run a discovery command and return (returncode, stdout, stderr).

    On Windows the npm/pip shims are .cmd/.bat files that CreateProcess
    cannot launch directly, so they are routed through the command
    interpreter, same as the `run` path does.
    """
    cmd = list(command)
    if os.name == "nt":
        exe = shutil.which(cmd[0])
        if exe and Path(exe).suffix.lower() in (".cmd", ".bat"):
            cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", exe, *cmd[1:]]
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


def _model_id(value):
    """Normalize one model entry that may be a string or a dict."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("id", "model", "name", "slug", "modelId"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None

def parse_mcode_models(text):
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
            model_id = _model_id(entry)
            if model_id and model_id not in models:
                models.append(model_id)
    return models


def parse_codex_models(text):
    data = json.loads(text)
    entries = data.get("models") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("no 'models' array in codex debug models output")
    models = []
    for entry in entries:
        model_id = _model_id(entry)
        if model_id and model_id not in models:
            models.append(model_id)
    return models


def parse_claude_models(text):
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


def parse_pi_models(text):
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

def parse_qoder_models(text):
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


def parse_codebuddy_models(text):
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


PROBE_COMMANDS = {
    "mcode": (["mcode", "provider", "list", "--json"], parse_mcode_models),
    "codex": (["codex", "debug", "models"], parse_codex_models),
    "claude": (["claude", "--help"], parse_claude_models),
    "pi": (["pi", "--list-models"], parse_pi_models),
    "qoder": (["qoder", "--list-models"], parse_qoder_models),
    "codebuddy": (["codebuddy", "--help"], parse_codebuddy_models),
}


def probe_models(agent):
    """Probe one agent's model list.

    Returns (models, error). models is None when the probe failed, in
    which case error explains why. This function never raises.
    """
    command, parser = PROBE_COMMANDS[agent]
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
        return parser(stdout), None
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return None, "could not parse output: " + str(exc)

def list_agents(_args):
    """List locally installed agent CLIs and probe their model lists.

    Never fails: a probe that errors, times out or cannot be parsed leaves
    models=null with models_error explaining why.
    """
    rows = []
    for agent in DISCOVERY_AGENTS:
        path = shutil.which(agent)
        row = {
            "agent": agent,
            "installed": path is not None,
            "path": path,
            "supported": agent in RUNNABLE_AGENTS,
            "models": None,
            "models_source": MODEL_SOURCES[agent],
            "models_error": None,
        }
        if path is not None and not _args.no_models:
            models, error = probe_models(agent)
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
    run_p.usage = ("agent-bridge run [-h] [--agent {mcode,codex,claude}] --brief BRIEF "
                   "[--cwd CWD] [--model MODEL] [--effort {low,medium,high}] "
                   "[--permission {workspace,readonly,full}] [--timeout TIMEOUT] [--dry-run] [--no-verify-tools]")
    run_p.add_argument("--brief", required=True)
    run_p.add_argument("--cwd", default=os.getcwd())
    run_p.add_argument("--model", help="override the model for this run")
    run_p.add_argument("--effort", choices=EFFORT_LEVELS,
                       help="override the effort level stored in config.json")
    run_p.add_argument("--permission", choices=PERMISSIONS, default="workspace")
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
