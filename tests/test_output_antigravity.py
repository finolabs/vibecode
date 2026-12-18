"""Antigravity output payloads and installation in an isolated account."""
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
PADDING = "Synthetic output line with café.\n" * 320
STATUS = "Command exited with code {}.\n\nCommand output:\n"
SAVED = ("The tool's output was truncated due to being too long. "
         "You can find the full output in a file at file:///example/steps/1/output.txt.\n")
PREVIEW = "\nHere is a preview with the middle of the output truncated:\n"


class AntigravityOutputTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = account(self, Path(directory.name).resolve() / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.root.mkdir(parents=True)
        self.settings = self.root / "settings.json"
        self.state = self.root / "state"
        self.cwd = self.home / "checkout"
        self.cwd.mkdir()
        env = mock.patch.dict(os.environ, {"PATH": os.defpath}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        import output_cut_hook
        self.hook = output_cut_hook
        self.configure({"enabled": True})

    def configure(self, area):
        data = {"schema": 1, "converted": "2026-12-15"}
        if area is not None:
            data["output_cut"] = area
        self.settings.write_text(json.dumps(data))
        self.settings.chmod(0o600)

    def event(self, result, command="cat ordinary.txt"):
        return {"hookEventName": "PostToolUse", "toolCall": {"name": "run_command",
                "args": {"CommandLine": command, "Cwd": str(self.cwd)}}, "result": result,
                "conversationId": "synthetic-session", "cwd": str(self.home)}

    def invoke(self, event):
        data = event if isinstance(event, bytes) else json.dumps(event).encode()
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
                contextlib.redirect_stdout(out := io.StringIO()), contextlib.redirect_stderr(err := io.StringIO()):
            self.assertEqual(self.hook.main(antigravity=True), 0)
        self.assertEqual(err.getvalue(), "")
        return out.getvalue()

    def test_a_failed_command_stays_whole(self):
        body = PADDING + "src/a.py:3:1: F401 synthetic finding\n" + PADDING
        for code in (1, 3, -9):
            with self.subTest(code=code):
                self.assertEqual(self.invoke(self.event(STATUS.format(code) + body)), "")
        self.assertTrue(self.invoke(self.event(STATUS.format(0) + body)))

    def test_a_short_form_keeps_the_status_and_failures(self):
        body = PADDING + "FAIL: synthetic midpoint\n" + PADDING
        header = STATUS.format(0)
        result = header + body
        short = json.loads(self.invoke(self.event(result)))["overwriteResult"]
        self.assertTrue(short.startswith(header))
        self.assertLess(len(short), len(result) * 0.75)
        self.assertIn("FAIL: synthetic midpoint", short)
        record = Path(short.split("Full output: ", 1)[1].split(" | ", 1)[0])
        self.assertEqual(record.read_text(), body)

    def test_a_sandbox_note_before_the_output_is_part_of_the_status(self):
        advice = ("If you think the failure is because of running in the sandbox, you can run the command again with "
                  "`BypassSandbox` set to true to request explicit user permission.\n\n")
        for note in (advice, "There were sandbox errors that may or may not be related to the failure. " + advice):
            header = STATUS.format(0).replace("Command output:", note + "Command output:")
            with self.subTest(note=note[:10]):
                short = json.loads(self.invoke(self.event(header + PADDING + "FAIL: midpoint\n" + PADDING)))["overwriteResult"]
                self.assertTrue(short.startswith(header))
                self.assertIn("FAIL: midpoint", short)

    def test_host_saved_preview_preserves_the_link_without_saving_a_copy(self):
        header = STATUS.format(0)
        preview = PADDING + "ERROR: synthetic midpoint\n" + PADDING
        for result in (SAVED + PREVIEW + header + preview, header + preview + SAVED):
            with self.subTest(prefix=result.startswith(SAVED)):
                short = json.loads(self.invoke(self.event(result)))["overwriteResult"]
                self.assertEqual(short.splitlines()[0], result.splitlines()[0])
                self.assertIn(header, short)
                self.assertIn(SAVED, short)
                self.assertIn("ERROR: synthetic midpoint", short)
                self.assertIn("Checked only the host preview.", short)
                self.assertFalse((self.state / "output").exists())

    def test_short_malformed_and_exempt_results_pass_through(self):
        header = STATUS.format(0)
        (self.cwd / "alias.txt").symlink_to(self.cwd / "AGENTS.md")
        for event in (b"{", [], self.event(header + "small"), self.event(PADDING), self.event({"text": PADDING}),
                      self.event(header + PADDING, "cat alias.txt"), self.event(header + PADDING, "printenv"),
                      self.event(header + PADDING, "grep sample .system_generated/steps/1/output.txt"),
                      self.event(header + PADDING) | {"toolCall": {"name": "read_file"}}):
            with self.subTest(shape=type(event).__name__):
                self.assertEqual(self.invoke(event), "")
        self.assertFalse(self.state.exists())

    def test_settings_absent_off_and_kill_switch(self):
        event = self.event(STATUS.format(0) + PADDING)
        for area in (None, {}, {"enabled": False}):
            self.configure(area)
            self.assertEqual(self.invoke(event), "")
        self.settings.unlink()
        self.assertEqual(self.invoke(event), "")
        self.configure({"enabled": True})
        with mock.patch.dict(os.environ, {"FNL_OUTPUT_CUT": "off"}):
            self.assertEqual(self.invoke(event), "")
        self.assertFalse(self.state.exists())

    def test_read_only_preview_stale_refusal_and_private_backup(self):
        plugin = self.home / "output plugin 'test'"
        (plugin / "scripts").mkdir(parents=True)
        (plugin / "scripts/output_cut_hook.py").touch()
        config = self.home / ".gemini/config/hooks.json"
        config.parent.mkdir(parents=True)
        other = b'"other" : { "PreToolUse" : [], "number": 1e2 }'
        raw = b"{\n  " + other + b"\n}\n"
        config.write_bytes(raw)
        settings = self.settings.read_bytes()
        sys.path.insert(0, str(ROOT / "skills/setup/scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "skills/setup/scripts"))
        import output_cut_setup as setup
        patch = mock.patch.object(setup, "__file__", str(plugin / "skills/setup/scripts/output_cut_setup.py"))
        patch.start()
        self.addCleanup(patch.stop)

        def run(*args):
            with contextlib.redirect_stdout(out := io.StringIO()), contextlib.redirect_stderr(err := io.StringIO()):
                return setup.main(args), out.getvalue(), err.getvalue()

        code, preview, error = run("preview")
        self.assertEqual((code, error), (0, ""))
        self.assertIn('"matcher": "run_command"', preview)
        self.assertNotIn(other.decode(), preview)
        self.assertEqual(config.read_bytes(), raw)
        self.assertEqual(list(config.parent.iterdir()), [config])
        digest = preview.split("Digest: ", 1)[1].strip()
        self.assertEqual(run("apply", "--digest", digest)[0], 1)
        config.write_bytes(raw + b"\n")
        self.assertEqual(run("apply", "--digest", digest, "--yes")[0], 1)
        self.assertEqual(config.read_bytes(), raw + b"\n")
        config.write_bytes(raw)
        code, applied, error = run("apply", "--digest", digest, "--yes")
        self.assertEqual((code, error), (0, ""))
        backup = Path(applied.splitlines()[0].removeprefix("Backup: "))
        self.assertEqual(backup.read_bytes(), raw)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertIn(other, config.read_bytes())
        groups = json.loads(config.read_bytes())
        handler, = groups[setup.GROUP]["PostToolUse"]
        self.assertEqual(handler["matcher"], "run_command")
        self.assertIn("output_cut_hook.py", handler["hooks"][0]["command"])
        self.assertIn("--antigravity", handler["hooks"][0]["command"])
        installed = config.read_bytes()
        code, preview, error = run("preview", "--remove")
        self.assertEqual((code, error, config.read_bytes()), (0, "", installed))
        removal = preview.split("Digest: ", 1)[1].strip()
        self.assertEqual(run("apply", "--digest", removal, "--yes")[0], 1)
        self.assertEqual(run("apply", "--digest", removal, "--yes", "--remove")[0], 0)
        self.assertNotIn(setup.GROUP, json.loads(config.read_bytes()))
        self.assertIn(other, config.read_bytes())
        self.assertEqual(self.settings.read_bytes(), settings)
        self.assertFalse(self.state.exists())
