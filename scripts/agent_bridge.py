#!/usr/bin/env python3
"""Unified runner that drives mcode / codex / claude CLIs with one interface.

Parameter mappings live in references/agents.md; model names live in
references/models.json. This script only looks them up.
"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
MODELS_FILE = SKILL_DIR / "references" / "models.json"

EXIT_OK = 0
EXIT_BAD_ARGS = 2
EXIT_NOT_INSTALLED = 3
EXIT_AUTH = 4
EXIT_UNSUPPORTED = 5
EXIT_TIMEOUT = 6
EXIT_AGENT_FAILED = 7
EXIT_BAD_CWD = 8

AGENTS = ("mcode", "codex", "claude")
TIERS = ("L1", "L2")
PERMISSIONS = ("workspace", "readonly", "full")

TIER_EFFORT = {"L1": "low", "L2": "medium"}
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


def load_models():
    if MODELS_FILE.exists():
        return json.loads(MODELS_FILE.read_text(encoding="utf-8"))
    return {}


def resolve_model(agent, tier, override):
    if override:
        return override
    return load_models().get(agent, {}).get(tier)


def build_command(agent, tier, cwd, model, permission, timeout, effort_override, verify_tools):
    effort = effort_override or TIER_EFFORT[tier]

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
    brief_path = Path(args.brief).resolve()
    if not brief_path.is_file():
        return fail(EXIT_BAD_ARGS, f"brief not found: {brief_path}", "bad_args")
    brief_text = brief_path.read_text(encoding="utf-8")
    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        return fail(EXIT_BAD_CWD, f"cwd is not a directory: {cwd}", "bad_cwd")
    if not shutil.which(args.agent):
        return fail(EXIT_NOT_INSTALLED, f"agent '{args.agent}' is not installed or not on PATH", "not_installed")

    model = resolve_model(args.agent, args.tier, args.model)
    try:
        cmd = build_command(
            agent=args.agent,
            tier=args.tier,
            cwd=cwd,
            model=model,
            permission=args.permission,
            timeout=args.timeout,
            effort_override=args.effort,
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
        "agent": args.agent,
        "tier": args.tier,
        "permission": args.permission,
        "effort": args.effort or TIER_EFFORT[args.tier],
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
        "final_message": extract_final_message(args.agent, proc.stdout),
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


def list_agents(_args):
    rows = [{"agent": agent, "installed": shutil.which(agent) is not None, "path": shutil.which(agent)}
            for agent in AGENTS]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return EXIT_OK


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-bridge", description=__doc__)
    sub = parser.add_subparsers(dest="verb", required=True)

    run_p = sub.add_parser("run", help="run a brief with one execution agent")
    run_p.add_argument("--agent", choices=AGENTS, required=True)
    run_p.add_argument("--tier", choices=TIERS, required=True)
    run_p.add_argument("--brief", required=True)
    run_p.add_argument("--cwd", default=os.getcwd())
    run_p.add_argument("--model", help="override the model for this run")
    run_p.add_argument("--effort", help="override the tier's default effort")
    run_p.add_argument("--permission", choices=PERMISSIONS, default="workspace")
    run_p.add_argument("--timeout", type=int, default=1800, help="seconds before the run is killed")
    run_p.add_argument("--dry-run", action="store_true", help="print the command without executing")
    run_p.add_argument("--no-verify-tools", action="store_true",
                       help="claude only: do not pre-approve test/build commands; the agent can edit but cannot self-verify")
    run_p.set_defaults(func=run_agent)

    sub.add_parser("list", help="show which execution agents are installed").set_defaults(func=list_agents)

    args = parser.parse_args(argv)
    if args.verb == "run" and args.effort and args.effort not in EFFORT_LEVELS:
        parser.error(f"--effort must be one of {EFFORT_LEVELS}")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
