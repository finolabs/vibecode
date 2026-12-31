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
from tests.test_token_budget import STARTUP_CEILINGS, size

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import delegate_env  # noqa: E402
import log_scan  # noqa: E402
import run_name_gate  # noqa: E402
from run_names import run_label, run_slug  # noqa: E402

LEDGER = ROOT / "skills/delegate/scripts/ledger.py"
IDENT = "d20261207-101500-a1b2"
OTHER = "d20261207-101500-ffff"
MISSING = "d20261207-101500-0000"
FORMAT = "<shape> <model>: <task> · <install> · <project>"


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text()


class RunNamesTest(unittest.TestCase):
    def test_shapes_by_family_and_model(self):
        cases = (
            ("claude", "claude-haiku-5-5", "○ haiku"),
            ("claude", "claude-sonnet-5-6", "◔ sonnet"),
            ("claude-session", "claude-opus-5-6", "◑ opus"),
            ("subagent", "claude-fable-5-2", "◕ fable"),
            ("claude", "claude-mythos-5-2", "● mythos"),
            ("claude", "claude-other-5-5", "◌ other"),
            ("codex", "gpt-6-luna", "□ luna"),
            ("codex", "gpt-6.1-terra", "▤ terra"),
            ("codex", "gpt-6.2-sol-high", "▣ sol"),
            ("codex", "gpt-6.3-astra", "■ astra"),
            ("codex", "gpt-7-other", "▢ other"),
            ("antigravity", "gemini-4-hydrogen", "△ hydrogen"),
            ("antigravity", "gemini-helium", "◬ helium"),
            ("antigravity", "gemini-4-neon", "◮ neon"),
            ("antigravity", "gemini-4-carbon", "▲ carbon"),
            ("antigravity", "gemini-4-other", "▽ other"),
            ("zcode", "default", "◆ zcode"),
            ("zcode", "other", "◇ other"),
            ("codex", None, "▢ codex"),
        )
        for family, model, prefix in cases:
            with self.subTest(family=family, model=model):
                self.assertEqual(run_label(family, model, "demo", "Fix parser", install="runner"),
                                 f"{prefix}: Fix parser · runner · demo")
        self.assertEqual(run_label("codex", "gpt-6.2-sol", "demo", "Fix parser"), "▣ sol: Fix parser · demo")
        self.assertEqual(run_label("codex", "gpt-6.2-sol", "demo", "Fix parser", "gateway", gateway=True),
                         "▢ codex: Fix parser · gateway · demo")

    def test_background_command_rule_is_one_sentence_within_the_startup_ceiling(self):
        rule = ("Name plain background commands with one English role verb, then the distinguishing words "
                "first in the user\x27s language, without a shape (advisory).")
        rules = read("rules", "AGENTS.md")
        self.assertEqual([line for line in rules.splitlines() if "plain background commands" in line], [rule])
        self.assertLessEqual(size(rules), STARTUP_CEILINGS["rules/AGENTS.md (Antigravity)"])
        for path in (ROOT / "skills/setup/references/instructions").rglob("*.md"):
            self.assertNotIn("plain background commands", path.read_text(), path.name)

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
        self.assertIn("On Claude Code, including the desktop app, the run-name gate checks a direct dispatch's "
                      "description and applicable log name.", text)
        self.assertIn("It checks only the description for a background shell script launch with one literal id "
                      "for an open run.", text)
        self.assertIn("`delegate_env.py` refuses a different `-n` for a covered `claude -p` run.", text)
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
        self.env = {"HOME": str(self.home), "PATH": os.defpath,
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
        self.assertIn("label: ▢ codex: PR 7 code review · demo", result.stderr)

    def test_details_print_label_slug_and_main_checkout_log_stem(self):
        result = self.start("--details")
        ident, label, slug, log = result.stdout.splitlines()
        self.assertEqual(label, "label: ▢ codex: PR 7 code review · demo")
        self.assertEqual(slug, "slug: pr-7-code-review")
        stem = self.main.resolve() / ".finolabs/logs" / f"{ident}-pr-7-code-review"
        self.assertEqual(log, f"log: {stem}")
        self.assertIn("label: ", result.stderr)
        record = self.records()[-1]
        self.assertEqual((record["slug"], record["log"]), ("pr-7-code-review", False))
        self.assertEqual(record["log_stem"], log_scan.run_log_folder_key(stem.parent))
        self.assertNotIn(str(self.base), json.dumps(record))
        # The printed id is the id every caller reads: finish closes it.
        done = subprocess.run([sys.executable, "-I", str(LEDGER), "finish", ident, "--outcome", "error", "--cause", "other"],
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
        # The folder is still named, so the launch works once the printed command fixed its mode.
        self.assertEqual(self.records()[-1]["log_stem"], log_scan.run_log_folder_key(logs))

    def test_an_open_log_folder_is_reported_at_start_with_the_command_that_fixes_it(self):
        logs = self.main / ".finolabs/logs"
        logs.mkdir(parents=True)
        logs.chmod(0o755)
        for extra in ((), ("--details",)):
            with self.subTest(extra=extra):
                result = self.start(*extra)
                [line] = [line for line in result.stderr.splitlines() if "run-log folder" in line]
                self.assertTrue(line.endswith(f"chmod 700 {logs.resolve()}"), line)
                self.assertEqual(logs.stat().st_mode & 0o777, 0o755)  # never changed by the script
        logs.chmod(0o700)
        self.assertNotIn("run-log folder", self.start().stderr)

    def test_a_plain_start_prepares_the_log_folder_or_says_why_not(self):
        logs = self.main / ".finolabs/logs"
        result = self.start()
        self.assertRegex(result.stdout, r"^d[0-9]{8}-[0-9]{6}-[0-9a-f]{4}\n$")
        self.assertEqual(logs.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.records()[-1]["log_stem"], log_scan.run_log_folder_key(logs.resolve()))
        self.assertNotIn("--save-log", result.stderr)
        outside = self.base / "plain"
        outside.mkdir()
        result = self.start(cwd=outside, checkout=outside)
        self.assertEqual(result.stderr.count("--save-log"), 1)
        self.assertNotIn("log_stem", self.records()[-1])
        self.assertFalse((outside / ".finolabs").exists())

    def test_authors_takes_the_comma_list_beside_the_repeated_author(self):
        records = []
        for extra in (("--author", "codex", "--author", "claude"), ("--authors", "codex,claude"),
                      ("--author", "codex", "--authors", "claude,codex")):
            self.start(*extra)
            records.append(self.records()[-1]["pick_query"])
        self.assertEqual(records[0]["authors"], ["claude", "codex"])
        self.assertEqual(records, [records[0]] * 3)
        self.start("--authors", "claude")
        self.assertEqual(self.records()[-1]["pick_query"]["author"], "claude")
        for value in ("", "claude,", "claude,other", "claude=unknown"):
            with self.subTest(value=value):
                result = subprocess.run([sys.executable, "-I", str(LEDGER), *self.START, "--authors", value],
                                        capture_output=True, text=True, env=self.env, cwd=self.linked)
                self.assertEqual(result.returncode, 2)
                self.assertIn("comma-separated", result.stderr)

    def test_start_counts_this_projects_ended_runs_without_a_finish(self):
        self.assertNotIn("without a finish record", self.start().stderr)
        ended, done, running = (self.start().stdout.strip() for _ in range(3))
        with (self.data / "ledger.jsonl").open("a") as stream:
            for ident, code in ((ended, 0), (done, 1)):
                stream.write(json.dumps({"event": "ended", "id": ident, "ts": "2026-12-31T00:00:00+00:00", "exit": code}) + "\n")
            stream.write(json.dumps({"event": "finish", "id": done, "ts": "2026-12-31T00:00:00+00:00", "outcome": "error",
                                     "rework_rounds": 0}) + "\n")
        before = len(self.records())
        [line] = [line for line in self.start().stderr.splitlines() if "without a finish record" in line]
        self.assertIn("1 run of demo ended", line)
        command = line.rpartition("list them: ")[2]
        self.assertTrue(command.endswith("ledger.py open --project demo"), line)
        listed = subprocess.run([sys.executable, *command.split()[1:]], capture_output=True, text=True, env=self.env, cwd=self.linked)
        self.assertIn(f"{ended}  ", listed.stdout)
        self.assertIn("ended exit=0", listed.stdout)
        self.assertEqual(len(self.records()), before + 1)  # nothing is closed
        self.assertNotIn("without a finish record", self.start("--project", "other-app").stderr)

    def test_log_is_true_only_with_the_migration_line_and_a_checked_details_stem(self):
        (self.data / "host.md").write_text("## Dispatch marker\n- Run log names: migrated (2026-12-15)\n")
        self.start("--details")
        self.assertIs(self.records()[-1]["log"], True)
        result = self.start()  # the gate checks a log name only for --details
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

    def test_a_future_checkout_gets_a_log_name_the_wrapper_accepts(self):
        programs = self.home / "bin"
        programs.mkdir()
        program = programs / "codex"
        program.write_text("#!/bin/sh\necho synthetic output\n")
        program.chmod(0o700)
        self.env["PATH"] = f"{programs}{os.pathsep}{self.env['PATH']}"
        brief = self.base / "brief.txt"
        brief.write_text("synthetic brief")
        brief.chmod(0o600)
        # A script file runs under the synthetic account. The real wrapper runs with two seams: programs in a
        # temporary folder pass, and no detached event drain starts.
        wrapper = self.base / "wrapper.py"
        wrapper.write_text(f"import sys\nsys.path.insert(0, {str(ROOT / 'skills/delegate/scripts')!r})\n"
                           "import delegate_env, quota_probe\n"
                           "quota_probe.program_file = lambda path, **options: (str(path), b'binary')\n"
                           "delegate_env.start_event_drain = lambda *args: None\n"
                           "sys.exit(delegate_env.main())\n")
        (self.main / "trees").mkdir()
        places = ((self.main / "trees/one", self.main), (self.main / "missing/deeper/two", self.linked),
                  (self.linked / "three", self.main))
        for number, (future, cwd) in enumerate(places):
            with self.subTest(future=str(future.relative_to(self.base))):
                lines = self.start("--details", cwd=cwd, checkout=future).stdout.splitlines()
                stem = self.main / ".finolabs/logs" / f"{lines[0]}-pr-7-code-review"
                self.assertEqual(lines[-1], f"log: {stem}")
                self.assertEqual(self.records()[-1]["log_stem"], log_scan.run_log_folder_key(stem.parent))
                self.assertFalse(future.exists())
                git(self.main, "worktree", "add", "-q", "-b", f"future-{number}", str(future))
                run = subprocess.run([sys.executable, "-I", str(wrapper), "--family", "codex", "--dispatch-id", lines[0],
                                      "--hard-cap-minutes", "1", "--brief-file", str(brief), "--save-log", "--",
                                      "codex", "exec", "-m", "m1", "{brief}"],
                                     capture_output=True, text=True, env=self.env, cwd=future)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(pathlib.Path(f"{stem}.log").read_text(), "synthetic output\n")

    def test_a_future_checkout_outside_this_repository_gets_no_log_name(self):
        other = self.base / "other"
        other.mkdir()
        git(other, "init", "-q")
        for parent in (self.base, other):
            with self.subTest(parent=parent.name):
                lines = self.start("--details", cwd=self.main, checkout=parent / "future").stdout.splitlines()
                self.assertEqual([line.split(":")[0] for line in lines[1:]], ["label", "slug"])
                self.assertNotIn("log_stem", self.records()[-1])
        self.assertFalse((other / ".finolabs").exists())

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
        self.label = "◌ model: add parser · demo"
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
        tail = ["-p", "say -n x", "--model", "synthetic-model", "--output-format", "json"]
        code, argv, _ = self.run_wrapper(self.claude("claude", *tail))
        self.assertEqual((code, argv), (0, [str(self.bin / "claude"), "-n", self.label, *tail]))
        code, argv, _ = self.run_wrapper(self.claude("claude", *tail), wrapper=["--hard-cap-minutes", "90"])
        self.assertEqual((code, argv[-len(tail) - 2:]), (0, ["-n", self.label, *tail]))
        alt = dict(self.record, install="claudealt")
        alt_label = "◌ model: add parser · claudealt · demo"
        code, argv, _ = self.run_wrapper(self.claude("claudealt", *tail), record=alt)
        self.assertEqual((code, argv), (0, [str(self.bin / "claudealt"), "-n", alt_label, *tail]))
        function = ["/bin/zsh", "-ic", 'claudealt "$@"', "claudealt"]
        code, argv, _ = self.run_wrapper([*function, *tail], record=alt)
        self.assertEqual((code, argv), (0, [*function, "-n", alt_label, *tail]))
        named = [*function, "--name", alt_label, *tail]
        code, argv, _ = self.run_wrapper(named, record=alt)
        self.assertEqual((code, argv), (0, named))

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
            (self.claude("claude", "-p", "go", "--unknown=value with spaces", "--model", "synthetic-model"), {}),
            (self.claude("claude", "-p", "go", "--unknown=value", "--model", "synthetic-model"), {}),
            (self.claude("claude", "-p", "--unknown=value with spaces", "--model", "synthetic-model"), {}),
            (self.claude("claude", "-p", "-n x", "--model", "synthetic-model"), {}),  # a prompt that starts with -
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
            with self.subTest(child=child[:4]):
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
        self.label = "▣ sol: PR 7 code review · demo"
        self.good = f'> "/r/.finolabs/logs/{IDENT}-pr-7-code-review.json" 2>&1'
        self.write()

    def write(self, *rows):
        rows = rows or (self.record,)
        self.ledger.write_text("".join(json.dumps(row) + "\n" for row in rows))
        self.ledger.chmod(0o600)

    def decide(self, command, description=None, tool="Bash", **flags):
        return run_name_gate.decide({"tool_name": tool, "tool_input": {
            "command": command, "description": self.label if description is None else description, **flags}})

    def test_background_script_denies_wrong_label_without_checking_log(self):
        for command in (
            f"bash run.sh {IDENT}",
            f"zsh -x /a/run.sh code {IDENT}",
            f"/a/run.sh {IDENT} x",
            f"W=/a; bash $W/run-fix.sh $W b.md {IDENT} /l",
            f"sh -- run '{IDENT}' > /l/wrong.log",
        ):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, "x", run_in_background=True), run_name_gate.MESSAGE +
                                 " A call that does not start the run belongs in the foreground, or after the run has "
                                 f"ended. Expected description: {self.label}.")
                self.assertIsNone(self.decide(command, run_in_background=True))

    def test_script_needs_one_literal_id_as_an_argument_and_background(self):
        command = f"bash run.sh {IDENT}"
        self.assertIsNone(self.decide(command, "x"))
        for flag in (False, "true", 1, None):
            self.assertIsNone(self.decide(command, "x", run_in_background=flag))
        for command in (
            f"bash run.sh {MISSING}",
            f"bash run.sh {IDENT} {OTHER}",
            f"bash run.sh {IDENT}; echo {OTHER}",
            f"ID={OTHER}; bash run.sh {IDENT}",
            f"bash run.sh {IDENT} > {OTHER}",
            f"bash run.sh T1:x:{IDENT}",
            f"ID={IDENT} bash run.sh \"$ID\"",
            f"bash run.sh; echo {IDENT}",
            f"bash -c 'run.sh' {IDENT}",
            f"zsh -xc 'run.sh' {IDENT}",
            f"sh -s run.sh {IDENT}",
            f"bash -c 'run.sh {IDENT}'",
            f"bash {IDENT}",
            "bash run.sh",
            f"(bash run.sh {IDENT})",
            f"if true; then bash run.sh {IDENT}; fi",
            f"bash run.sh {IDENT} &&\n",
            f'bash run.sh {IDENT} "unclosed',
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, "x", run_in_background=True))

    def test_script_distinct_embedded_ids_make_no_decision(self):
        for command in (f"bash cleanup.sh {IDENT} review-{OTHER}.md",
                        f"bash run.sh {IDENT} > logs/{OTHER}-x.log",
                        f"bash run.sh review-{IDENT}.md"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, "x", run_in_background=True))

    def test_script_repeated_same_id_remains_eligible(self):
        for command in (f"bash run.sh {IDENT} > logs/{IDENT}-slug.log",
                        f"bash run.sh {IDENT} review-{IDENT}.md",
                        f"bash run.sh {IDENT} {IDENT}"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, "x", run_in_background=True),
                                 run_name_gate.MESSAGE + run_name_gate.SCRIPT_SENTENCE +
                                 f" Expected description: {self.label}.")
                self.assertIsNone(self.decide(command, run_in_background=True))

    def test_script_syntax_check_switch_makes_no_decision(self):
        for flag in ("-n", "-xn"):
            with self.subTest(flag=flag):
                self.assertIsNone(self.decide(f"bash {flag} run.sh {IDENT}", "x", run_in_background=True))

    def test_script_ignores_finished_and_ended_records(self):
        for event in ("finish", "ended"):
            with self.subTest(event=event):
                self.write(self.record, {"event": event, "id": IDENT})
                self.assertIsNone(self.decide(f"bash run.sh {IDENT}", "x", run_in_background=True))

    def test_script_fallback_preserves_direct_dispatch_decisions(self):
        script = f"bash run.sh {IDENT}"
        for redirect in (self.good, "> /l/wrong.log"):
            direct = gate_command(redirect=redirect)
            with self.subTest(redirect=redirect):
                self.assertEqual(self.decide(f"{script}; {direct}", run_in_background=True), self.decide(direct))
                self.assertEqual(self.decide(f"{script}; {direct}", "x", run_in_background=True),
                                 self.decide(direct, "x"))
        for unreadable in ("python3 -c 'import delegate_env.py'", "echo /p/delegate_env.py",
                           "python3 /p/delegate_env.py --unknown"):
            with self.subTest(unreadable=unreadable):
                self.assertIsNone(self.decide(f"{script}; {unreadable}", "x", run_in_background=True))

    def test_script_uses_bounded_label_and_never_accesses_script_path(self):
        record = dict(run_name_gate.ledger_record(IDENT), task="x" * 130)
        with mock.patch.object(run_name_gate, "ledger_record", return_value=record), \
                mock.patch.object(run_name_gate, "os") as gate_os, mock.patch("builtins.open") as open_file:
            self.assertEqual(self.decide(f"bash /a/run.sh {IDENT}", "x", run_in_background=True),
                             run_name_gate.MESSAGE +
                             " A call that does not start the run belongs in the foreground, or after the run has ended.")
        self.assertEqual(gate_os.mock_calls, [])
        open_file.assert_not_called()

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

    def test_wrapper_owned_log_still_requires_the_description_and_checks_redirects(self):
        command = gate_command(prefix=False, cap=True).replace(
            ' -- /bin/claude', ' --brief-file /synthetic/brief.txt --save-log -- /bin/claude'
        ).replace('"$(cat "$B")"', '{brief}')
        self.assertIsNone(self.decide(command))
        self.assertIn('Expected description:', self.decide(command, 'another label'))
        self.assertIn('Expected log:', self.decide(command + ' > /synthetic/wrong.log'))
        self.assertIn('Expected log:', self.decide(command + ' >&2'))
        self.assertIsNone(self.decide(command + ' 2>/synthetic/wrong.err'))
        self.assertIsNone(self.decide(command + ' ' + self.good))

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

    def test_old_label_is_denied_and_new_label_uses_the_install_from_the_open_start(self):
        self.write(dict(self.record, install="runner"), dict(self.record, id=OTHER, install="other"))
        expected = "▣ sol: PR 7 code review · runner · demo"
        command = gate_command(redirect=self.good)
        self.assertEqual(self.decide(command, "codex sol: demo PR 7 code review"), run_name_gate.MESSAGE +
                         f" Expected description: {expected}."
                         f" Expected log: .finolabs/logs/{IDENT}-pr-7-code-review.json or .log.")
        self.assertIsNone(self.decide(command, expected))
        self.assertIsNone(self.decide(gate_command(ident=MISSING), expected))
        self.assertIsNone(self.decide("echo done", "test: parser"))

    def test_gate_uses_the_route_for_gateway_and_subagent_labels(self):
        command = gate_command(redirect=self.good)
        self.write(dict(self.record, gateway=True, install="runner"))
        self.assertIsNone(self.decide(command, "▢ codex: PR 7 code review · runner · demo"))
        self.write(dict(self.record, agent="subagent", kind="review", coordinator="codex", install="runner"))
        self.assertIsNone(self.decide(command, "▣ sol: PR 7 code review · runner · demo"))

    def test_a_variable_descriptor_leaves_only_the_description_check(self):
        good = f'"/r/.finolabs/logs/{IDENT}-pr-7-code-review.json"'
        for opened in ("{fd}>/tmp/x", "{fd}>>/tmp/x", "{fd}</tmp/x", "{fd}>&1"):
            for redirect in (f"{opened} > {good}", f"> {good} {opened}", f"> /tmp/x.json {opened}"):
                with self.subTest(redirect=redirect):
                    command = gate_command(redirect=redirect)
                    self.assertIs(run_name_gate.dispatch(command)[1], Ellipsis)
                    self.assertIsNone(self.decide(command))
                    self.assertTrue(self.decide(command, "x").startswith(run_name_gate.MESSAGE))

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
        self.ledger.write_text(json.dumps(self.record) + "\n" + json.dumps(self.record)[:60])
        self.assertIsNone(self.decide(command, "x"))  # truncated line of that id
        self.write(dict(self.record, task=7))
        self.assertIsNone(self.decide(command, "x"))  # malformed record of that id

    def test_a_large_ledger_is_read_in_its_tail_only(self):
        command = gate_command()
        record = json.dumps(self.record) + "\n"
        row = json.dumps({"event": "finish", "id": OTHER, "note": "\u00e9" * 400}, ensure_ascii=False) + "\n"
        filler = row * (run_name_gate.LEDGER_LIMIT // len(row.encode()) + 2)
        self.ledger.write_text(filler + record, encoding="utf-8")
        self.assertIsNotNone(self.decide(command, "x"))  # open in the tail
        self.ledger.write_text(record + filler, encoding="utf-8")
        self.assertIsNone(self.decide(command, "x"))  # only before the tail
        # A cut inside a record of that id, or inside a character, drops that line and nothing else.
        for head in (record * 2, "\u00e9" * 200 + "\n"):
            tail = row * ((run_name_gate.LEDGER_LIMIT - len(record) - 60) // len(row.encode()))
            room = run_name_gate.LEDGER_LIMIT - len(tail.encode()) - len(record)
            pad = " " * (room - 41) + "\n"
            self.ledger.write_text(head + pad + tail + record, encoding="utf-8")
            self.assertIsNotNone(self.decide(command, "x"))
        # A line that starts exactly at the edge is left out, broken or not; one newline earlier it counts.
        room = " " * (run_name_gate.LEDGER_LIMIT - len(record) - 1) + "\n"
        self.ledger.write_text("{}\n" + record + room)
        self.assertIsNone(self.decide(command, "x"))
        self.ledger.write_text("{}\n" + record + room[1:])
        self.assertIsNotNone(self.decide(command, "x"))
        self.ledger.write_text(filler + "{broken\n" + record, encoding="utf-8")
        self.assertIsNone(self.decide(command, "x"))  # a malformed whole line still makes no decision
        self.ledger.write_text(filler + record, encoding="utf-8")
        self.ledger.chmod(0o620)
        self.assertIsNone(self.decide(command, "x"))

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
        cases = ({"task": "t" * 130}, {"task": "caf\u00e9"}, {"install": "caf\u00e9"},
                 {"task": "parser · test"}, {"install": "run▣"}, {"task": "parser\u00a0test"})
        for fields in cases:
            with self.subTest(fields=fields):
                self.write(dict(self.record, **fields))
                self.assertEqual(self.decide(gate_command(redirect=self.good), "x"), run_name_gate.MESSAGE +
                                 f" Expected log: .finolabs/logs/{IDENT}-pr-7-code-review.json or .log.")

    def run_main(self, stdin, environ=None):
        writes = []
        with mock.patch.object(os, "environ", {"CLAUDE_PLUGIN_ROOT": str(ROOT), **(environ or {})}), \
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

    def test_main_denies_wrong_direct_label_with_or_without_code_mode(self):
        event = json.dumps({"tool_name": "Bash", "tool_input": {
            "command": gate_command(redirect=self.good), "description": "x"}}).encode()
        without_code_mode = self.run_main(event)
        self.assertEqual(len(without_code_mode), 1)
        self.assertEqual(self.run_main(event, {"CLAUDE_CODE_EXPERIMENTAL_CODE_MODE": "1"}), without_code_mode)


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



if __name__ == "__main__":
    unittest.main()
