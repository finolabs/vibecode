"""Output cutting with synthetic Claude Code records and an isolated account."""
import base64
import contextlib
import hashlib
import io
import json
import os
import random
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
        self.assertIn("output.py find --session", header)
        return Path(header.split("Full output: ", 1)[1].split(" | ", 1)[0])

    def test_off_invalid_absent_and_worker_skip_stdin_and_writes(self):
        def silent():
            with mock.patch.object(sys, "stdin") as stdin, contextlib.redirect_stdout(out := io.StringIO()):
                self.assertEqual(self.hook.main(), 0)
                stdin.buffer.read.assert_not_called()
            self.assertEqual(out.getvalue(), "")
            self.assertFalse(self.state.exists())

        for area in (None, {}, {"enabled": False}, {"enabled": "true"}):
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

    def test_unknown_settings_key_keeps_token_saver_on(self):
        self.settings({"enabled": True, "future_choice": False})
        self.assertTrue(self.replacement(self.bash()))

    def test_protected_names_real_paths_and_dynamic_bash_paths(self):
        names = (
            "skills/work/SKILL.md", "references/detail.md", "rules/local.md", "agents/reviewer.md",
            "SKILL.md", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.afk.md", "AGENTS.override.md",
            "GEMINI.md", "copilot-instructions.md", "host.md", "host-template.md", "settings.json", "project-constitution.md",
            "dispatch-brief.md", "notes/context.md", "notes.md", "last-handover.md", "MEMORY.md", "memories/record.md",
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
                        'B=skills/work/SKILL.md; sed -n 1,200p "$B"', 'cat "${UNKNOWN}"', "cat *",
                        'cat "${UNKNOWN:-plain}/ordinary.txt"', "command -p cat skills/work/SKILL.md",
                        "B=skills/work/SKILL.md; B=ordinary.txt cat \"$B\"",
                        "cat < ordinary.txt", "git show HEAD:skills/work/SKILL.md",
                        "python3 handover_state.py read", "python3 review_brief.py", "python3 instructions_write.py",
                        "python3 -I scripts/session_start.py", "python3 -I scripts/precompact.py",
                        "cat a=b", "sh -c 'cat ordinary.txt'"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command=command)), "")
        self.assertFalse(self.store.exists())

    def test_protected_words_outside_reader_operands_allow_cuts(self):
        commands = (
            "python3 -m unittest tests.skills.test_case",
            "rg pattern skills/ agents/ notes/",
            "git diff -- skills/task/SKILL.md", "git log -- notes/old.md",
            "set -o pipefail; rg pattern < notes/sample.md",
            "cat scripts/agents_table.py", 'FILE=ordinary.txt; cat "${FILE}"',
            "printf example # cat skills/work/SKILL.md",
            "printf example <<'END'\ncat notes/example.md | unbalanced ' text\nEND\n",
            """python3 -c 'print("cat skills/work/SKILL.md")'""",
            """awk '{ print "cat skills/work/SKILL.md", $1 }' ordinary.txt""",
        )
        for command in commands:
            with self.subTest(command=command):
                self.replacement(self.bash(command=command))
        result = self.replacement(self.read("scripts/agents_table.py"))
        self.assertIn("Continue reading with offset ", result["file"]["content"])
        for command in ("cat 'ordinary.txt", "printf sample <<END\nunterminated\n", "printf sample |"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command=command)), "")

    def test_bash_reader_directory_changes_use_literal_operands(self):
        demo = self.cwd / "demo"
        demo.mkdir()
        (demo / "new.txt").symlink_to("CLAUDE.md")
        (self.cwd / "old.txt").symlink_to("CLAUDE.md")
        for command in (
            "cd /tmp/demo && git log --stat | head -400",
            'W=/tmp/demo; cd "$W" && sed -n 1,200p src/app.py',
            "cd /tmp/demo && cat build.log",
            'cd "$UNKNOWN" && sed -n 1,200p src/app.py',
            'git -C "$UNKNOWN" show HEAD:src/app.py',
            "cd skills/demo && printf synthetic",
        ):
            with self.subTest(command=command):
                self.replacement(self.bash(command=command))
        for command in (
            "cd skills/demo && cat SKILL.md",
            "cd notes && cat a.txt",
            'W=demo; cd "$W" && cat CLAUDE.md',
            'W=demo; cd "$W" && cat .env',
            'cd "$UNKNOWN" && cat CLAUDE.md',
            "cd demo && cat old.txt",
            "cd demo && cat new.txt",
            "git -C demo show HEAD:old.txt",
            'W=demo; git -C "$W" show HEAD:new.txt',
            'git -C "$UNKNOWN" show HEAD:.env',
        ):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command=command)), "")

    def test_rule_files_of_other_editors_and_prompt_files_stay_whole(self):
        from output_bash import path_flags
        for path in (".cursorrules", "app/.windsurfrules", ".clinerules", ".claude/commands/release.md"):
            self.assertTrue(path_flags(path)[0], path)
        self.assertFalse(path_flags("src/commands/release.py")[0])

    def test_host_prompt_and_workflow_reads_stay_whole(self):
        for folder in (".claude/commands", ".codex/prompts", ".agents/workflows"):
            path = folder + "/release.md"
            for event in (self.read(path), self.bash(command=f"cat {path}")):
                with self.subTest(folder=folder, tool=event["tool_name"]):
                    self.assertFalse(bool(self.run_hook(event)), "instruction output was cut")

    FAILURE_FORMS = {
        "python": ("KeyError: 'user_id'", "ModuleNotFoundError: No module named 'yaml'", "E       KeyError: 'a'",
                   "KeyboardInterrupt", "subprocess.CalledProcessError: returned non-zero exit status 2",
                   "Command 'x' returned non-zero exit status 2.", "AssertionError: 3 != 4"),
        "jvm and node": ("Caused by: java.lang.IllegalStateException: pool closed", "java.lang.NullPointerException",
                         "UnhandledPromiseRejectionWarning: boom", "connect ECONNREFUSED 127.0.0.1:5432",
                         "Error: ETIMEDOUT", "code: 'ERR_MODULE_NOT_FOUND'", "Expected: 3", "Received: 4"),
        "rust and go": ("thread 'main' panicked at src/main.rs:3:5", "error[E0308]: mismatched types",
                        "--- FAIL: TestA (0.00s)", "exit status 1", "panic: runtime error: index out of range"),
        "c and the os": ("undefined reference to `f'", "Segmentation fault (core dumped)", "Abort trap: 6",
                         "Killed", "out of memory", "Illegal instruction", "Bus error: 10", "mkdir: a: File exists",
                         "sed: 1: \"x\": undefined label 'y'", "head: illegal line count -- 0",
                         "write error: Broken pipe", "OSError: [Errno 28] No space left on device"),
        "shells": ("zsh: command not found: foo", "(eval):1: bad substitution", "(eval):1: no matches found: a*",
                   "bash: line 3: x: unbound variable", "usage: sed [-n] script [file]", "a.sh: line 2: [: missing `]'",
                   "zsh:1: can't create temp file"),
        "package managers": ("npm ERR! code ELIFECYCLE", "npm error code ERESOLVE", "ERROR: No matching distribution",
                             "error: could not compile `app`", "found 3 vulnerabilities", "BUILD UNSUCCESSFUL in 3s",
                             "Unsatisfied dependency", "1 unmet peer dependency"),
        "test runners": ("not ok 3 - parses", "\u2717 login spec", "\u2718 login spec", "\u2716 3 problems",
                         "  \u00d7 adds (5 ms)", "\u274c case", "Tests: 1 failed, 4 passed", "FAILED (errors=1)",
                         "Ran 0 tests", "no tests ran in 0.01s"),
        "git and ci": ("CONFLICT (content): Merge conflict in a.py", " ! [rejected] main -> main",
                       "fatal: not a git repository", "error: Your local changes would be overwritten",
                       "Process exited with code 1", "##[error]Process completed with exit code 1.",
                       "Your branch and 'origin/main' have diverged", "The job was canceled", "CrashLoopBackOff",
                       "OOMKilled"),
        "network": ("HTTP 401 Unauthorized", "HTTP/1.1 503 Service Unavailable", "status code: 404",
                    "curl: (7) Failed to connect",
                    "curl: (52) Empty reply from server", "curl: (56) Recv problem", "make: *** [all] Halt",
                    "rsync: link_stat a gone", "ssh: Could not resolve hostname a", "wget: server returned nothing", "Connection reset by peer", "Address already in use",
                    "ssh: connect to host a port 22: Operation timed out", "Network is unreachable"),
        "checkers and logs": ("CRITICAL: no database", "3:1  warning  Unexpected console statement",
                              "SC2086 (info): Double quote to prevent globbing", "WARN deprecated config",
                              "invalid argument", "permission denied", "Operation not permitted",
                              "x is not defined", "Unknown option --x", "duplicate key 'a'", "Ambiguous column"),
    }

    def test_every_failure_form_is_a_failure_line(self):
        for family, lines in self.FAILURE_FORMS.items():
            for line in lines:
                with self.subTest(family=family, line=line):
                    self.assertTrue(self.hook.FAILURE.search(line))
        for line in ("Process exited with code 0", "name: web", "12 files changed", "mirrors: 3", "exit 0", "status code: 200",
                     "4 \u00d7 3 = 12", "terrorist cell count: 3"):
            with self.subTest(line=line):
                self.assertIsNone(self.hook.FAILURE.search(line))
        trace = "Traceback (most recent call last):\n  File \"job.py\", line 3, in run\nKeyError: 'user_id'\n"
        updated = self.hook.cut(self.hook.candidate(self.bash(PADDING + trace + PADDING, command="python3 job.py || true")))
        self.assertIn("KeyError: 'user_id'", updated[0]["stdout"])

    def test_context_lines_are_short_and_the_last_line_and_failures_stay_whole(self):
        failure = "ERROR " + "f" * 400
        lines = ["start " + "a" * 400, *(f"step {n} " + "b" * 300 for n in range(60)), failure, "c" * 300, "verdict: 3 kept"]
        shown = self.hook.edge_summary(lines, {61})
        self.assertIn(f"62: {failure}", shown)
        self.assertIn("64: verdict: 3 kept", shown)
        self.assertTrue(shown[0].startswith("1: start a") and shown[0].endswith(" …"))
        context = [row for row in shown if failure not in row]
        self.assertLessEqual(max(map(len, context)), 162)
        self.assertLessEqual(sum(len(row.encode()) + 1 for row in context), 1024)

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
            ("test", "npm run test", [*filler, "\x1b[31m FAIL  example.test.js\x1b[0m", "plain assertion detail",
                                      failure, "\x1b[31m Test Files  1 failed\x1b[0m",
                                      "\x1b[31m Tests  1 failed, 229 passed\x1b[0m"], "plain assertion detail"),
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
        lines = ["First line", "FaTaL first", *PADDING.splitlines()[:198], "Error: late problem",
                 *PADDING.splitlines()[:200]]
        text = "\n".join(lines) + "\n"
        event = self.read(content=text)
        event["tool_response"]["file"]["extra"] = {"keep": True}
        result = self.replacement(event)
        excerpt = result["file"]["content"]
        head, label, failure, note = excerpt.rsplit("\n", 3)
        head_lines = head.splitlines()
        self.assertEqual(head_lines, lines[:len(head_lines)])
        self.assertGreaterEqual(len(head_lines), 2)
        self.assertEqual(label, "Failure lines below use original file line numbers.")
        self.assertEqual(failure, "Original line 201: Error: late problem")
        self.assertEqual(note, f"Output: {len(text.encode())} bytes, 401 lines. "
                               f"Continue reading with offset {len(head_lines) + 1} and limit.")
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
        self.assertEqual(path.parent.name, "0" * 16 + "-" + hashlib.sha256(b"synthetic-session").hexdigest()[:16])
        self.assertEqual(path.name, "1-other.txt")
        self.assertEqual(path.read_bytes(), original.encode())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        for folder in (path.parent, self.store):
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(self.run_hook(self.bash(command=f"grep pattern '{path}'")), "")
        self.assertEqual(self.run_hook(self.read(str(path))), "")
        self.assertEqual(self.run_hook(self.bash("x" * (8 * 1024 * 1024 + 1))), "")
        self.assertEqual(list(self.store.glob("*/*.txt")), [path])

    def test_store_expires_old_files_and_evicts_oldest_across_sessions(self):
        import output_store
        one = self.stored(self.replacement(self.bash()))
        second_event = dict(self.bash(), session_id="another-session")
        two = self.stored(self.replacement(second_event))
        now = time.time()
        os.utime(one, (now - 86401, now - 86401))
        os.utime(two, (now - 86398, now - 86398))
        three = self.stored(self.replacement(self.bash()))
        self.assertFalse(one.exists())
        self.assertTrue(two.exists())
        self.assertEqual(three.name, "2-other.txt")
        with mock.patch.object(output_store, "STORE_LIMIT", 2 * len(PADDING.encode())):
            four = self.stored(self.replacement(dict(self.bash(), session_id="third-session")))
        self.assertEqual(set(self.store.glob("*/*.txt")), {three, four})
        self.assertEqual(output_store.STORE_LIMIT, 256 * 1024 * 1024)
        os.utime(three, (now - 86401, now - 86401))
        self.startup("--output-cut-health")
        self.assertEqual(list(self.store.glob("*/*.txt")), [four])

    def test_mask_credentials_but_keep_commit_ids_and_integrity_hashes(self):
        known = "".join(("gh", "p_", "z" * 32))
        random_value = "".join(random.Random(120).sample("abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", 40))
        commit = hashlib.sha1(b"synthetic commit").hexdigest()
        digest = hashlib.sha256(b"synthetic digest").hexdigest()
        integrity = "sha512-" + base64.b64encode(hashlib.sha512(b"synthetic package").digest()).decode()
        lead = [f"ERROR known: {known}", f"random value: {random_value}", f"commit {commit}",
                f"IMAGE_DIGEST=sha256:{digest}", f"integrity {integrity}"]
        original = "\n".join([*lead, PADDING])
        result = self.replacement(self.bash(original))
        saved = self.stored(result).read_text()
        self.assertIn("Masked values: 2.", result["stdout"].splitlines()[0])
        self.assertTrue(saved == original.replace(known, "[REDACTED]").replace(random_value, "[REDACTED]"))
        for text in (saved, result["stdout"]):
            self.assertFalse(known in text or random_value in text)
            for value in (commit, digest, integrity):
                self.assertIn(value, text)
        self.assertIn("1: ERROR known: [REDACTED]", result["stdout"])

    def test_random_scan_spares_ordinary_text(self):
        from output_secrets import mask, scan

        values = (
            "/" + "Users/example/Projects/demo/service/handlers.py",
            "d20261215-104044-2797-output-hook-second-pass.log",
            "test_merge_check_accepts_2_reviews_AtHead",
            "https://github.com/example/demo/blob/main/Docs/Guide-To-Setup1",
            "CamelCaseLongFunctionNameForTesting",
            "04A9e21c-889d-34A1-904C-c7E54f10BC81",
            "04A9e21c_889d_34A1_904C_c7E54f10BC81",
            "toolu_" + "".join(random.Random(31).sample("abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", 40)),
            "msg_" + "".join(random.Random(32).sample("abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", 40)),
        )
        ordinary = "\n".join(values)
        self.assertEqual(mask(ordinary, scan(ordinary)), (ordinary, 0))
        payload = random.Random(42).randbytes(48)
        for token in (base64.b64encode(payload), base64.urlsafe_b64encode(payload)):
            source = "Value: " + token.decode()
            self.assertEqual(mask(source, scan(source)), ("Value: [REDACTED]", 1))

    def test_a_session_id_under_a_sensitive_name_masks(self):
        from output_secrets import mask, scan

        value = "local_7f3a9c1e-4b2d-4e8f-a1c6-9d0e5b7f2a34"
        for name, masked in (("SESSION_TOKEN", 1), ("api_token", 1), ("clientSecret", 1), ("DEMO_KEY", 1),
                             ("AUTH_SESSION", 1), ("TOK\u200bEN", 1), ("x" * 300 + "_token", 1),
                             ("SESSION_ID", 0), ("CLAUDE_CODE_HOST_SESSION_ID", 0), ("title", 0)):
            for text in (f"{name}={value}", f'{{"{name}": "{value}"}}', f"\x1b[1m{name}\x1b[0m: '{value}'"):
                with self.subTest(text=text[:40]):
                    result, count = mask(text, scan(text))
                    self.assertEqual((count, value in result), (masked, not masked))

    def test_session_ids_stay_readable_but_other_session_values_mask(self):
        from output_secrets import mask, scan

        ids = ("local_7f3a9c1e-4b2d-4e8f-a1c6-9d0e5b7f2a34",
               "local_0c9e1f7a-6d3b-4a5e-8f2c-1b7d4e9a0c63")
        for session_id in ids:
            for text in (f"Session {session_id} started", f'{{"sessionId": "{session_id}"}}'):
                self.assertEqual(mask(text, scan(text)), (text, 0))
        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        random_value = "".join(random.Random(120).sample(alphabet, 40))
        for value in (random_value, "local_" + random_value):
            text = f'{{"sessionId": "{value}"}}'
            masked, count = mask(text, scan(text))
            self.assertEqual(count, 1)
            self.assertNotIn(value, masked)
            self.assertIn("[REDACTED]", masked)

    # Shown as nothing: two of category Cf, then the ones outside it.
    FORMAT = "\u200b\u2060"
    INVISIBLE = "\u034f\u115f\u1160\u3164\uffa0\u17b4\u17b5\u180b\ufe00\ufe0f\U000e0100\U000e01ef"

    def assert_split_tokens_masked(self, characters):
        from output_secrets import mask, scan

        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        tokens = {"random": "".join(random.Random(120).sample(alphabet, 40)),
                  "known": "".join(("gh", "p_", "z" * 37))}
        for char in characters:
            for kind, token in tokens.items():
                for lead in ("", "\x1b[31mred\x1b[0m "):
                    with self.subTest(char=ascii(char), kind=kind, ansi=bool(lead)):
                        head, tail = lead + f"caf\u00e9{char} Value: ", f" {char}end\n"
                        # A split every five characters leaves no part that either check knows.
                        text = head + char.join(token[i:i + 5] for i in range(0, 40, 5)) + tail
                        try:
                            masked = mask(text, scan(text))
                        except ValueError as error:
                            self.fail(f"scan refused: {error}")
                        self.assertTrue(masked == (head + "[REDACTED]" + tail, 1), "content suppressed")

    def test_tokens_split_by_format_characters_are_masked_at_their_offsets(self):
        self.assert_split_tokens_masked(self.FORMAT)

    def test_tokens_split_by_other_invisible_characters_are_masked_at_their_offsets(self):
        self.assert_split_tokens_masked(self.INVISIBLE)

    def test_a_token_split_by_a_format_character_is_masked_in_stored_output(self):
        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        token = "".join(random.Random(121).sample(alphabet, 40))
        split = token[:20] + "\u200b" + token[20:]
        original = "Value: " + split + "\n" + PADDING
        output = self.run_hook(self.bash(original))
        self.assertTrue(output, "the output was not cut")
        saved = self.stored(json.loads(output)["hookSpecificOutput"]["updatedToolOutput"]).read_text()
        self.assertTrue(saved == original.replace(split, "[REDACTED]"), "content suppressed")

    def test_ordinary_text_with_invisible_characters_stays_as_it_is(self):
        from output_secrets import mask, scan

        text = ("\ufeffTeam \U0001f469\u200d\U0001f4bb and \u2764\ufe0f, keys 1\ufe0f\u20e3 2\ufe0f\u20e3 3\ufe0f\u20e3\n"
                "soft\u00adhyphen\u00adated words, test_merge_\u200baccepts_2_\u200breviews_AtHead\n"
                "src/\u200bservice/\u200bhandlers2.py \u3164 \u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645\n")
        self.assertTrue(mask(text, scan(text)) == (text, 0))

    def test_an_invisible_character_never_unmasks_what_is_masked_without_it(self):
        from output_secrets import mask, scan

        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        token = "".join(random.Random(122).sample(alphabet, 40))
        text = token + "\ufe0f" + "ordinarylowercaseword" * 6
        self.assertFalse(token in mask(text, scan(text))[0], "content suppressed")
        many = ("".join(("gh", "p_", "z" * 32)) + "\n") * 600 + "\u2764\ufe0f"
        self.assertEqual(mask(many, scan(many))[1], 600)

    def test_failure_lines_over_three_quarters_pass_even_when_masked_shorter(self):
        known = "".join(("gh", "p_", "z" * 32))
        failure = f"Error: value {known}\n"
        original = failure * 100 + "plain row\n" * 150
        self.assertGreater(len(failure.encode()) * 100 * 4, len(original.encode()) * 3)
        self.assertEqual(self.run_hook(self.bash(original)), "")
        self.assertEqual(self.run_hook(self.read(content=original)), "")
        self.assertFalse(self.store.exists())

    def test_unsupported_control_is_a_pass_without_an_error(self):
        for original in (PADDING + chr(0x9b) + "31m", PADDING + "\x1b!\x1b[31mred"):
            self.assertEqual(self.run_hook(self.bash(original)), "")
            self.assertEqual(self.run_hook(self.read(content=original)), "")
        self.assertFalse(self.store.exists())
        counts = json.loads((self.state / self.hook.COUNTERS).read_bytes())
        self.assertEqual(counts, {"judged": 4, "cut": 0, "errors": 0, "consecutive_errors": 0,
                                  "last_error": ""})

    def test_credential_commands_files_and_scan_refusals_never_store(self):
        for command in ("printenv", "env", "export -p", "gh auth token", "security find-generic-password",
                        "git credential fill", "op read demo", "aws secretsmanager get-secret-value",
                        "cat .env.local", "rg value .aws/credentials", "cat certs/private.pem"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command=command)), "")
        for path in (".env", ".env.local", ".aws/credentials", "certs/private.pem"):
            with self.subTest(path=path):
                self.assertEqual(self.run_hook(self.read(path)), "")
        for original in ("failure must stay whole\n" * 320, PADDING + "\x1b(",
                         ("".join(("gh", "p_", "z" * 32)) + "\n") * 1000):
            self.assertEqual(self.run_hook(self.bash(original)), "")
            self.assertEqual(self.run_hook(self.read(content=original)), "")
        self.assertFalse(self.store.exists())

    def test_worker_uses_only_private_wrapper_folder(self):
        run = self.cwd / ("fnl-run-" + "1" * 16)
        run.mkdir(mode=0o700)
        env = {"PATH": os.defpath, "FNL_RUN_ROLE": "worker", "FNL_DISPATCH_ID": "d20261215-100956-0000",
               "TMPDIR": str(run)}
        with mock.patch.dict(os.environ, env, clear=True):
            result = self.replacement(self.bash("needle\n" + PADDING))
            record = self.stored(result)
            self.assertEqual(record.parent.parent, run / "output")
            self.assertTrue((run / "output" / self.hook.COUNTERS).exists())
            proc = subprocess.run([sys.executable, "-I", str(SCRIPTS / "output.py"),
                                   "find", "needle", "--session", "synthetic-session"], env=env, cwd=self.cwd,
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(":1: needle", proc.stdout)
            before = sorted(p.relative_to(run) for p in run.rglob("*"))
            run.chmod(0o755)
            self.assertEqual(self.run_hook(self.bash()), "")
            run.chmod(0o700)
            wrong = run.with_name("fnl-run-unverified")
            wrong.mkdir(mode=0o700)
            with mock.patch.dict(os.environ, {"TMPDIR": str(wrong)}):
                self.assertEqual(self.run_hook(self.bash()), "")
                self.assertEqual(list(wrong.iterdir()), [])
            real_fstat, run_info = os.fstat, run.stat()

            def other_owner(fd):
                info = real_fstat(fd)
                if os.path.samestat(run_info, info):
                    fields = list(info)
                    fields[4] = os.getuid() + 1
                    return os.stat_result(fields)
                return info

            with mock.patch.object(os, "fstat", side_effect=other_owner):
                self.assertEqual(self.run_hook(self.bash()), "")
            self.assertEqual(sorted(p.relative_to(run) for p in run.rglob("*")), before)
        self.assertFalse(self.state.exists())

    def test_time_machine_attempt_once_even_on_failure(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired("tmutil", 0.1)) as run:
            self.replacement(self.bash())
            self.replacement(self.bash())
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["/usr/bin/tmutil", "addexclusion", str(self.store)])
        self.assertEqual(set(run.call_args.kwargs["env"]), set())
        self.assertLessEqual(run.call_args.kwargs["timeout"], 0.25)

    def test_results_of_code_mode_calls_stay_whole_and_unstored(self):
        for record in (self.bash(), self.read()):
            for prefix in ("repl_", "toolu_cc_"):
                with self.subTest(tool=record["tool_name"], prefix=prefix):
                    self.assertEqual(self.run_hook({**record, "tool_use_id": prefix + "synthetic"}), "")
                    self.assertFalse(self.store.exists())
        for record in (self.bash(), self.read()):
            with self.subTest(tool=record["tool_name"], prefix="toolu_01"):
                self.assertTrue(self.replacement({**record, "tool_use_id": "toolu_01synthetic"}))

    def test_unsupported_shapes_and_host_retained_results_pass(self):
        cases = (
            b"{", [], self.bash(isImage=True), self.bash(interrupted=True),
            self.bash(backgroundTaskId="synthetic"), self.bash(persistedOutputPath="/synthetic/output"),
            self.bash(persistedOutputSize=42000),
            self.bash(persistedOutputPath="synthetic/output", persistedOutputSize=42000),
            self.bash(persistedOutputPath="/synthetic/output\n", persistedOutputSize=42000),
            self.bash(persistedOutputPath="/synthetic/output\x85", persistedOutputSize=42000),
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

    def test_host_retained_bash_keeps_late_failure_without_storing(self):
        from output_store import savings_totals

        path = self.cwd / "host output.txt"
        added = 0
        for detail in ("", " detail" * 320):
            with self.subTest(detail_length=len(detail)):
                failure = "Error: late problem" + detail
                prefix = "café row.\n" * 2000 + failure + "\n" + PADDING
                prefix = prefix[:30000]
                event = self.bash(prefix, noOutputExpected=False, persistedOutputPath=str(path),
                                  persistedOutputSize=42000)
                result = self.replacement(event)
                summary = result["stdout"]
                self.assertEqual(prefix.index(failure), 20000)
                self.assertIn(f"2001: {failure}\n", summary + "\n")
                self.assertEqual(summary.splitlines()[0], f"Output: 42000 bytes. Checked the first 30,000 "
                                                          f"characters. Read this file for the rest: {path}")
                self.assertEqual(result, {"stdout": summary, "stderr": "", "interrupted": False,
                                          "isImage": False, "noOutputExpected": False})
                added += max(0, len(summary.encode()) - 2048)
                self.assertEqual(savings_totals("synthetic-session"), ((0, 0, added), (0, 0, added)))
                self.assertFalse(self.store.exists())

    def test_host_retained_bash_keeps_host_preview_for_protected_commands(self):
        fields = {"persistedOutputPath": "/synthetic/output", "persistedOutputSize": 42000}
        for command in ("cat AGENTS.md", "cat .env.local", "printenv"):
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(self.bash(command=command, **fields)), "")
        self.assertTrue(self.run_hook(self.bash(command="cat ordinary.txt", **fields)))
        self.assertFalse(self.store.exists())

    def test_webfetch_keeps_page_headings_and_failure_and_preserves_metadata(self):
        content = "# Overview\nFirst paragraph.\n" + PADDING + "## Later heading\nFailure marker.\n"
        response = {"bytes": len(content.encode()), "code": 200, "codeText": "OK",
                    "result": content, "durationMs": 50, "url": "https://example.test/page"}
        event = dict(self.bash(), tool_name="WebFetch", tool_input={"url": response["url"]}, tool_response=response)
        result = self.replacement(event)
        summary = result["result"]
        self.assertEqual(result, dict(response, result=summary))
        self.assertIn("1: # Overview", summary)
        self.assertIn("2: First paragraph.", summary)
        self.assertIn("323: ## Later heading", summary)
        self.assertIn("324: Failure marker.", summary)
        self.assertEqual(self.stored({"stdout": summary}).name, "1-page.txt")
        self.assertEqual(self.run_hook(dict(event, tool_response=dict(response, result=[]))), "")

    def test_mcp_cuts_text_and_json_and_exempts_protected_or_mixed_results(self):
        content = "\n".join(["[", *(json.dumps("synthetic item") + "," for _ in range(400)), '"Failure marker"', "]"])
        response = [{"type": "text", "text": content[:2], "annotations": {"priority": 0.8}},
                    {"type": "text", "text": content[2:]}]
        event = dict(self.bash(), tool_name="mcp__demo-notes__search", tool_input={}, tool_response=response)
        result = self.replacement(event)
        summary = result[0]["text"]
        self.assertEqual(result, [dict(response[0], text=summary), dict(response[1], text="")])
        self.assertIn("Array length: 401, element types: string", summary)
        self.assertIn('402: "Failure marker"', summary)
        self.assertEqual(self.stored({"stdout": summary}).read_text(), content)
        plain = self.replacement(dict(event, tool_response=[{"type": "text", "text": PADDING}]))
        self.assertEqual(self.stored({"stdout": plain[0]["text"]}).name, "2-other.txt")
        for part in ({"type": "image", "data": "sample"}, {"type": "file"}, {"type": "unknown"}, {"type": "text"}):
            self.assertEqual(self.run_hook(dict(event, tool_response=[*response, part])), "")
        self.settings({"enabled": True, "protected_servers": ["demo-notes"]})
        self.assertEqual(self.run_hook(event), "")
        self.replacement(dict(event, tool_name="mcp__demo-notes-other__search"))

    def test_cut_and_expiry_skip_unknown_store_entries(self):
        first = self.stored(self.replacement(self.bash()))
        os.utime(first, (1, 1))
        stray_file = self.store / "keep.txt"
        stray_file.write_text("unrelated")
        stray_folder = first.parent / "keep"
        stray_folder.mkdir()

        # Cutting without a full inventory used to leave the whole result and skip retention.
        updated = self.run_hook(self.bash())
        self.assertTrue(bool(updated), "unknown entry prevented cutting")
        current = self.stored(json.loads(updated)["hookSpecificOutput"]["updatedToolOutput"])
        self.assertEqual(current.name, "2-other.txt")
        self.assertTrue(current.is_file())
        self.assertFalse(first.exists())
        self.assertEqual(stray_file.read_text(), "unrelated")
        self.assertTrue(stray_folder.is_dir())

        from output_store import compact_outputs
        self.assertIn("#2 other", compact_outputs(self.cwd, "synthetic-session", 4096))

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
        with mock.patch.object(self.hook, "cut", side_effect=lambda *_, **__: signal.raise_signal(signal.SIGALRM)):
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
        self.assertEqual(self.run_hook(self.bash("Error: keep this line\n" * 320)), "")
        self.assertEqual(self.startup(flag), baseline)
        self.replacement(self.bash())
        self.assertEqual(self.startup(flag), baseline)

    def test_purge_removes_outputs_and_counters_even_with_switch_off(self):
        from output_store import SAVINGS

        self.replacement(self.bash())
        self.settings({"enabled": False})
        usage = ROOT / "skills/status/scripts/usage.py"
        result = subprocess.run([sys.executable, "-I", str(usage), "purge", "--yes"], env=self.env,
                                cwd=self.cwd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("purge: removed 3 files\n", result.stdout)
        self.assertFalse(self.store.exists())
        self.assertFalse((self.state / self.hook.COUNTERS).exists())
        self.assertFalse((self.state / SAVINGS).exists())

    def test_byte_counts_for_one_cut_and_one_stored_show(self):
        from output_store import DAY_SECONDS, SAVINGS

        original = "café\n" * 900
        replacement = self.replacement(self.bash(original))
        stored = self.stored(replacement)
        header, excerpt = replacement["stdout"].split("\n", 1)
        self.assertEqual(excerpt, "1: café (repeated 900 times)")
        with stored.open("rb") as stdin:
            result = subprocess.run([sys.executable, "-I", str(SCRIPTS / "output.py"),
                                     "show", "--lines", "1-1"], env=self.env, cwd=self.cwd,
                                    stdin=stdin, capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"caf\xc3\xa9\n", b""))
        kept = 900 * 6 - len("1: café (repeated 900 times)".encode())
        added = len(header.encode()) + 1
        counters = self.state / SAVINGS
        self.assertEqual(stat.S_IMODE(counters.stat().st_mode), 0o600)
        sid = hashlib.sha256(b"synthetic-session").hexdigest()[:16]
        self.assertEqual(json.loads(counters.read_bytes()),
                         {str(int(time.time()) // DAY_SECONDS): {sid: [kept, 6, added]}})
        net = 900 * 6 - len(replacement["stdout"].encode()) - 6
        status = ROOT / "skills/status/scripts/status_report.py"
        report = subprocess.run([sys.executable, "-I", str(status), "--session", "synthetic-session"],
                                env=self.env, cwd=self.cwd, capture_output=True, text=True)
        self.assertEqual(report.returncode, 0, report.stderr)
        values = f"{kept} kept out, 6 reopened, {added} added, {net} net."
        self.assertEqual(json.loads(report.stdout)["output_saving"],
                         f"Token saver (bytes)\nThis session: {values}\nLast 7 days: {values}")

    def test_damaged_counters_do_not_stop_the_hook(self):
        from output_store import SAVINGS

        self.state.mkdir(mode=0o700)
        for name in (self.hook.COUNTERS, SAVINGS):
            path = self.state / name
            path.write_text("{")
            path.chmod(0o600)
        self.replacement(self.bash())
        self.assertEqual(len(list(self.store.glob("*/*.txt"))), 1)
        self.assertTrue(json.loads((self.state / SAVINGS).read_bytes()))
