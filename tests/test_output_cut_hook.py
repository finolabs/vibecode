"""Output cutting with synthetic Claude Code records and an isolated account."""
import contextlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
PADDING = "Synthetic output line with café.\n" * 320


class OutputCutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = account(self, Path(tmp.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        self.root.mkdir(parents=True)
        self.state = self.root / "state"
        self.store = self.state / "output"
        self.cwd = self.home / "checkout"
        self.cwd.mkdir()
        self.env = {"PATH": os.defpath}
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        import output_cut_hook
        import session_start
        self.hook, self.start = output_cut_hook, session_start
        self.settings({"enabled": True})

    def settings(self, area):
        data = {"schema": 1, "converted": "2026-12-15"}
        if area is not None:
            data["output_cut"] = area
        path = self.root / "settings.json"
        path.write_text(json.dumps(data))
        path.chmod(0o600)
        return path

    def bash(self, out=PADDING, err="", command="printf synthetic", **fields):
        return {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(self.cwd),
                "session_id": "synthetic-session", "tool_input": {"command": command},
                "tool_response": {"stdout": out, "stderr": err, "interrupted": False, "isImage": False, **fields}}

    def read(self, path="ordinary.txt", content=PADDING, **fields):
        lines = len(content.splitlines())
        return {"hook_event_name": "PostToolUse", "tool_name": "Read", "cwd": str(self.cwd),
                "session_id": "synthetic-session", "tool_input": {"file_path": path, **fields},
                "tool_response": {"type": "text", "file": {"filePath": str(self.cwd / path), "content": content,
                                                          "startLine": 1, "numLines": lines, "totalLines": lines}}}

    def run_hook(self, record):
        data = record if isinstance(record, bytes) else json.dumps(record).encode()
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
                contextlib.redirect_stdout(out := io.StringIO()), contextlib.redirect_stderr(err := io.StringIO()):
            self.assertEqual(self.hook.main(), 0)
        self.assertEqual(err.getvalue(), "")
        return out.getvalue()

    def replacement(self, record):
        output = self.run_hook(record)
        self.assertTrue(output)
        inner = json.loads(output)["hookSpecificOutput"]
        self.assertEqual(inner["hookEventName"], "PostToolUse")
        return inner["updatedToolOutput"]

    def startup(self, *args):
        with mock.patch.object(self.start, "state_block", return_value="synthetic state\n"), \
                mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{}"))), \
                contextlib.redirect_stdout(out := io.StringIO()):
            self.assertEqual(self.start.main(args), 0)
        return out.getvalue()

    def stored(self, replacement):
        header = replacement["stdout"].splitlines()[0]
        return Path(header.split("Full output: ", 1)[1])

    def test_off_invalid_absent_and_worker_skip_stdin_and_writes(self):
        def silent():
            with mock.patch.object(sys, "stdin") as stdin, contextlib.redirect_stdout(out := io.StringIO()):
                self.assertEqual(self.hook.main(), 0)
                stdin.buffer.read.assert_not_called()
            self.assertEqual(out.getvalue(), "")
            self.assertFalse(self.state.exists())

        for area in (None, {}, {"enabled": False}, {"enabled": "true"}, {"enabled": True, "unknown": False}):
            with self.subTest(area=area):
                self.settings(area)
                silent()
        path = self.settings({"enabled": True})
        path.chmod(0o644)
        silent()
        path.unlink()
        (self.root / "host.md").write_text("## Output cutting\nEnabled: true\n")
        silent()
        self.settings({"enabled": True})
        with mock.patch.dict(os.environ, {"FNL_OUTPUT_CUT": "off"}):
            silent()
            self.assertNotIn(self.hook.WARNING.split(" (")[0], self.startup("--output-cut-health"))
        with mock.patch.dict(os.environ, {"FNL_RUN_ROLE": "worker", "FNL_DISPATCH_ID": "d20261215-100956-0000"}):
            silent()
            self.assertEqual(self.startup("--output-cut-health"), self.start.WORKER_LINE)

    def test_protected_names_real_paths_and_dynamic_bash_paths(self):
        names = (
            "skills/work/SKILL.md", "references/detail.md", "rules/local.md", "agents/reviewer.md",
            "SKILL.md", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.afk.md", "AGENTS.override.md",
            "GEMINI.md", "host.md", "host-template.md", "settings.json", "project-constitution.md",
            "dispatch-brief.md", "notes/context.md", "last-handover.md", "MEMORY.md", "memories/record.md",
            str(self.store / "sample" / "1-log.txt"),
        )
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(self.run_hook(self.read(name)), "")
                self.assertEqual(self.run_hook(self.bash(command=f"cat '{name}'")), "")
        target = self.cwd / "CLAUDE.md"
        target.write_text(PADDING)
        link = self.cwd / "ordinary.txt"
        link.symlink_to(target)
        (self.cwd / "a=b").symlink_to(target)
        self.assertEqual(self.run_hook(self.read(link.name)), "")
        self.assertEqual(self.run_hook(self.bash(command=f"cat {link.name}")), "")
        for command in ('cat "$file"', 'tail "$(printf ordinary.txt)"', "cat *.txt", "cat 'AG'ENTS.md",
                        "python3 handover_state.py read", "python3 review_brief.py", "python3 instructions_write.py",
                        "python3 -I scripts/session_start.py", "python3 -I scripts/precompact.py",
                        "grep pattern < ordinary.txt", "cat a=b", "sh -c 'cat ordinary.txt'"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command=command)), "")
        self.assertFalse(self.store.exists())

    def test_kinds_preserve_failure_lines_and_show_their_summary(self):
        filler = ["neutral row " + "x" * 32] * 230
        failure = "ErRoR synthetic marker"
        diff = ["diff --git a/example b/example", "--- a/example", "+++ b/example", "@@ -1,2 +1,233 @@",
                "-old row", *("+" + line for line in filler), " " + failure]
        commits = [f"{index:07x} Change {index} " + "x" * 30 for index in range(230)]
        cases = [
            ("test", "python3 -m unittest", [*filler, "=" * 70, "FAIL: test_case", "-" * 70,
                                          "detail is retained too", failure, "-" * 70, "Ran 230 tests", "FAILED (failures=1)"],
             "detail is retained too"),
            ("test", "pytest tests", [*filler, "====== FAILURES ======", "item", failure,
                                      "plain traceback detail", "====== 1 failed, 229 passed in 1s ======"],
             "229 passed"),
            ("test", "npm run test", [*filler, " FAIL  example.test.js", "plain assertion detail", failure,
                                      " Test Files  1 failed", " Tests  1 failed, 229 passed"], "plain assertion detail"),
            ("diff", "git diff", diff, "a/example b/example (+230 -1)"),
            ("git-log", "git log --oneline", [*commits[:-1], commits[-1] + " " + failure], "230 commits"),
            ("json", "jq . data.json", ["[", '"example",', *(json.dumps(line) + "," for line in filler),
                                        json.dumps(failure), "]"], "Array length: 232, element types: string"),
            ("json", "jq . data.json", ["{", '"name": "example",', '"items": [',
                                        *(json.dumps(line) + "," for line in filler), json.dumps(failure), "]", "}"],
             'Keys: "name" (string), "items" (array)'),
            ("log", "journalctl", ["INFO first", *filler, failure, "INFO last"], "(repeated 230 times)"),
            ("other", "printf synthetic", ["first", *filler, failure, "last"], "last"),
            ("other", "git diff", ["first", *filler, failure, "last"], "last"),
        ]
        for kind, command, lines, description in cases:
            with self.subTest(kind=kind, command=command):
                original = "\n".join(lines) + "\n"
                result = self.replacement(self.bash(original, command=command))
                data = result["stdout"]
                failure_at = next(i for i, line in enumerate(lines, 1) if failure in line)
                self.assertIn(f"{failure_at}: {lines[failure_at - 1]}", data)
                self.assertIn(description, data)
                self.assertEqual(self.stored(result).name.split("-", 1)[1], f"{kind}.txt")
                self.assertLessEqual(len(data.encode()) * 4, len(original.encode()) * 3)

    def test_read_limits_files_without_storing_and_preserves_shape(self):
        text = "First line\nFaTaL first\n" + PADDING + "Error: late problem\n"
        event = self.read(content=text)
        event["tool_response"]["file"]["extra"] = {"keep": True}
        result = self.replacement(event)
        excerpt = result["file"]["content"]
        self.assertTrue(excerpt.startswith("First line\n2: FaTaL first\n"))
        self.assertIn(f"{len(text.splitlines())}: Error: late problem", excerpt)
        self.assertIn("Continue reading with offset and limit.", excerpt)
        self.assertLessEqual(len(excerpt.encode()), 4096)
        self.assertEqual(result, {"type": "text", "file": dict(event["tool_response"]["file"], content=excerpt)})
        for key, value in (("offset", 0), ("limit", 500), ("pages", "1")):
            self.assertEqual(self.run_hook(self.read(**{key: value})), "")
        self.assertFalse(self.store.exists())

    def test_store_is_exact_private_bounded_and_retrievable(self):
        out, err = PADDING + "end", "Error: keep this\n"
        original = out + err
        event = self.bash(out, err, gitOperation={"preserve": True})
        result = self.replacement(event)
        self.assertEqual(result, dict(event["tool_response"], stdout=result["stdout"], stderr=""))
        self.assertTrue(result["stdout"].startswith(f"Output: {len(original.encode())} bytes, 321 lines. "))
        self.assertIn(f"{out.count(chr(10)) + 1}: endError: keep this", result["stdout"])
        path = self.stored(result)
        self.assertTrue(path.is_relative_to(self.store))
        self.assertRegex(path.parent.name, r"^[a-f0-9]{64}$")
        self.assertEqual(path.read_bytes(), original.encode())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        for folder in (path.parent, self.store):
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(self.run_hook(self.bash(command=f"grep pattern '{path}'")), "")
        self.assertEqual(self.run_hook(self.read(str(path))), "")
        self.assertEqual(self.run_hook(self.bash("x" * (8 * 1024 * 1024 + 1))), "")
        self.assertEqual(list(self.store.glob("*/*.txt")), [path])

    def test_store_expires_old_files_and_evicts_oldest_across_sessions(self):
        one = self.stored(self.replacement(self.bash()))
        second_event = dict(self.bash(), session_id="another-session")
        two = self.stored(self.replacement(second_event))
        now = time.time()
        os.utime(one, (now - 8 * 86400, now - 8 * 86400))
        os.utime(two, (now - 60, now - 60))
        three = self.stored(self.replacement(self.bash()))
        self.assertFalse(one.exists())
        self.assertTrue(two.exists())
        with mock.patch.object(self.hook, "MAX_STORE", 2 * len(PADDING.encode())):
            four = self.stored(self.replacement(dict(self.bash(), session_id="third-session")))
        self.assertEqual(set(self.store.glob("*/*.txt")), {three, four})
        self.assertEqual(self.hook.MAX_STORE, 256 * 1024 * 1024)

    def test_secret_and_insufficient_reduction_leave_no_stored_output(self):
        synthetic = "".join(("gh", "p_", "z" * 32))
        for original in (PADDING + synthetic, "failure must stay whole\n" * 320):
            self.assertEqual(self.run_hook(self.bash(original)), "")
            self.assertEqual(self.run_hook(self.read(content=original)), "")
        self.assertFalse(self.store.exists())

    def test_unsupported_shapes_and_host_retained_results_pass(self):
        cases = (
            b"{", [], self.bash(isImage=True), self.bash(interrupted=True),
            self.bash(backgroundTaskId="synthetic"), self.bash(persistedOutputPath="/synthetic/output"),
            dict(self.bash(), tool_response={"stdout": PADDING, "stderr": ""}),
            dict(self.bash(), tool_response=PADDING),
            dict(self.bash(), tool_input={"command": "printf sample", "run_in_background": True}),
            dict(self.read(), tool_response={"type": "image", "file": {}}),
            dict(self.read(), tool_response={"type": "text", "file": {"content": PADDING}}),
            dict(self.bash(), tool_name="WebFetch"), dict(self.bash(), hook_event_name="PostToolUseFailure"),
            self.bash("x" * 4096), self.bash("x" * 1024),
        )
        for index, event in enumerate(cases):
            with self.subTest(case=index):
                self.assertEqual(self.run_hook(event), "")
        self.assertFalse(self.state.exists())

    def test_unsafe_store_permission_failure_and_timeout_pass(self):
        outside = self.home / "outside"
        outside.mkdir()
        self.state.mkdir(mode=0o700)
        self.store.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.run_hook(self.bash()), "")
        self.assertEqual(list(outside.iterdir()), [])
        self.store.unlink()

        original = os.open

        def unwritable(path, *args, **kwargs):
            if str(path).endswith("-other.txt"):
                raise PermissionError("synthetic")
            return original(path, *args, **kwargs)

        with mock.patch.object(os, "open", side_effect=unwritable):
            self.assertEqual(self.run_hook(self.bash()), "")
        with mock.patch.object(self.hook, "cut", side_effect=lambda _: signal.raise_signal(signal.SIGALRM)):
            self.assertEqual(self.run_hook(self.bash()), "")
        self.assertEqual(list(self.store.glob("*/*.txt")), [])
        health = json.loads((self.state / self.hook.COUNTERS).read_bytes())
        self.assertEqual(health, {"judged": 3, "cut": 0, "errors": 3, "consecutive_errors": 3,
                                  "last_error": "TimeoutError"})

    def test_session_start_reports_store_cut_and_repeated_errors_once(self):
        flag = "--output-cut-health"
        baseline = self.startup()
        self.assertEqual(self.startup(flag), baseline)
        self.assertEqual(list(self.store.iterdir()), [])
        self.store.rmdir()
        self.store.symlink_to(self.cwd)
        self.assertEqual(self.startup(flag), baseline + self.hook.WARNING.format(error="OSError"))
        self.store.unlink()
        with mock.patch.object(self.hook, "cut", return_value=None):
            self.assertEqual(self.startup(flag), baseline + self.hook.WARNING.format(error="RuntimeError"))
        with mock.patch.object(self.hook, "cut", side_effect=ValueError):
            for _ in range(4):
                self.assertEqual(self.run_hook(self.bash()), "")
            # A healthy sample does not obscure, or reset, a run of failed cuts.
        self.assertEqual(self.startup(flag), baseline)
        with mock.patch.object(self.hook, "cut", side_effect=ValueError):
            self.assertEqual(self.run_hook(self.bash()), "")
        self.assertEqual(self.startup(flag), baseline + self.hook.WARNING.format(error="ValueError"))
        self.replacement(self.bash())
        self.assertEqual(self.startup(flag), baseline)

    def test_purge_removes_outputs_and_counters_even_with_switch_off(self):
        self.replacement(self.bash())
        self.settings({"enabled": False})
        usage = ROOT / "skills/status/scripts/usage.py"
        result = subprocess.run([sys.executable, "-I", str(usage), "purge", "--yes"], env=self.env,
                                cwd=self.cwd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("purge: removed 2 files\n", result.stdout)
        self.assertFalse(self.store.exists())
        self.assertFalse((self.state / self.hook.COUNTERS).exists())
