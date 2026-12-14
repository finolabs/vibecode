import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.data_root_fixture import account

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import delegate_env  # noqa: E402
import log_scan  # noqa: E402
import run_name_gate  # noqa: E402
from run_names import run_label, run_slug  # noqa: E402

LEDGER = ROOT / "skills/delegate/scripts/ledger.py"
IDENT = "d20261207-101500-a1b2"
OTHER = "d20261207-101500-ffff"
FORMAT = "<runner>: <project> <scope> <activity>"


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text()


class RunNamesTest(unittest.TestCase):
    def test_shared_hook_launcher_uses_the_run_name_interpreter_order(self):
        launcher = read("scripts", "launch_hook.sh")
        self.assertIn("for python in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3", launcher)
        self.assertIn('/Library/Developer/CommandLineTools/usr/bin/python3', launcher)
        self.assertNotIn("$PATH", launcher)
        self.assertNotIn("/usr/bin/env", launcher)

    def test_titles_defines_the_run_name_and_its_enforcer(self):
        text = " ".join(read("skills", "tidy", "SKILL.md").split())
        self.assertIn("**Background runs and agents.**", text)
        self.assertIn(FORMAT, text)
        self.assertIn("On Claude Code the run-name gate checks a dispatch's description and log name, "
                      "`delegate_env.py` refuses a different `-n` for a covered `claude -p` run, and everything "
                      "else stays agent judgment, advisory.", text)
        self.assertNotIn("no hook renames a tool call", text)
        self.assertIn("never copied from an issue or pull request title", text)

    def test_dispatching_skills_point_to_it(self):
        for skill in ("delegate", "handoff", "review-gate"):
            text = read("skills", skill, "SKILL.md")
            self.assertIn('`tidy` "Titles"', text, skill)

    def test_titles_start_with_one_emoji_from_the_fixed_set(self):
        skill = (ROOT / "skills/tidy/SKILL.md").read_text()
        table = (ROOT / "skills/tidy/references/titles.md").read_text()
        self.assertIn("`<emoji> <project> <scope>: <activity>`", skill)
        emojis = [line.split("|")[1].strip() for line in table.split("## Emoji", 1)[1].splitlines()
                  if line.startswith("| ") and not line.startswith(("| Emoji", "| ---"))]
        self.assertEqual(len(emojis), len(set(emojis)))
        self.assertEqual(len(emojis), 25)
        for example in ("`🐛 billing-api: fix webhook retries`", "`🔍 docs-site: review PR 12`"):
            self.assertIn(example, skill)
            self.assertIn(example[1], emojis)
        self.assertIn("a slug is ASCII only", table)



def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                          check=True, capture_output=True, text=True).stdout.strip()


class LedgerStartDetailsTest(unittest.TestCase):
    START = ["start", "--project", "demo", "--task", "PR 7 code review", "--kind", "implement", "--grade", "medium",
             "--agent", "codex", "--model", "m1", "--budget", "40", "--level", "2"]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = pathlib.Path(folder.name).resolve()
        self.home = account(self, self.base / "home")
        self.data = self.home / ".finolabs/vibecode"
        self.data.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                    "FNL_WORKTREE_CLEAN": "manual"}
        self.main = self.base / "repo"
        self.main.mkdir()
        git(self.main, "init", "-q")
        git(self.main, "commit", "-q", "--allow-empty", "-m", "seed")
        self.linked = self.base / "linked"
        git(self.main, "worktree", "add", "-q", "-b", "side", str(self.linked))

    def start(self, *extra, cwd=None, checkout=None):
        args = [*self.START, "--checkout", str(checkout or self.linked), *extra]
        result = subprocess.run([sys.executable, "-I", str(LEDGER), *args], capture_output=True, text=True,
                                env=self.env, cwd=cwd or self.linked)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def records(self):
        return [json.loads(line) for line in (self.data / "ledger.jsonl").read_text().splitlines()]

    def test_default_stdout_is_the_id_alone_and_stderr_keeps_the_label(self):
        result = self.start()
        self.assertRegex(result.stdout, r"^d[0-9]{8}-[0-9]{6}-[0-9a-f]{4}\n$")
        self.assertIn("label: codex: demo PR 7 code review", result.stderr)

    def test_details_print_label_slug_and_main_checkout_log_stem(self):
        result = self.start("--details")
        ident, label, slug, log = result.stdout.splitlines()
        self.assertEqual(label, "label: codex: demo PR 7 code review")
        self.assertEqual(slug, "slug: pr-7-code-review")
        stem = self.main.resolve() / ".finolabs/logs" / f"{ident}-pr-7-code-review"
        self.assertEqual(log, f"log: {stem}")
        self.assertIn("label: ", result.stderr)
        record = self.records()[-1]
        self.assertEqual((record["slug"], record["log"]), ("pr-7-code-review", False))
        self.assertNotIn(str(self.base), json.dumps(record))
        # The printed id is the id every caller reads: finish closes it.
        done = subprocess.run([sys.executable, "-I", str(LEDGER), "finish", ident, "--outcome", "error"],
                              capture_output=True, text=True, env=self.env, cwd=self.linked)
        self.assertEqual(done.returncode, 0, done.stderr)
        # Scanner round trip: the stem is a folder the finish scan accepts from the linked worktree.
        cwd = os.getcwd()
        os.chdir(self.linked)
        self.addCleanup(os.chdir, cwd)
        for suffix in (".json", ".log"):
            self.assertEqual(log_scan.log_root(str(stem) + suffix, checkout=str(self.linked)), stem.parent)
            self.assertTrue(run_name_gate.log_ok(run_name_gate.Word(str(stem) + suffix, ""), ident, "pr-7-code-review"))
        unrelated = self.base / "other/.finolabs/logs" / f"{ident}-pr-7-code-review.json"
        self.assertTrue(run_name_gate.log_ok(run_name_gate.Word(str(unrelated), ""), ident, "pr-7-code-review"))
        with self.assertRaises(ValueError):
            log_scan.log_root(str(unrelated), checkout=str(self.linked))

    def test_details_prepare_the_main_checkout_log_folder_the_wrapper_checks(self):
        (self.data / "host.md").write_text("## Dispatch marker\n- Run log names: migrated (2026-12-15)\n")
        logs = self.main / ".finolabs/logs"
        log = self.start("--details").stdout.splitlines()[-1]
        self.assertEqual(log.partition(" ")[2].rpartition("/")[0], str(logs.resolve()))
        self.assertEqual(logs.stat().st_mode & 0o777, 0o700)  # created as a private folder
        self.assertIs(self.records()[-1]["log"], True)

        def prepare(target):  # the wrapper's check, with stdout opened by the shell before it starts
            code = (f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); import delegate_env\n"
                    "try:\n    delegate_env.prepare_logs()\nexcept Exception:\n    sys.exit(3)\n")
            with open(target, "w") as out:
                return subprocess.run([sys.executable, "-I", "-c", code], stdout=out, env=self.env,
                                      cwd=self.linked).returncode
        self.assertEqual(prepare(logs / "run.json"), 0)
        logs.chmod(0o755)
        self.assertEqual(prepare(logs / "run.json"), 3)  # the folder its stdout goes to is checked
        own = self.linked / ".finolabs/logs"
        self.assertEqual(prepare(self.base / "elsewhere.log"), 0)  # older forms: this worktree's folder
        self.assertEqual(own.stat().st_mode & 0o777, 0o700)
        self.assertEqual(prepare(own / "run.log"), 0)
        lines = self.start("--details").stdout.splitlines()
        self.assertEqual([line.split(":")[0] for line in lines[1:]], ["label", "slug"])  # unsafe: no log line
        self.assertIs(self.records()[-1]["log"], False)

    def test_log_is_true_only_with_the_migration_line_and_a_checked_details_stem(self):
        (self.data / "host.md").write_text("## Dispatch marker\n- Run log names: migrated (2026-12-15)\n")
        self.start("--details")
        self.assertIs(self.records()[-1]["log"], True)
        result = self.start()  # no folder check without --details
        self.assertRegex(result.stdout, r"^d[0-9]{8}-[0-9]{6}-[0-9a-f]{4}\n$")
        self.assertIs(self.records()[-1]["log"], False)
        (self.data / "host.md").write_text("## Claude Code\n- Run log names: migrated (2026-12-15)\n")
        self.start("--details")
        self.assertIs(self.records()[-1]["log"], False)

    def test_no_log_line_outside_a_checkout(self):
        outside = self.base / "plain"
        outside.mkdir()
        (self.data / "host.md").write_text("## Dispatch marker\n- Run log names: migrated (2026-12-15)\n")
        lines = self.start("--details", cwd=outside, checkout=outside).stdout.splitlines()
        self.assertEqual([line.split(":")[0] for line in lines[1:]], ["label", "slug"])
        self.assertIs(self.records()[-1]["log"], False)

    def test_slug_derivation(self):
        self.assertEqual(run_slug("Fix Parser, Again!"), "fix-parser-again")
        self.assertEqual(run_slug("sửa lỗi đăng nhập"), "s-a-l-i-ng-nh-p")
        self.assertEqual(run_slug("a" * 39 + " b" * 5), "a" * 39)
        self.assertEqual(len(run_slug("word " * 20)), 39)
        self.assertEqual(run_slug("!!!"), "run")
        self.assertEqual(run_slug(""), "run")
        self.assertTrue(run_slug("Ünïcode ÄÖ test").isascii())


class NameFlagTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = pathlib.Path(folder.name).resolve()
        self.home = account(self, base / "home")
        self.ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.ledger.parent.mkdir(parents=True, mode=0o700)
        self.home.joinpath(".finolabs").chmod(0o700)
        self.record = {"event": "start", "id": IDENT, "agent": "claude", "model": "synthetic-model",
                       "project": "demo", "task": "add parser"}
        self.label = run_label("claude", "synthetic-model", "demo", "add parser")
        self.bin = base / "bin"
        self.bin.mkdir()
        for name in ("claude", "claudealt", "claudeother", "codex", "codexalt"):
            (self.bin / name).write_text("#!/bin/sh\nexit 0\n")
            (self.bin / name).chmod(0o700)
        self.source = {"PATH": os.defpath, "HOME": str(self.home), "LANG": "C", "TMPDIR": str(base)}
        self.logs = base / "logs"
        drain = mock.patch.object(delegate_env, "start_event_drain")
        drain.start()
        self.addCleanup(drain.stop)

    def run_wrapper(self, child, *, family="claude", record=None, lines=(), wrapper=(), host=None, ident=IDENT):
        rows = [record or self.record, *lines]
        self.ledger.write_text("".join(json.dumps(row) + "\n" for row in rows))
        self.ledger.chmod(0o600)
        source = dict(self.source, FNL_DISPATCH_ID=ident)
        argv = ["delegate_env.py", *wrapper, "--family", family, "--", *child]
        seen = []

        def call(argv, **kwargs):
            seen.append(list(argv))
            return 0

        def popen(argv, **kwargs):
            seen.append(list(argv))
            return SimpleNamespace(pid=os.getpid(), poll=lambda: 0, wait=lambda timeout=None: 0, kill=lambda: None)

        matrix = SimpleNamespace(agents={"claudealt": {}, "codexalt": {}})
        text = mock.patch("review_limits.routing_host_text", side_effect=OSError) if host is False else \
            mock.patch("review_limits.routing_host_text", return_value="")
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, source, clear=True), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(log_scan, "run_log_folder", return_value=self.logs), \
                mock.patch.object(subprocess, "call", side_effect=call), \
                mock.patch.object(subprocess, "Popen", side_effect=popen), \
                mock.patch("assignments.parse", return_value=matrix), text, \
                mock.patch.object(sys, "stderr", stderr):
            code = delegate_env.main()
        return code, (seen[0] if seen else None), stderr.getvalue()

    def claude(self, name="claude", *args):
        return [str(self.bin / name), *args]

    def test_label_is_inserted_for_each_covered_form(self):
        tail = ["-p", "-n x", "--model", "synthetic-model", "--output-format", "json"]
        code, argv, _ = self.run_wrapper(self.claude("claude", *tail))
        self.assertEqual((code, argv), (0, [str(self.bin / "claude"), "-n", self.label, *tail]))
        code, argv, _ = self.run_wrapper(self.claude("claude", *tail), wrapper=["--hard-cap-minutes", "90"])
        self.assertEqual((code, argv[-len(tail) - 2:]), (0, ["-n", self.label, *tail]))
        alt = dict(self.record, install="claudealt")
        code, argv, _ = self.run_wrapper(self.claude("claudealt", *tail), record=alt)
        self.assertEqual((code, argv), (0, [str(self.bin / "claudealt"), "-n", self.label, *tail]))
        function = ["/bin/zsh", "-ic", 'claudealt "$@"', "claudealt"]
        code, argv, _ = self.run_wrapper([*function, *tail], record=alt)
        self.assertEqual((code, argv), (0, [*function, "-n", self.label, *tail]))

    def test_equal_names_are_kept_and_a_different_one_is_refused(self):
        for name in (["-n", self.label], ["--name", self.label], ["--name=" + self.label]):
            child = self.claude("claude", "-p", "go", *name, "--model", "synthetic-model")
            code, argv, _ = self.run_wrapper(child)
            self.assertEqual((code, argv), (0, child), name)
        for name in (["-n", "other"], ["--name=other"], ["--name=other name"]):
            code, argv, err = self.run_wrapper(self.claude("claude", "-p", "go", *name, "--model", "synthetic-model"))
            self.assertEqual((code, argv), (64, None))
            self.assertEqual(err.strip(), "delegate_env: refused: the run name differs from the ledger label")
            self.assertEqual(len(self.ledger.read_text().splitlines()), 1)  # no ended line

    def test_uncovered_forms_and_failures_change_nothing(self):
        alt = dict(self.record, install="claudealt")
        cases = [
            (self.claude("claude", "-p", "go", "--unknown", "--model", "synthetic-model"), {}),
            (self.claude("claude", "go", "--model", "synthetic-model"), {}),  # no -p
            (self.claude("claudeother", "-p", "go", "--model", "synthetic-model"),
             {"record": dict(self.record, install="claudeother")}),
            (["/bin/zsh", "-ic", 'claudealt "$@" ', "claudealt", "-p", "go", "--model", "synthetic-model"],
             {"record": alt}),
            (self.claude("claudealt", "-p", "go", "--model", "synthetic-model"), {"record": alt, "host": False}),
            (self.claude("codex", "exec", "-m", "synthetic-model", "go"),
             {"family": "codex", "record": dict(self.record, agent="codex")}),
            (self.claude("codexalt", "exec", "-m", "synthetic-model", "go"),
             {"family": "codex", "record": dict(self.record, agent="codex", install="codexalt")}),
        ]
        for child, options in cases:
            with self.subTest(child=child[:3]):
                code, argv, _ = self.run_wrapper(child, **options)
                self.assertIn(code, (0, 125))
                if code == 0:
                    self.assertEqual(argv, child)
                    self.assertNotIn(self.label, argv)

    def test_no_change_without_a_readable_open_record(self):
        child = self.claude("claude", "-p", "go", "--model", "synthetic-model")
        self.assertEqual(delegate_env.run_name_argv("claude", child, "bad-id"), child)
        self.assertEqual(delegate_env.run_name_argv("antigravity", child, IDENT), child)
        with mock.patch("review_route.ledger_records", return_value=[self.record, {"event": "finish", "id": IDENT}]):
            self.assertEqual(delegate_env.run_name_argv("claude", child, IDENT), child)
        with mock.patch("review_route.ledger_records", side_effect=OSError):
            self.assertEqual(delegate_env.run_name_argv("claude", child, IDENT), child)
        with mock.patch("review_route.ledger_records", return_value=[self.record]):
            self.assertEqual(delegate_env.run_name_argv("claude", child, IDENT)[1:3], ["-n", self.label])


def gate_command(ident=IDENT, prefix=True, redirect=None, cap=False):
    id_part = f"FNL_DISPATCH_ID={ident} " if prefix else ""
    option = "" if prefix else f" --dispatch-id {ident}"
    capped = " --hard-cap-minutes 90" if cap else ""
    tail = "" if redirect is None else " " + redirect
    return (f'{id_part}python3 -I "/plugin dir/scripts/delegate_env.py" --family claude{option}{capped} -- '
            f'/bin/claude -p "$(cat "$B")" --model m{tail}')


class GateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = pathlib.Path(folder.name).resolve()
        self.home = account(self, self.base / "home")
        self.ledger = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.ledger.parent.mkdir(parents=True)
        self.record = {"event": "start", "id": IDENT, "agent": "codex", "model": "gpt-5-sol", "project": "demo",
                       "task": "PR 7 code review", "slug": "pr-7-code-review", "log": True}
        self.label = run_label("codex", "gpt-5-sol", "demo", "PR 7 code review")
        self.good = f'> "/r/.finolabs/logs/{IDENT}-pr-7-code-review.json" 2>&1'
        self.write()

    def write(self, *rows):
        rows = rows or (self.record,)
        self.ledger.write_text("".join(json.dumps(row) + "\n" for row in rows))
        self.ledger.chmod(0o600)

    def decide(self, command, description=None, tool="Bash"):
        return run_name_gate.decide({"tool_name": tool, "tool_input": {
            "command": command, "description": self.label if description is None else description}})

    def test_grammar_fixtures(self):
        good = f"/r/.finolabs/logs/{IDENT}-pr-7-code-review.json"
        for command, target in [
            ('umask 077; B=/tmp/b; ' + gate_command(redirect=f"> {good}") + '; echo "$T=$?" > other.txt', good),
            (f'python3 -I brief_check.py "$B" && ' + gate_command(redirect=f"> {good} 2>&1"), good),
            (gate_command(redirect=f"2>&1 > {good}"), good),
            (gate_command(redirect=f"&> {good}"), good),
            (gate_command(redirect=f"2> {good} >&2"), good),
            (gate_command(redirect=">&2"), None),
            (gate_command(redirect=f"| tee {good}"), Ellipsis),
            (gate_command(prefix=False, redirect=f"> {good}") + " /bin/zsh -ic 'claudealt \"$@\"' claudealt", None),
        ]:
            with self.subTest(command=command):
                ident, stdout = run_name_gate.dispatch(command)
                self.assertEqual(ident, IDENT)
                self.assertEqual(stdout if stdout in (None, Ellipsis) else stdout.text, target if target is not None
                                 or "zsh" not in command else stdout.text)
        for command in [
            f"( {gate_command()} )", f"{{ {gate_command()}; }}", f"if true; then {gate_command()}; fi",
            f"eval {gate_command()}", f"sh -c '{gate_command()}'", f"{gate_command()}; {gate_command()}",
            gate_command() + ' "unclosed', "echo no dispatch here",
            f"cat <<EOF\n{gate_command()}\nEOF",
        ]:
            with self.subTest(command=command), self.assertRaises(run_name_gate.Uncertain):
                run_name_gate.dispatch(command)

    def test_denials(self):
        wrong = [
            (self.good, "another label"),
            (f'> "/r/.finolabs/logs/{IDENT}-pr-7-code.json"', None),
            (f'> "/r/.finolabs/logs/{IDENT}-pr-7-code-review-x.json"', None),
            (f'> "/r/.finolabs/logs/{IDENT}-pr-7-code-review.txt"', None),
            (f'> "/r/logs/{IDENT}-pr-7-code-review.json"', None),
            (None, None),
        ]
        for prefix in (True, False):
            for cap in (False, True):
                for redirect, description in wrong:
                    with self.subTest(prefix=prefix, cap=cap, redirect=redirect, description=description):
                        command = gate_command(prefix=prefix, redirect=redirect, cap=cap)
                        reason = self.decide(command, description)
                        self.assertEqual(reason, run_name_gate.MESSAGE + f" Expected description: {self.label}."
                                         f" Expected log: .finolabs/logs/{IDENT}-pr-7-code-review.json or .log.")
                        self.assertNotIn("$B", reason)
                        self.assertNotIn("/r/", reason)

    def test_no_decision_cases(self):
        good = gate_command(redirect=self.good)
        for command, description in [
            (good, None),
            (gate_command(prefix=False, cap=True, redirect=self.good), None),
            (gate_command(redirect='> "$LOGS/x.json"'), None),
            (f"FNL_DISPATCH_ID={IDENT} " + gate_command(prefix=False, redirect=self.good), None),  # matching ids
            (f"FNL_DISPATCH_ID={OTHER} " + gate_command(prefix=False, redirect=self.good), "x"),  # conflicting ids
            (gate_command(prefix=False, redirect=self.good).replace("--family claude", "--family claude --family claude"), "x"),
            (gate_command(prefix=False, redirect=self.good) + f" --dispatch-id {OTHER}", None),  # child argument
            (gate_command(redirect='"unclosed'), "x"),
            ("echo nothing", "x"),
        ]:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, description))
        self.assertIsNone(self.decide(good, "x", tool="Monitor"))
        self.assertIsNone(run_name_gate.decide({"tool_name": "Bash", "tool_input": {"command": good}}))
        self.assertIsNone(run_name_gate.decide({"tool_name": "Bash", "tool_input": {"command": good, "description": 1}}))
        self.assertIsNone(run_name_gate.decide([]))
        for record in (dict(self.record, log=False), {k: v for k, v in self.record.items() if k != "slug"}):
            self.write(record)
            self.assertIsNone(self.decide(gate_command()))  # right description, no redirect
            self.assertEqual(self.decide(gate_command(), "x"), run_name_gate.MESSAGE +
                             f" Expected description: {self.label}.")
        self.write(self.record, {"event": "finish", "id": IDENT})
        self.assertIsNone(self.decide(gate_command(), "x"))
        self.write(self.record, {"event": "ended", "id": IDENT})
        self.assertIsNone(self.decide(gate_command(), "x"))
        self.write(dict(self.record, id=OTHER))
        self.assertIsNone(self.decide(gate_command(), "x"))

    def test_unsafe_or_malformed_ledgers_make_no_decision(self):
        command = gate_command()
        self.ledger.unlink()
        self.assertIsNone(self.decide(command, "x"))
        target = self.base / "real.jsonl"
        target.write_text(json.dumps(self.record) + "\n")
        self.ledger.symlink_to(target)
        self.assertIsNone(self.decide(command, "x"))
        self.ledger.unlink()
        os.mkfifo(self.ledger, 0o600)
        self.assertIsNone(self.decide(command, "x"))
        self.ledger.unlink()
        self.write()
        self.ledger.chmod(0o620)
        self.assertIsNone(self.decide(command, "x"))
        self.write()
        os.link(self.ledger, self.base / "second")
        self.assertIsNone(self.decide(command, "x"))
        os.unlink(self.base / "second")
        self.assertIsNotNone(self.decide(command, "x"))  # the control: a safe ledger denies
        self.ledger.write_text(json.dumps(self.record) + "\n" + " " * run_name_gate.LEDGER_LIMIT)
        self.assertIsNone(self.decide(command, "x"))
        self.ledger.write_text(json.dumps(self.record) + "\n" + json.dumps(self.record)[:60])
        self.assertIsNone(self.decide(command, "x"))  # truncated line of that id
        self.write(dict(self.record, task=7))
        self.assertIsNone(self.decide(command, "x"))  # malformed record of that id

    def test_only_a_dispatch_the_wrapper_accepts_is_decided(self):
        script = f'FNL_DISPATCH_ID={IDENT} python3 -I /p/delegate_env.py'
        bare = 'python3 -I /p/delegate_env.py'
        for command in [
            f"{bare} --dispatch-id {IDENT} --family claude -- /bin/claude -p go",  # id before the family
            f"{script} -- /bin/claude -p go",  # no family
            f"{script} --family nobody -- /bin/claude -p go",  # unknown family
            f"{bare} --family claude --dispatch-id {IDENT} --",  # no child word
            f"{bare} --family claude --hard-cap-minutes 9 --dispatch-id {IDENT} -- /bin/claude -p go",  # order
            f"{bare} --family claude --dispatch-id {IDENT} -- /bin/claude -- -p go",  # extra delimiter
            f"{bare} --family claude --dispatch-id {IDENT} -- /bin/claude --family=x -p go",  # wrapper option
            f"{script} --claude-config-dir /c --hard-cap-minutes 9 --family claude -- /bin/claude -p go",
            f"{bare} --family codex --dispatch-id {IDENT} --claude-config-dir /c -- /bin/codex exec go",  # family
            f"{bare} --family claude --dispatch-id {IDENT} --codex-home /c -- /bin/claude -p go",  # family
        ]:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, "x"))
        for command in [
            f"{script} --claude-config-dir /c --family claude -- /bin/claude -p go",  # any order without a cap
            f"{script} --hard-cap-minutes 9 --family claude --claude-config-dir /c -- /bin/claude -p go",  # legacy
            f"{bare} --family claude --dispatch-id {IDENT} --hard-cap-minutes 9 --claude-config-dir /c -- /bin/claude",
        ]:
            with self.subTest(command=command):
                self.assertIsNotNone(self.decide(command, "x"))

    def test_a_cap_the_wrapper_refuses_makes_no_decision(self):
        bare = 'python3 -I /p/delegate_env.py'
        for value in ("0", "1441", "9x", "-1", "' 9'", "'٣'", '"$CAP"', "1e3"):
            with self.subTest(value=value):
                command = f"{bare} --family claude --dispatch-id {IDENT} --hard-cap-minutes {value} -- /bin/claude"
                self.assertIsNone(self.decide(command, "x"))
        for value in ("1", "1440", "'90'"):
            with self.subTest(value=value):
                command = f"{bare} --family claude --dispatch-id {IDENT} --hard-cap-minutes {value} -- /bin/claude"
                self.assertIsNotNone(self.decide(command, "x"))

    def test_any_malformed_ledger_line_makes_no_decision(self):
        other = json.dumps(dict(self.record, id=OTHER))
        for bad in (other[:40], other[:-1] + ', "task": "x"}', "[1, 2]", '"text"', "null"):
            with self.subTest(bad=bad):
                self.ledger.write_text(bad + "\n" + json.dumps(self.record) + "\n")
                self.assertIsNone(self.decide(gate_command(), "x"))
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                self.ledger.write_text(other[:-1] + f', "n": {constant}}}\n' + json.dumps(self.record) + "\n")
                self.assertIsNone(self.decide(gate_command(), "x"))
        self.ledger.write_bytes(b'{"id": "x", "t": "\xed\xa0\x80"}\n' + json.dumps(self.record).encode() + b"\n")
        self.assertIsNone(self.decide(gate_command(), "x"))  # an encoded surrogate is not strict UTF-8
        self.ledger.write_text("\n" + json.dumps(self.record) + "\n\n")
        self.assertIsNotNone(self.decide(gate_command(), "x"))  # empty lines are skipped

    def test_a_full_ledger_is_read_well_inside_the_limit(self):
        row = json.dumps(dict(self.record, id=OTHER)) + "\n"
        filler = row * ((run_name_gate.LEDGER_LIMIT - 400) // len(row))
        self.ledger.write_text(filler + json.dumps(self.record) + "\n")
        started = time.monotonic()
        self.assertIsNotNone(self.decide(gate_command(), "x"))
        elapsed = time.monotonic() - started
        print(f"\nledger parse at {self.ledger.stat().st_size} bytes: {elapsed:.3f} s", file=sys.stderr)
        self.assertLess(elapsed, 0.5)

    def test_a_repeated_key_in_a_record_of_that_id_makes_no_decision(self):
        line = json.dumps(self.record)[:-1] + ', "task": "other"}'
        self.ledger.write_text(line + "\n")
        self.assertIsNone(self.decide(gate_command(), "x"))

    def test_the_ledger_read_asks_for_its_size_and_refuses_a_change(self):
        real, asked = os.read, []
        size = self.ledger.stat().st_size

        def bounded(fd, count):
            asked.append(count)
            return real(fd, count)
        with mock.patch.object(run_name_gate.os, "read", side_effect=bounded):
            self.assertIsNotNone(self.decide(gate_command(), "x"))
        self.assertLessEqual(sum(asked), size)

        def rewrite(fd, count):
            data = real(fd, count)
            text = self.ledger.read_text()
            self.ledger.write_text(text.replace("demo", "dem0"))
            os.utime(self.ledger, ns=(0, self.ledger.stat().st_mtime_ns + 5 * 10 ** 9))
            return data
        with mock.patch.object(run_name_gate.os, "read", side_effect=rewrite):
            self.assertIsNone(self.decide(gate_command(), "x"))

    def test_label_is_bounded_in_the_denial(self):
        for task in ("t" * 130, "sửa lỗi"):
            self.write(dict(self.record, task=task))
            self.assertEqual(self.decide(gate_command(redirect=self.good), "x"), run_name_gate.MESSAGE +
                             f" Expected log: .finolabs/logs/{IDENT}-pr-7-code-review.json or .log.")

    def run_main(self, stdin, environ=None):
        writes = []
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_ROOT": str(ROOT), **(environ or {})}), \
                mock.patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(stdin))), \
                mock.patch.object(run_name_gate.signal, "setitimer"), \
                mock.patch.object(run_name_gate.signal, "signal"), \
                mock.patch.object(run_name_gate.os, "write", side_effect=lambda fd, data: writes.append((fd, data))):
            self.assertEqual(run_name_gate.main(), 0)
        return writes

    def test_main_denies_once_and_otherwise_prints_nothing(self):
        before = sorted(p.name for p in self.ledger.parent.iterdir())
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": gate_command(), "description": "x"}}).encode()
        (fd, data), = self.run_main(event)
        answer = json.loads(data)["hookSpecificOutput"]
        self.assertEqual((fd, answer["hookEventName"], answer["permissionDecision"]), (1, "PreToolUse", "deny"))
        self.assertNotIn("allow", data.decode())
        self.assertEqual(self.run_main(event, {"FNL_RUN_NAME_GATE": "off"}), [])
        self.assertEqual(self.run_main(event, {"CLAUDE_PLUGIN_ROOT": str(self.base)}), [])
        self.assertEqual(self.run_main(b" " * run_name_gate.INPUT_LIMIT + event), [])
        self.assertEqual(self.run_main(b"{not json"), [])
        good = json.dumps({"tool_name": "Bash", "tool_input": {"command": gate_command(redirect=self.good),
                                                               "description": self.label}}).encode()
        self.assertEqual(self.run_main(good), [])
        self.assertEqual(sorted(p.name for p in self.ledger.parent.iterdir()), before)  # writes no file


class GateManifestTest(unittest.TestCase):
    def test_own_group_launched_through_the_shared_boundary(self):
        manifest = json.loads((ROOT / ".claude-plugin/hooks.json").read_text())
        groups = [group for event, groups in manifest["hooks"].items() for group in groups
                  if any("run_name_gate.py" in json.dumps(hook) for hook in group["hooks"])]
        self.assertEqual(len(groups), 1)
        self.assertIn(groups[0], manifest["hooks"]["PreToolUse"])
        self.assertEqual(groups[0]["matcher"], "Bash|Monitor")
        self.assertEqual(groups[0]["hooks"], [{
            "type": "command", "command": "${CLAUDE_PLUGIN_ROOT}/scripts/launch_hook.sh", "timeout": 5,
            "args": ["${CLAUDE_PLUGIN_ROOT}/scripts/run_name_gate.py"], "onFailure": "continue"}])
        for name in (".codex-plugin", ".antigravity-plugin"):
            for path in (ROOT / name).glob("*.json"):
                self.assertNotIn("run_name_gate", path.read_text())

    def test_launcher_runs_the_plugin_script_only(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = pathlib.Path(folder.name).resolve()
        plugin, data, marker = base / "plugin", base / "data", base / "marker"
        (plugin / "scripts").mkdir(parents=True)
        data.mkdir(mode=0o700)
        for name in ("launch_hook.sh", "run_name_gate.py", "run_names.py"):
            shutil.copy2(ROOT / "scripts" / name, plugin / "scripts" / name)
        # A synthetic data root stands in for the account's, so no real ledger is read.
        stub = ("import contextlib, os, time\n"
                "@contextlib.contextmanager\ndef root_folder(create=False):\n"
                "    os.environ.get('SLOW') and time.sleep(5)\n"
                f"    fd = os.open({str(data)!r}, os.O_RDONLY | os.O_DIRECTORY)\n"
                "    try:\n        yield fd\n    finally:\n        os.close(fd)\n")
        (plugin / "scripts/data_root.py").write_text(stub)
        record = {"event": "start", "id": IDENT, "agent": "codex", "model": "m", "project": "demo", "task": "t"}
        (data / "ledger.jsonl").write_text(json.dumps(record) + "\n")
        (data / "ledger.jsonl").chmod(0o600)
        repo, fake = base / "repo", base / "fakebin"
        (repo / "scripts").mkdir(parents=True)
        fake.mkdir()
        for path in (repo / "scripts/run_name_gate.py", fake / "python3"):
            path.write_text(f"#!/bin/sh\ntouch {marker}\n")
            path.chmod(0o700)
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": gate_command(), "description": "x"}})

        def launch(root, **extra):
            env = {"CLAUDE_PLUGIN_ROOT": str(root), "PATH": f"{fake}:/usr/bin:/bin", **extra}
            return subprocess.run([str(plugin / "scripts/launch_hook.sh"), str(plugin / "scripts/run_name_gate.py")],
                                  input=event, capture_output=True, text=True, cwd=repo, env=env, timeout=30)

        result = launch(plugin)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertFalse(marker.exists())
        result = launch(repo)  # the script lies outside the plugin root it is given
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        begun = time.monotonic()
        result = launch(plugin, SLOW="1")  # past the one-second bound: no decision
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertLess(time.monotonic() - begun, 4.5)
        self.assertFalse(marker.exists())



HOST = """## Dispatch marker

Each headless command passes the id.

## Claude Code

- Headless command: python3 -I /d/scripts/delegate_env.py --family claude --dispatch-id <id> -- /bin/claudealt -p "$(cat "$B")" --allowedTools "<tools the brief needs>" --output-format json < /dev/null; add more.
- Quoted: python3 -I /d/scripts/delegate_env.py --family claude -- /bin/claude -p 'say > "<log stem>.json"' < /dev/null; echo > "<log stem>.json"
- Allowed models: <full model ids>.

## Codex

python3 -I /d/scripts/delegate_env.py --family codex --dispatch-id <id> -- <codex path> exec \\
  -m <model> "$(cat "$B")" \\
  < /dev/null > "$O/$T-codex.log" 2>&1; echo "$T=$?" > "$O/status.txt"
- Reviews: `python3 -I /d/scripts/delegate_env.py --family codex --dispatch-id <id> -- <codex path> exec review --base <branch>`.

## Antigravity

- Fallback: python3 -I /d/scripts/delegate_env.py --family antigravity -- <agy path> -p x < /dev/null > "<log stem>.json" 2> "<log stem>.err".
- Piped: python3 -I /d/scripts/delegate_env.py --family antigravity -- <agy path> -p x | tee "$O/x.log"
"""


class SetupLogNamesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = account(self, pathlib.Path(folder.name).resolve() / "home")
        self.data = self.home / ".finolabs/vibecode"
        self.data.mkdir(parents=True)
        self.host = self.data / "host.md"
        self.host.write_text(HOST)
        sys.path.insert(0, str(ROOT / "skills/setup/scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "skills/setup/scripts"))
        import run_log_names
        self.module = run_log_names

    def run_script(self, *args, code=0):
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out):
            self.assertEqual(self.module.main(list(args)), code)
        return out.getvalue()

    def apply(self):
        digest = self.run_script("migrate").splitlines()[0].removeprefix("preview digest: ")
        return self.run_script("migrate", "--apply", "--expect", digest)

    def test_check_lists_unmigrated_forms_by_section_and_line_only(self):
        self.assertEqual(self.run_script("check"), "Claude Code: line 7\nClaude Code: line 8\nCodex: line 13\n"
                         "Codex: line 16\nAntigravity: line 21\n")

    def test_migration_changes_only_the_dispatch_redirect_and_keeps_a_backup(self):
        preview = self.run_script("migrate")
        self.assertEqual(self.host.read_text(), HOST)  # a preview writes nothing
        self.assertIn("edit by hand: Antigravity: line 21", preview)  # piped: unreadable stdout
        self.apply()
        text = self.host.read_text()
        self.assertEqual((self.data / "host.md.bak-run-log-names").read_text(), HOST)
        self.assertIn('-- /bin/claudealt -p "$(cat "$B")" --allowedTools "<tools the brief needs>" --output-format json '
                      '< /dev/null > "<log stem>.json"; add more.', text)
        self.assertIn(""" -p 'say > "<log stem>.json"' < /dev/null > "<log stem>.log"; echo > "<log stem>.json"\n""", text)
        self.assertIn('< /dev/null > "<log stem>.log" 2>&1; echo "$T=$?" > "$O/status.txt"', text)
        self.assertIn('exec review --base <branch> > "<log stem>.log"`.', text)
        self.assertIn('-p x | tee "$O/x.log"', text)  # left for the user
        self.assertNotIn("Run log names", text)  # one form remains
        self.assertEqual(self.run_script("check"), "Antigravity: line 21\n")
        self.host.write_text(text.replace('| tee "$O/x.log"', '> "<log stem>.log"'))
        self.apply()
        text = self.host.read_text()
        self.assertRegex(text, r"Each headless command passes the id.\n- Run log names: migrated \(\d{4}-\d{2}-\d{2}\)\n")
        self.assertEqual(self.run_script("check"), "")
        sys.path.append(str(LEDGER.parent))
        self.addCleanup(sys.path.remove, str(LEDGER.parent))
        import ledger  # the readiness line is what ledger.py start reads
        with mock.patch.object(ledger.dr, "read_data", return_value=text.encode()):
            self.assertTrue(ledger.run_log_names_migrated())

    def test_every_shipped_headless_form_is_migrated_and_passes_the_gate(self):
        lines = read("skills/delegate/references/host-template.md").split("\n")
        found = self.module.forms(lines)
        self.assertEqual({section for section, _, _ in found}, set(self.module.SECTIONS))
        self.assertIn("delegate_env.py", "\n".join(lines[:35]))  # exempt: `## Dispatch marker` holds prose only
        stem = f"/r/.finolabs/logs/{IDENT}-run"
        for section, first, last in found:
            with self.subTest(section=section, line=first + 1):
                self.assertTrue(self.module.migrated(lines, first, last))
                text = "\n".join(lines[first:last + 1]).replace("<id>", IDENT).replace("<log stem>", stem)
                text = self.module.PLACEHOLDER.sub("x", text.replace("<minutes>", "9"))
                start = self.module.dispatch(text)[0]
                ident, stdout = run_name_gate.dispatch(text[start:self.module.command_end(text, start)])
                self.assertEqual(ident, IDENT)
                self.assertTrue(run_name_gate.log_ok(stdout, IDENT, "run"))
        for old in ("", ' > "$O/$T.log"'):  # an older saved config: no stdout redirect, or one of its own
            for section, first, last in found:
                with self.subTest(section=section, line=first + 1, old=old):
                    saved = [line.replace(' > "<log stem>.json"', old).replace(' > "<log stem>.log"', old)
                             for line in lines]
                    self.assertFalse(self.module.migrated(saved, first, last))
                    new = self.module.rewrite(saved, section, first, last)
                    self.assertTrue(self.module.migrated(new, 0, len(new) - 1))

    def test_a_form_outside_the_gate_grammar_is_edited_by_hand(self):
        script = "python3 -I /d/scripts/delegate_env.py --family claude -- /bin/claude -p x"
        done = f'{script} > "<log stem>.json"'
        for form in (f"- A: if true; then {script}; fi", f"- A: if true; then {done}; fi",
                     f"- A: while true; do {done}; done", f"- A: {{ cd /w; {done}; }}", f"- A: ( cd /w; {done}; )",
                     f"- A: ( {done} )", f"- A: `if true; then {done}; fi` in prose.", f"- A: `( {done} )`.",
                     f"- A: if {done}; then echo ok; fi", f"- A: nice {done}",
                     f"- A: PATH=/a: {done}",  # `: ` inside a shell word is no lead
                     f'- A: {script} 2> "$ERR" >&2'):  # stdout only follows stderr: keep the stderr target
            with self.subTest(form=form):
                self.host.write_text(f"## Dispatch marker\n\nx\n\n## Claude Code\n\n{form}\n")
                self.assertFalse(self.module.migrated(form.split("\n"), 0, 0))
                self.assertEqual(self.run_script("check"), "Claude Code: line 7\n")
                self.assertIn("edit by hand: Claude Code: line 7", self.run_script("migrate"))
        for form in (f"- A: run `{done}` (the reviewer's form), then wait.", f"- A: cd /w && {done}; add more."):
            with self.subTest(form=form):
                self.assertTrue(self.module.migrated(form.split("\n"), 0, 0))

    def test_apply_refuses_while_another_setup_writer_holds_the_root_lock(self):
        import fcntl
        digest = self.run_script("migrate").splitlines()[0].removeprefix("preview digest: ")
        holder = os.open(self.data, os.O_RDONLY)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            self.run_script("migrate", "--apply", "--expect", digest, code=1)
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("refused", err.getvalue())
        self.assertEqual(self.host.read_text(), HOST)
        self.assertFalse((self.data / "host.md.bak-run-log-names").exists())
        fcntl.flock(holder, fcntl.LOCK_UN)
        self.run_script("migrate", "--apply", "--expect", digest)
        self.assertNotEqual(self.host.read_text(), HOST)

    def test_apply_refuses_a_file_that_changed_after_its_preview(self):
        digest = self.run_script("migrate").splitlines()[0].removeprefix("preview digest: ")
        self.host.write_text(HOST + "\n")
        self.run_script("migrate", "--apply", "--expect", digest, code=1)
        self.assertEqual(self.host.read_text(), HOST + "\n")
        self.assertFalse((self.data / "host.md.bak-run-log-names").exists())
        self.run_script("migrate", "--apply", code=1)  # an apply needs the preview's digest


if __name__ == "__main__":
    unittest.main()
