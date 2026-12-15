"""Codex output cutting with synthetic input and private temporary stores."""
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from tests.data_root_fixture import account

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import output
import output_codex as codex
import output_store as store
from run_name_gate import tokens


class CodexOutputTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        home = account(self, self.base / "home")
        self.root = home / ".finolabs/vibecode"
        self.root.mkdir(parents=True)
        self.tmp = self.base / "tmp"
        self.tmp.mkdir(mode=0o700)
        self.env = {"PATH": os.defpath, "HOME": str(home), "ZDOTDIR": str(home), "TMPDIR": str(self.tmp)}
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.settings = self.root / "settings.json"
        self.configure({"enabled": True})
        shell = mock.patch.object(codex, "login_shell", return_value="zsh")
        self.shell = shell.start()
        self.addCleanup(shell.stop)

    def configure(self, area):
        data = {"schema": 1, "converted": "2026-12-15"}
        if area is not None:
            data["output_cut"] = area
        self.settings.write_text(json.dumps(data))
        self.settings.chmod(0o600)

    def event(self, command):
        return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "cwd": str(self.base), "session_id": "synthetic-session"}

    def invoke(self, event):
        data = json.dumps(event).encode()
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), contextlib.redirect_stdout(out := io.StringIO()):
            self.assertEqual(codex.hook(), 0)
        return out.getvalue()

    def rewrite(self, command):
        raw = self.invoke(self.event(command))
        self.assertTrue(raw, command)
        answer = json.loads(raw)["hookSpecificOutput"]
        self.assertEqual((answer["hookEventName"], answer["permissionDecision"]), ("PreToolUse", "allow"))
        return answer["updatedInput"]["command"]

    def test_accepted_and_refused_shell_grammar(self):
        accepted = (
            "ls", "ls -l", "  ls\t -a ", "git log --oneline", "git diff -- file", "cat plain.txt",
            "cat 'two words'", 'cat "two words"', "cat tw'o wor'ds", "cat ''", 'cat "single\'quote"',
            "ls&&cat plain.txt", "ls || cat plain.txt", "ls ; cat plain.txt",
            "ls;git log", "ls || cat plain.txt && uname", "cd sub && cat plain.txt", "cd 'two words'; ls",
            "export FLAG=yes; ls", "set -u; ls", "ls;", "ls; ", "'ls' -l", "./ls --mode=detail",
            'sh -c "exit 3"', "true && /usr/bin/false || ls", "export TEST=value; cd sub; ls",
        )
        refused = (
            "", "ls > file", "cat < file", "ls 2>&1", "ls |& cat", "ls|cat", "ls | cat | wc -l",
            "ls|cat;git log", "cat $(ls)", "cat `ls`", 'cat "$file"',
            "cat '$file'", "cat *.txt", "cat [xy]", "cat file?", "cat ~/file", "cat ^file", "cat =ls", "(ls)",
            "cat << END\ntext\nEND", "ls # comment", "ls&", "ls\ncat", "ls\rcat", "cat 'odd", 'cat "odd',
            "cat 'pipe|word'", 'cat "semi;colon"', "cat two\\ words", "X=foo cat plain.txt", "ls &&", "ls ||",
            "ls |", "ls;;cat", "ls ; | cat", ";ls", "if ls; then cat; fi", "for x in y; do ls; done",
            "noglob ls", "repeat 2 ls", "%1", "cd sub; true", "printf word | read name", "source script; ls",
            "sh -c 'cat notes.txt'", "printenv", "ls && printenv", "cat AGENTS.md", "git show HEAD:CLAUDE.md",
            "python3 output.py find phrase", "cat .env.example", "cat .env.example; ls",
            f"grep example {self.tmp / store.TEMP_PARENT / 'output' / 'record.log'}",
        )
        for command in accepted:
            with self.subTest(command=command):
                updated = self.rewrite(command)
                self.assertTrue(updated.startswith("set -o pipefail; "))
                body = updated.removeprefix("set -o pipefail; ")
                cutter = re.escape(f" | {sys.executable} -I {SCRIPTS / 'output_codex.py'} --cut ")
                original, count = re.subn(cutter + r"[a-z-]+ synthetic-session", "", body)
                self.assertEqual(count, 1)
                self.assertEqual(original, command)
                parsed = tokens(body)
                cutters = [i for i, (kind, value) in enumerate(parsed) if kind == "word" and value.raw == "--cut"]
                self.assertEqual(len(cutters), count)
                self.assertTrue(all(parsed[i - 4] == ("op", "|") for i in cutters))
        for command in refused:
            with self.subTest(command=command):
                self.assertEqual(self.invoke(self.event(command)), "")

    def test_a_shell_that_may_not_know_pipefail_is_left_alone(self):
        for name, answers in (("bash", True), ("sh", False), ("dash", False), ("fish", False), ("", False)):
            self.shell.return_value = name
            with self.subTest(shell=name):
                self.assertEqual(bool(self.invoke(self.event("ls"))), answers)

    def test_the_last_command_has_only_its_kind_word(self):
        for command, kind in (("cd sub && python3 -m unittest suite", "test"), ("ls || git diff -- file", "diff"),
                              ("python3 -m unittest suite; export FLAG=on; git log", "git-log")):
            updated = self.rewrite(command)
            self.assertEqual(re.findall(r"--cut ([a-z-]+) synthetic-session", updated), [kind])
        for checker in ("npx eslint src", "npm run lint", "ruff check .", "shellcheck a.sh", "go vet ./...",
                        "pnpm run typecheck", "cargo fmt --check", "make verify", "diff -u left.txt right.txt",
                        "cmp a b", "git diff --exit-code", "git diff --no-index a b", "kubectl diff -f a.yaml",
                        "/opt/homebrew/bin/kubectl diff -f a.yaml", "/usr/local/bin/helm diff upgrade a b",
                        "terraform plan -detailed-exitcode"):
            with self.subTest(checker=checker):
                self.assertEqual(self.invoke(self.event(checker)), "")
        self.assertTrue(self.invoke(self.event("cat alias.txt")))
        (self.base / "alias.txt").symlink_to(self.base / "AGENTS.md")
        self.assertEqual(self.invoke(self.event("cat alias.txt")), "")

    def test_exit_status_cwd_and_stderr_in_bash_and_zsh(self):
        (self.base / "sub").mkdir()
        for shell in ("/bin/bash", "/bin/zsh"):
            if not Path(shell).exists():
                continue
            for command, code, rewritten in (
                ("false", 1, False), ("/usr/bin/false", 1, True), ('sh -c "exit 3"', 3, True),
                ("/usr/bin/false && /bin/echo skipped", 1, True),
                ("/usr/bin/false | cat", 0, False), ("/bin/echo okay | /usr/bin/false", 1, False),
                ("cd sub && /bin/pwd", 0, True), ("cat absent.txt", 1, True),
            ):
                with self.subTest(shell=shell, command=command):
                    def run(line):
                        return subprocess.run([shell, "-c", line], cwd=self.base, env=self.env,
                                              capture_output=True, timeout=5, check=False)

                    baseline = run(command)
                    actual = run(self.rewrite(command) if rewritten else command)
                    self.assertEqual((baseline.returncode, actual.returncode), (code, code))
                    self.assertEqual((actual.stdout, actual.stderr), (baseline.stdout, baseline.stderr))
                    if command.startswith("cd "):
                        self.assertEqual(actual.stdout, os.fsencode(self.base / "sub") + b"\n")

    def test_an_earlier_command_still_sets_up_the_last_one(self):
        (self.base / "sub").mkdir()
        updated = self.rewrite("pick && /bin/pwd")
        self.assertTrue(updated.startswith("set -o pipefail; pick && /bin/pwd | "), updated)
        for shell in ("/bin/bash", "/bin/zsh"):
            if not Path(shell).exists():
                continue
            with self.subTest(shell=shell):
                done = subprocess.run([shell, "-c", "pick() { cd sub; }; " + updated], cwd=self.base, env=self.env,
                                      capture_output=True, timeout=5, check=False)
                self.assertEqual((done.returncode, done.stdout), (0, os.fsencode(self.base / "sub") + b"\n"))
        self.assertTrue(self.rewrite("shopt -s nullglob && ls").startswith("set -o pipefail; shopt -s nullglob && ls | "))
        self.assertEqual(self.invoke(self.event("ls && export A=1")), "")

    def test_settings_absent_off_and_kill_switch(self):
        event = self.event("cat ordinary.txt")
        for area in (None, {}, {"enabled": False}):
            self.configure(area)
            self.assertEqual(self.invoke(event), "")
        self.settings.unlink()
        self.assertEqual(self.invoke(event), "")
        self.configure({"enabled": True})
        with mock.patch.dict(os.environ, {"FNL_OUTPUT_CUT": "off"}):
            self.assertEqual(self.invoke(event), "")
        self.assertFalse((self.root / "state").exists())

    def streamed(self, data, render, **kwargs):
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as target:
            source.write(data)
            source.seek(0)
            codex.stream(source.fileno(), target.fileno(), render, **kwargs)
            target.seek(0)
            return target.read()

    def payload(self):
        row = b"synthetic row with a regular label\n"
        return row * 1500 + b"FAIL: synthetic midpoint\n" + row * 1500

    def test_large_stream_is_saved_and_reopened_in_either_store(self):
        data = self.payload()
        for temporary in (False, True):
            fault = (mock.patch.object(store.dr, "data_folder", side_effect=PermissionError(errno.EACCES, "synthetic"))
                     if temporary else contextlib.nullcontext())
            with self.subTest(temporary=temporary), fault:
                short = self.streamed(data, lambda raw: codex.excerpt(raw, "other", "synthetic-session"))
                self.assertLess(len(short), 4096)
                self.assertIn(b"FAIL: synthetic midpoint", short)
                record = Path(short.split(b"Full output: ", 1)[1].split(b" | ", 1)[0].decode())
                expected = self.tmp / store.TEMP_PARENT if temporary else self.root / "state"
                self.assertEqual(record.parents[2], expected)
                self.assertEqual(record.read_bytes(), data)
                self.assertEqual(stat.S_IMODE(record.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(record.parent.stat().st_mode), 0o700)
                listed = store.compact_outputs(Path.cwd(), "synthetic-session", 1000)
                self.assertIn(f"Stored outputs: #1 other {len(data)} B", listed)
                with record.open("rb") as stream, tempfile.TemporaryFile() as target, \
                        mock.patch.object(sys, "stdin", SimpleNamespace(buffer=stream)), \
                        mock.patch.object(sys, "stdout", SimpleNamespace(buffer=target)):
                    self.assertEqual(output.main(["show", "--lines", "1-3001", "--full"]), 0)
                    target.seek(0)
                    self.assertEqual(target.read(), data)
        import session_start

        expired = time.time() - store.MAX_AGE - 60
        os.utime(record, (expired, expired))
        with mock.patch.object(session_start, "state_block", return_value=""), \
                mock.patch.object(session_start, "startup_event", return_value={}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(session_start.main(), 0)
        self.assertFalse(record.exists())

    def test_output_that_names_places_stays_whole(self):
        filler = b"12:30:45 synthetic line\n" * 300
        render = lambda raw: codex.excerpt(raw, "other", "synthetic-session")
        for log in (filler, b"2026-12-15T10:00:01 INFO started\n" * 300, b"localhost:3000 up\n" * 300):
            self.assertLess(len(self.streamed(log, render)), 4096)
        for place in (b"src/a.py:3:1: F401 unused\n", b"  --> src/a.py:3:1\n", b"a.txt:7: trailing whitespace.\n",
                      b"Makefile:3: *** missing separator.\n", b"src/Dockerfile:2 DL3006\n", b"README:3: dead link\n",
                      b"In a.sh line 3:\n"):
            with self.subTest(place=place):
                self.assertEqual(self.streamed(filler + place + filler, render), filler + place + filler)

    def test_stream_passthrough_for_errors_size_deadline_and_closed_pipe(self):
        data = self.payload()
        render = mock.Mock(side_effect=OSError("synthetic failure"))
        self.assertEqual(self.streamed(data, render), data)
        render.assert_called_once()
        render.reset_mock()
        clock = mock.Mock(side_effect=[0, 0, 5])
        self.assertEqual(self.streamed(data, render, clock=clock), data)
        render.assert_not_called()
        clock = mock.Mock(side_effect=[0, 0, 0, 0, 4.9, 5])
        self.assertEqual(self.streamed(data, lambda _: b"cut", clock=clock), data)
        self.assertEqual(self.streamed(b"binary\x00\xff", render), b"binary\x00\xff")
        self.assertEqual(self.streamed(b"x" * (store.MAX_BYTES + 1), render), b"x" * (store.MAX_BYTES + 1))
        render.assert_not_called()
        binary = b"\x00" + data
        self.assertEqual(self.streamed(binary, lambda raw: codex.excerpt(raw, "other", "synthetic-session")), binary)
        with mock.patch.object(store.dr, "data_folder", side_effect=PermissionError(errno.EACCES, "synthetic")):
            (self.tmp / store.TEMP_PARENT).symlink_to(self.base, target_is_directory=True)
            self.assertEqual(self.streamed(data, lambda raw: codex.excerpt(raw, "other", "synthetic-session")), data)
        with tempfile.TemporaryFile() as source:
            source.write(b"small")
            source.seek(0)
            read, write = os.pipe()
            os.close(read)
            try:
                codex.stream(source.fileno(), write, render)
            finally:
                os.close(write)
