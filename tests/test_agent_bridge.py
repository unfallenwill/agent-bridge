#!/usr/bin/env python3
"""Behaviour tests for scripts/agent_bridge.py.

The golden fixtures in tests/golden/dry_run.json pin the exact command line
each adapter builds. Everything else (message extraction, model parsing,
list/status output) is pinned here.
"""

import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPT = SKILL_DIR / "scripts" / "agent_bridge.py"
GOLDEN = Path(__file__).resolve().parent / "golden" / "dry_run.json"


def load_module():
    spec = importlib.util.spec_from_file_location("agent_bridge", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bridge = load_module()


def run_cli(args, cwd=None):
    """Run the bridge CLI as a subprocess and return (returncode, stdout, stderr)."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def strip_exe(command):
    """Drop the executable (and the Windows cmd.exe shim) from a command."""
    tokens = list(command)
    if (
        len(tokens) >= 4
        and os.path.basename(tokens[0]).lower() in ("cmd.exe", "cmd")
        and tokens[1] == "/d"
        and tokens[2] == "/c"
    ):
        return tokens[4:]
    return tokens[1:]


class GoldenDryRunTest(unittest.TestCase):
    """Every golden case must reproduce the exact adapter command line."""

    def setUp(self):
        self.cases = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)
        self.brief = self.tmp_path / "brief.md"
        self.brief.write_text("do the thing\n", encoding="utf-8")
        self.cwd = self.tmp_path / "workdir"
        self.cwd.mkdir()
        self.cwd_variants = {
            str(self.cwd),
            str(self.cwd.resolve()),
            str(self.tmp_path / "workdir"),
        }

    def normalize(self, command):
        args = strip_exe(command)
        out = []
        for token in args:
            for variant in self.cwd_variants:
                token = token.replace(variant, "<cwd>")
            out.append(token)
        return out

    def test_golden_cases(self):
        self.assertEqual(len(self.cases), 18)
        self.assertEqual(
            [case["case"] for case in self.cases[:10]],
            [
                "mcode_ws", "mcode_full", "mcode_ro",
                "codex_ws", "codex_ro", "codex_full",
                "claude_ws", "claude_ws_nover", "claude_ro", "claude_full",
            ],
        )
        for case in self.cases:
            with self.subTest(case=case["case"]):
                argv = [
                    "run",
                    *case["argv"],
                    "--brief", str(self.brief),
                    "--cwd", str(self.cwd),
                    "--dry-run",
                ]
                code, out, _err = run_cli(argv)
                self.assertEqual(code, case["exit_code"])
                payload = json.loads(out)
                self.assertEqual(payload.get("error_category"), case["error_category"])
                if case["args"] is None:
                    self.assertNotIn("command", payload)
                else:
                    self.assertEqual(self.normalize(payload["command"]), case["args"])
                    # a dry run never opens a session, but the key is always there
                    self.assertIn("session_id", payload)
                    self.assertIsNone(payload["session_id"])


class EmitTest(unittest.TestCase):
    def test_dry_run_redirect_uses_absolute_brief_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            brief = Path(tmp) / "brief with spaces.md"
            brief.write_text("do the thing\n", encoding="utf-8")
            code, out, err = run_cli([
                "run", "--agent", "mcode", "--effort", "medium",
                "--brief", str(brief), "--cwd", tmp, "--dry-run",
            ])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["stdin_source"], str(brief.resolve()))
            self.assertNotIn("brief", payload)
            self.assertTrue(err.endswith(f" < {shlex.quote(str(brief.resolve()))}\n"), err)


class ExtractFinalMessageTest(unittest.TestCase):
    def test_mcode(self):
        adapter = bridge.ADAPTERS["mcode"]
        cases = [
            ('{"final_message":"done"}', "done"),
            ('{"result":"r"}', "r"),
            ('{"output":"o"}', "o"),
            ("raw text", "raw text"),
            ("{}", "{}"),
        ]
        for stdout, expected in cases:
            with self.subTest(stdout=stdout):
                self.assertEqual(adapter.extract_final_message(stdout), expected)

    def test_claude(self):
        adapter = bridge.ADAPTERS["claude"]
        self.assertEqual(adapter.extract_final_message('{"result":"ok"}'), "ok")
        self.assertEqual(adapter.extract_final_message("boom"), "boom")

    def test_codex(self):
        adapter = bridge.ADAPTERS["codex"]
        two_lines = (
            '{"type":"item.completed","item":{"type":"agent_message","text":"a"}}\n'
            '{"type":"item.completed","item":{"type":"agent_message","text":"b"}}'
        )
        self.assertEqual(adapter.extract_final_message(two_lines), "a\nb")
        self.assertEqual(adapter.extract_final_message('{"type":"x"}'), '{"type":"x"}')

    def test_qoder(self):
        adapter = bridge.ADAPTERS["qoder"]
        self.assertEqual(adapter.extract_final_message('{"result":"ok"}'), "ok")
        self.assertEqual(adapter.extract_final_message("plain text"), "plain text")


class ExtractSessionIdTest(unittest.TestCase):
    """Every executable adapter reports the session it ran in, or None."""

    def test_default_adapter_returns_none(self):
        self.assertIsNone(bridge.AgentAdapter().extract_session_id('{"session_id":"x"}'))

    def test_mcode(self):
        adapter = bridge.ADAPTERS["mcode"]
        self.assertEqual(adapter.extract_session_id('{"sessionId":"s1"}'), "s1")
        self.assertEqual(adapter.extract_session_id('{"session_id":"s2"}'), "s2")
        self.assertIsNone(adapter.extract_session_id("not json"))
        self.assertIsNone(adapter.extract_session_id("{}"))
        self.assertIsNone(adapter.extract_session_id(""))

    def test_codex(self):
        adapter = bridge.ADAPTERS["codex"]
        started = '{"type":"thread.started","thread_id":"t1"}'
        self.assertEqual(adapter.extract_session_id(started), "t1")
        self.assertEqual(
            adapter.extract_session_id('{"type":"item.completed"}\n' + started),
            "t1",
        )
        self.assertIsNone(adapter.extract_session_id('{"type":"item.completed"}'))
        self.assertIsNone(adapter.extract_session_id("not json"))

    def test_claude(self):
        adapter = bridge.ADAPTERS["claude"]
        self.assertEqual(adapter.extract_session_id('{"session_id":"c1"}'), "c1")
        self.assertIsNone(adapter.extract_session_id('{"result":"ok"}'))
        self.assertIsNone(adapter.extract_session_id("not json"))

    def test_qoder(self):
        adapter = bridge.ADAPTERS["qoder"]
        self.assertEqual(adapter.extract_session_id('{"session_id":"c1"}'), "c1")
        self.assertIsNone(adapter.extract_session_id('{"result":"ok"}'))
        self.assertIsNone(adapter.extract_session_id("not json"))


class ParseModelsTest(unittest.TestCase):
    def test_mcode(self):
        adapter = bridge.ADAPTERS["mcode"]
        payload = json.dumps({
            "providers": [
                {"models": ["a", {"id": "b"}, "a"]},
                {"models": [{"name": "c"}]},
            ]
        })
        self.assertEqual(adapter.parse_models(payload), ["a", "b", "c"])
        with self.assertRaises(ValueError):
            adapter.parse_models("{}")

    def test_codex(self):
        adapter = bridge.ADAPTERS["codex"]
        self.assertEqual(
            adapter.parse_models(json.dumps({"models": [{"slug": "x"}, "y"]})),
            ["x", "y"],
        )

    def test_claude(self):
        adapter = bridge.ADAPTERS["claude"]
        text = "  --model <model>  Model. (e.g., 'fable', 'opus', 'sonnet')\n  --other x"
        self.assertEqual(adapter.parse_models(text), ["fable", "opus", "sonnet"])

    def test_pi(self):
        adapter = bridge.ADAPTERS["pi"]
        text = "provider model ctx\nopenai gpt-4 8k"
        self.assertEqual(adapter.parse_models(text), ["openai/gpt-4"])

    def test_qoder(self):
        adapter = bridge.ADAPTERS["qoder"]
        self.assertEqual(adapter.parse_models("MODEL\nm1\nm2"), ["m1", "m2"])

    def test_codebuddy(self):
        adapter = bridge.ADAPTERS["codebuddy"]
        self.assertEqual(
            adapter.parse_models("--model  Currently supported: (a, b)"),
            ["a", "b"],
        )


class ListCommandTest(unittest.TestCase):
    def test_list_no_models(self):
        code, out, _err = run_cli(["list", "--no-models"])
        self.assertEqual(code, 0)
        rows = json.loads(out)
        self.assertEqual([row["agent"] for row in rows], ["mcode", "codex", "claude", "pi", "qoder", "codebuddy"])
        self.assertEqual([row["supported"] for row in rows], [True, True, True, False, True, False])
        for row in rows:
            self.assertIsNone(row["models"])
            self.assertIsNone(row["models_error"])


class StatusCommandTest(unittest.TestCase):
    def test_status(self):
        code, out, _err = run_cli(["status"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        for key in ("initialized", "path", "config", "errors"):
            self.assertIn(key, payload)


class ConfigLocationTest(unittest.TestCase):
    """The config belongs to the invoking project, not the skill directory."""

    def config_path(self, directory):
        return (Path(directory) / ".agent-bridge" / "config.json").resolve()

    def test_status_resolves_config_against_working_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _err = run_cli(["status"], cwd=tmp)
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertEqual(Path(payload["path"]).resolve(), self.config_path(tmp))
            self.assertFalse(payload["initialized"])
            self.assertTrue(payload["errors"])

    def test_config_set_creates_project_config_in_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _err = run_cli(
                ["config", "set", "--agent", "codex", "--effort", "low"],
                cwd=tmp,
            )
            self.assertEqual(code, 0)
            payload = json.loads(out)
            path = self.config_path(tmp)
            self.assertEqual(Path(payload["path"]).resolve(), path)
            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                {"agent": "codex", "effort": "low"},
            )

            code, out, _err = run_cli(["status"], cwd=tmp)
            self.assertEqual(code, 0)
            status = json.loads(out)
            self.assertTrue(status["initialized"])
            self.assertEqual(status["config"], {"agent": "codex", "effort": "low"})


class HelpTest(unittest.TestCase):
    """Every command prints a man style page on -h/--help."""

    MAN_SECTIONS = ("NAME", "SYNOPSIS", "DESCRIPTION", "OPTIONS", "EXAMPLES",
                    "EXIT STATUS", "SEE ALSO")

    PAGES = (
        ["--help"],
        ["run", "--help"],
        ["list", "--help"],
        ["status", "--help"],
        ["config", "--help"],
        ["config", "set", "--help"],
    )

    def page(self, args):
        code, out, _err = run_cli(args)
        self.assertEqual(code, 0)
        return out

    def assert_sections(self, text):
        lines = [line.rstrip() for line in text.splitlines()]
        index = {}
        for section in self.MAN_SECTIONS:
            matches = [i for i, line in enumerate(lines)
                       if line == section or line.startswith(section + ":")]
            self.assertTrue(matches, "missing section " + section)
            index[section] = matches[0]
        order = ["NAME", "DESCRIPTION", "OPTIONS", "EXAMPLES",
                 "EXIT STATUS", "SEE ALSO"]
        positions = [index[section] for section in order]
        self.assertEqual(positions, sorted(positions),
                         "sections are not in man page order")
        self.assertLess(index["SYNOPSIS"], index["NAME"])

    def test_every_command_has_all_sections(self):
        for args in self.PAGES:
            with self.subTest(args=args):
                self.assert_sections(self.page(args))

    def test_top_level_has_commands_and_files(self):
        text = self.page(["--help"])
        self.assert_sections(text)
        lines = [line.rstrip() for line in text.splitlines()]
        self.assertIn("COMMANDS:", lines)
        self.assertIn("FILES", lines)
        self.assertIn("config.json", text)

    def test_run_page_documents_the_important_options(self):
        text = self.page(["run", "--help"])
        self.assert_sections(text)
        for token in ("--resume", "session_id", "--permission", "--dry-run",
                      "--timeout", "--no-verify-tools", "--brief", "--cwd",
                      "--model", "--effort", "--agent"):
            self.assertIn(token, text)
        # the three permission modes and their meaning
        for mode in ("workspace", "readonly", "full"):
            self.assertIn(mode, text)
        self.assertIn("isolated environment", text)
        # resolution order: an explicit flag wins over config.json
        self.assertIn("explicit", text)
        self.assertIn("config.json", text)

    def test_list_page_documents_supported_and_no_models(self):
        text = self.page(["list", "--help"])
        self.assert_sections(text)
        self.assertIn("supported", text)
        self.assertIn("--no-models", text)
        self.assertIn("no child process is started", text)

    def test_status_page_documents_the_four_keys(self):
        text = self.page(["status", "--help"])
        self.assert_sections(text)
        for key in ("initialized", "path", "config", "errors"):
            self.assertIn(key, text)

    def test_config_set_page_documents_values_and_atomic_write(self):
        text = self.page(["config", "set", "--help"])
        self.assert_sections(text)
        for agent in ("mcode", "codex", "claude", "qoder"):
            self.assertIn(agent, text)
        for effort in ("low", "medium", "high"):
            self.assertIn(effort, text)
        self.assertIn("atomic", text)

    def test_config_page_lists_its_subcommand(self):
        text = self.page(["config", "--help"])
        self.assert_sections(text)
        self.assertIn("COMMANDS:", [line.rstrip() for line in text.splitlines()])
        self.assertIn("set", text)


class SourceStructureTest(unittest.TestCase):
    def test_no_per_agent_branching(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(source.count("if agent =="), 0)
        self.assertEqual(source.count("elif agent =="), 0)

    def test_registry_order(self):
        self.assertEqual(
            list(bridge.ADAPTERS),
            ["mcode", "codex", "claude", "pi", "qoder", "codebuddy"],
        )
        self.assertEqual(bridge.AGENTS, ("mcode", "codex", "claude", "qoder"))
        self.assertEqual(
            bridge.DISCOVERY_AGENTS,
            ("mcode", "codex", "claude", "pi", "qoder", "codebuddy"),
        )

    def test_discovery_agents_have_no_build_command(self):
        for name in ("pi", "codebuddy"):
            self.assertFalse(hasattr(bridge.ADAPTERS[name], "build_command"))


if __name__ == "__main__":
    unittest.main()
