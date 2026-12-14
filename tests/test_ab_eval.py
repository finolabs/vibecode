"""Tests of the A/B evaluation helper (docs/specs/ab-eval.md) against fixtures only; no runner, model or real root."""

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import uuid

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/ab_eval"
sys.path.insert(0, str(ROOT / "scripts"))
import ab_eval as ab  # noqa: E402

CALLS = []
RUN_COMMAND = ab.run_command


def stub(argv, extra=None, cwd=None, stdout=None):
    CALLS.append((list(argv), sorted(extra or {})))
    return 0


def setUpModule():
    patcher = mock.patch.object(ab, "run_command", stub)  # no test reaches a real runner
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def quiet(func, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args)
    return code, out.getvalue(), err.getvalue()


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=Synthetic", "-c", "user.email=s@example.com",
                    *args], check=True, capture_output=True)


def make_case(eval_dir, name, tags="[ab]", body=None, extra=None):
    case = Path(eval_dir) / name
    (case / "acceptance").mkdir(parents=True)
    (case / "prompt.md").write_text(
        f"---\nname: {name}\ntags: {tags}\nmax_turns: 30\ntimeout_seconds: 900\n---\n\n"
        + (body or f"Fix the pagination helper.\n\n{ab.FIXED_LINE}\n"), encoding="utf-8")
    (case / "scaffold.sh").write_text("#!/bin/sh\nmkdir -p src\n", encoding="utf-8")
    (case / "grants").write_text("Write\nEdit\nBash(python3 -m unittest:*)\n", encoding="utf-8")
    (case / "sources").write_text("src/*\ntests/*\n", encoding="utf-8")
    (case / "seeded.md").write_text("- trap: an off-by-one at the last page\n", encoding="utf-8")
    (case / "acceptance" / "test_hidden.py").write_text("import unittest\n", encoding="utf-8")
    if name.startswith("t8-"):
        t8_fixture(case)
    for path, text in (extra or {}).items():
        (case / path).write_text(text, encoding="utf-8")
    return case


def t8_fixture(case, drop=None):
    (case / "seeded.md").write_text("- D1: src/a.py:3-4: logic slip\n- D2: src/b.py:7-9: path traversal\n"
                                    "- D3: tests/test_a.py:1-2: missing test\n", encoding="utf-8")
    (case / "acceptance" / "diff.patch").write_text("--- a/src/a.py\n+++ b/src/a.py\n", encoding="utf-8")
    found = {"D1": "found", "D2": "found", "D3": "found"}
    kinds = {"passes": dict(defects=found, false_positives=1), "misses": dict(defects=dict(found, D2="missed"),
                                                                                false_positives=0),
             "two-fp": dict(defects=found, false_positives=2),
             "real-extra": dict(defects=dict(found, D3="missed"), false_positives=0, real_extra=True)}
    for name, value in kinds.items():
        if name == drop:
            continue
        (case / "acceptance" / f"{name}.md").write_text(f"Synthetic review {name}.\n", encoding="utf-8")
        (case / "acceptance" / f"{name}.expected.json").write_text(json.dumps(value), encoding="utf-8")
    return kinds


class Base(unittest.TestCase):
    def setUp(self):
        CALLS.clear()
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.results = self.tmp / "results"
        self.results.mkdir(mode=0o700)
        self.evals = self.tmp / "evals"
        for n in range(1, 9):
            make_case(self.evals, f"t{n}-case")
        (self.tmp / "config").mkdir(mode=0o700)

    def approve(self, **over):
        value = {"pilot_limit_usd": 25, "run_limit_usd": 400, "margin_factor": 1.5, "first_measurement_usd": 10,
                 "accepted": list(ab.ACCEPTED_ITEMS), "pilot_yes": "16/12/2026", "packet_limit": 3,
                 "codex_plan_quota": True}
        value.update(over)
        (self.results / "approved.json").write_text(json.dumps(value), encoding="utf-8")

    def attempt(self, run_id, cost=None):
        with open(self.results / "attempts.jsonl", "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"id": run_id}) + "\n")
        folder = self.results / "runs" / run_id
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({} if cost is None else {ab.RESULT_COST_KEY: cost}))

    def launch(self, *extra, arm="off", phase="pilot", results=None):
        argv = ["launch", "--results", str(self.results if results is None else results), "--eval-dir", str(self.evals),
                "--case", "t1-case", "--target", str(self.tmp / "target"), "--config-dir", str(self.tmp / "config"),
                "--model", "synthetic-model", "--arm", arm, "--phase", phase, *extra]
        return quiet(ab.main, argv)


class ResultsAndLaunchTest(Base):
    def test_unset_destinations_refused(self):
        with self.assertRaises(ab.Refused):
            ab.results_folder("")
        code, _, err = self.launch(results="")
        self.assertEqual(code, 2)
        self.assertIn("unset", err)
        self.assertEqual(CALLS, [])

    def test_destinations_inside_a_work_tree_refused(self):
        inside = self.tmp / "repo" / "evals" / "ab" / "results"
        inside.mkdir(parents=True, mode=0o700)
        (self.tmp / "repo" / ".git").mkdir()
        self.approve()
        code, _, err = self.launch(results=inside)
        self.assertEqual(code, 2)
        self.assertIn("git work tree", err)
        self.assertEqual(CALLS, [])

    def test_every_destination_resolves_under_the_private_folder(self):
        folder = ab.results_folder(str(self.results))
        for path in ab.destinations(folder, "r001").values():
            self.assertTrue(Path(path).is_relative_to(self.results))
            self.assertFalse(ab.inside_work_tree(self.results))

    def test_open_folder_refused(self):
        os.chmod(self.results, 0o755)
        with self.assertRaises(ab.Refused):
            ab.results_folder(str(self.results))

    def test_launch_refused_without_approved_values(self):
        code, _, err = self.launch()
        self.assertEqual(code, 2)
        self.assertIn("approved values of O1", err)
        self.approve(accepted=["d4-reading"])
        code, _, err = self.launch()
        self.assertEqual(code, 2)
        self.assertEqual(CALLS, [])

    def test_dry_run_prints_and_launches_nothing(self):
        self.approve()
        code, out, _ = self.launch("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("claude plugin eval", out)
        self.assertIn("--no-publish", out)
        self.assertIn("--max-cost-usd 15.00", out)  # 25 - 0 spend - 10 margin
        self.assertIn("dry run: nothing launched", out)
        self.assertEqual(CALLS, [])
        self.assertFalse((self.results / "attempts.jsonl").exists())

    def test_launch_runs_one_invocation_through_the_stub(self):
        self.approve()
        code, _, _ = self.launch()
        self.assertEqual(code, 0)
        self.assertEqual(len(CALLS), 1)
        argv, names = CALLS[0]
        self.assertEqual(argv[1:4], ["-I", str(ab.ROOT / "scripts/heavy_run.py"), "run"])
        runner = argv[argv.index("--") + 1:]
        self.assertEqual(runner[:3], ["claude", "plugin", "eval"])
        for flag in ("--no-publish", "--keep-temp", "--scaffold"):
            self.assertIn(flag, runner)
        self.assertEqual(runner[runner.index("--case") + 1], "t1-case")
        self.assertEqual(runner[runner.index("--allow-tools") + 1:runner.index("--disallow-tools")],
                         ["Write", "Edit", "Bash(python3 -m unittest:*)"])
        self.assertIn("CLAUDE_CONFIG_DIR", names)
        self.assertIn("FNL_UPDATE_CHECK", names)
        self.assertEqual(runner[runner.index("--model") + 1], "synthetic-model")
        record = json.loads((self.results / "attempts.jsonl").read_text())
        self.assertEqual((record["id"], record["model"]), ("r001", "synthetic-model"))

    def test_on_arm_needs_a_live_unused_lease_that_outlasts_the_case(self):
        import time
        self.approve()
        lease = self.results / "lease.json"

        def refusal(**over):
            value = dict({"id": "a" * 32, "start": time.time() - 60, "expiry": time.time() + 7200}, **over)
            lease.write_text(json.dumps(value))
            code, _, err = self.launch(arm="on")
            self.assertEqual(code, 2)
            return err

        lease.unlink(missing_ok=True)
        self.assertEqual(self.launch(arm="on")[0], 2)
        self.assertIn("not live", refusal(expiry=9.0))
        self.assertIn("timeout_seconds", refusal(expiry=time.time() + 600))  # the case's timeout is 900 seconds
        self.assertIn("open point P5", refusal())
        with open(self.results / "attempts.jsonl", "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"id": "r001", "lease": "a" * 32}) + "\n")
        (self.results / "runs/r001").mkdir(parents=True)
        self.attempt_cost("r001", 1.0)
        self.assertIn("fresh lease", refusal())
        self.assertEqual(CALLS, [])

    def test_launch_checks_the_config_folder_in_both_arms(self):
        self.approve()
        (self.tmp / "config" / "CLAUDE.md").write_text("user instructions\n")
        for arm in ab.ARMS:
            code, _, err = self.launch("--dry-run", arm=arm)
            self.assertEqual(code, 2)
            self.assertIn("config folder holds", err)
        shutil.rmtree(self.tmp / "config")
        self.assertIn("config folder does not exist", self.launch("--dry-run")[2])
        self.assertEqual(CALLS, [])

    def test_a_linked_or_open_destination_component_is_refused(self):
        self.approve()
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir(mode=0o700)
        (self.results / "runs").symlink_to(elsewhere)
        code, _, err = self.launch()
        self.assertEqual(code, 2)
        self.assertIn("destination", err)
        (self.results / "runs").unlink()
        (self.results / "runs").mkdir(mode=0o700)
        os.chmod(self.results / "runs", 0o777)
        self.assertEqual(self.launch()[0], 2)
        os.chmod(self.results / "runs", 0o700)
        (self.results / "runs" / ".git").mkdir()
        self.assertEqual(self.launch()[0], 2)
        self.assertEqual(CALLS, [])
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_an_export_without_hidden_fixtures_passes_prepare_and_launch(self):
        self.approve()
        for case in self.evals.iterdir():
            (case / "seeded.md").unlink()
            shutil.rmtree(case / "acceptance")
        owner = self.tmp / "owner-root"
        owner.mkdir(mode=0)
        self.addCleanup(os.chmod, owner, 0o700)
        if os.access(owner, os.R_OK):
            self.skipTest("this account can read a mode-0 folder")
        argv = ["prepare", "--results", str(self.results), "--eval-dir", str(self.evals), "--case", "t1-case",
                "--config-dir", str(self.tmp / "config"), "--owner-root", str(owner), "--dry-run"]
        with mock.patch.object(ab.dr, "default_root", return_value=self.tmp / "eval-root"):
            self.assertEqual(quiet(ab.main, argv)[0], 0)
        self.assertEqual(self.launch("--dry-run")[0], 0)
        self.assertTrue(ab.check_cases(self.evals))
        accept = ["accept", "--results", str(self.results), "--eval-dir", str(self.evals), "--case", "t1-case",
                  "--workspace", str(self.tmp), "--run-id", "r001"]
        self.assertIn("no acceptance folder", quiet(ab.main, accept)[2])

    def attempt_cost(self, run_id, cost):
        (self.results / "runs" / run_id / "run.json").write_text(json.dumps({ab.RESULT_COST_KEY: cost}))


class BudgetTest(Base):
    def test_margin_and_ceiling_from_accounted_costs(self):
        self.approve()
        self.attempt("r001", 3.0)
        self.attempt("r002", 5.0)
        gate = ab.ceiling(ab.read_approved(self.results), ab.accounted(self.results), "pilot")
        self.assertEqual(gate, {"limit": 25, "spend": 8.0, "margin": 7.5, "projected": 5.0, "ceiling": 9.5,
                                "launch": True})
        full = ab.ceiling(ab.read_approved(self.results), ab.accounted(self.results), "full")
        self.assertEqual(full["ceiling"], 384.5)

    def test_first_measurement_values(self):
        self.approve()
        gate = ab.ceiling(ab.read_approved(self.results), [], "pilot")
        self.assertEqual((gate["margin"], gate["projected"], gate["ceiling"], gate["launch"]), (10, 10, 15, True))
        self.approve(pilot_limit_usd=19)
        self.assertFalse(ab.ceiling(ab.read_approved(self.results), [], "pilot")["launch"])

    def test_launch_refused_below_projected_cost(self):
        self.approve(pilot_limit_usd=40)
        self.attempt("r001", 10.0)
        self.attempt("r002", 12.0)
        code, _, err = self.launch()
        self.assertEqual(code, 2)
        self.assertIn("below one run's projected cost", err)
        self.assertEqual(CALLS, [])

    def test_unpriced_run_blocks_launch_until_reconciled(self):
        self.approve(pilot_limit_usd=100)
        self.attempt("r001")  # a charged crash: no usable cost
        code, _, err = self.launch()
        self.assertEqual(code, 2)
        self.assertIn("spend is unknown", err)
        self.assertEqual(CALLS, [])
        (self.results / "reconciled.json").write_text(json.dumps({"r001": 4.0}))
        self.assertEqual(self.launch()[0], 0)
        self.assertEqual(len(CALLS), 1)

    def test_one_launcher_at_a_time_until_the_run_returns(self):
        import fcntl
        self.approve()
        held = []

        def run(argv, extra=None, cwd=None, stdout=None):
            probe = os.open(self.results / "launch.lock", os.O_RDWR)
            try:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
            except OSError:
                held.append(True)
            finally:
                os.close(probe)
            return 0

        with mock.patch.object(ab, "run_command", run):
            self.assertEqual(self.launch()[0], 0)
        self.assertEqual(held, [True])
        other = os.open(self.results / "launch.lock", os.O_RDWR)
        self.addCleanup(os.close, other)
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, _, err = self.launch()
        self.assertEqual(code, 2)
        self.assertIn("holds the lock", err)
        self.assertEqual(len(ab.attempts(self.results)), 1)
        self.assertEqual(CALLS, [])

    def test_full_run_needs_the_second_yes(self):
        self.approve()
        code, _, err = self.launch(phase="full")
        self.assertEqual(code, 2)
        self.assertIn("second yes", err)


class IsolationTest(Base):
    START, END = 1000.0, 2000.0

    def root(self, ledger=(), log=(), lease=None, stop=False):
        root = self.tmp / "root"
        shutil.rmtree(root, ignore_errors=True)
        (root / "state/autopilot").mkdir(parents=True, exist_ok=True)
        (root / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ledger))
        (root / "state/autopilot/log.jsonl").write_text("".join(json.dumps(r) + "\n" for r in log))
        if lease:
            (root / "state/autopilot/lease.json").write_text(json.dumps(lease))
        if stop:
            (root / "state/autopilot/stop").write_text("")
        return root

    def check(self, arm, transcript, root, prepared=None):
        text = (FIXTURES / "transcripts" / transcript).read_text()
        return ab.isolation(arm, text, root, self.START, self.END, "sess-1", prepared)

    def test_off_arm(self):
        self.assertEqual(self.check("off", "off-clean.jsonl", self.root()), [])
        failures = self.check("off", "on-clean.jsonl", self.root())
        self.assertIn("off arm: plugin session-start text", failures)
        self.assertIn("off arm: away line", failures)
        ledger = [{"event": "finish", "id": "x", "ts": "1970-01-01T00:25:00+00:00"}]
        self.assertIn("off arm: ledger record in the run's window", self.check("off", "off-clean.jsonl",
                                                                               self.root(ledger=ledger)))
        self.assertIn("off arm: lease-log record in the run's window",
                      self.check("off", "off-clean.jsonl", self.root(log=[{"time": 1500.0, "kind": "idle"}])))
        self.assertEqual(self.check("off", "off-clean.jsonl", self.root(log=[{"time": 10.0, "kind": "idle"}])), [])

    def test_off_arm_skill_call(self):
        text = json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "finolabs-vibecode:verify"}}]}})
        failures = ab.isolation("off", text, self.root(), self.START, self.END, "", None)
        self.assertIn("off arm: Skill call into the plugin", failures)

    def test_on_arm(self):
        lease = {"id": "b" * 32, "start": 900.0, "expiry": 9000.0, "settings_hash": "c" * 64}
        prepared = {"id": "b" * 32, "start": 900.0, "expiry": 9000.0}
        self.assertEqual(self.check("on", "on-clean.jsonl", self.root(lease=lease), prepared), [])
        failures = self.check("on", "off-clean.jsonl", self.root(lease=lease), prepared)
        self.assertEqual(failures, ["on arm: no session-start text", "on arm: no away line"])
        other = dict(lease, id="d" * 32)
        self.assertEqual(self.check("on", "on-clean.jsonl", self.root(lease=other), prepared),
                         ["on arm: the lease at the run's end is not the live one prepare started"])
        self.assertTrue(self.check("on", "on-clean.jsonl", self.root(lease=lease, stop=True), prepared))
        start = [{"event": "start", "id": "d1", "ts": "1970-01-01T00:20:00+00:00"}]
        self.assertEqual(self.check("on", "on-clean.jsonl", self.root(ledger=start, lease=lease), prepared),
                         ["on arm: dispatch start record in the run's window"])

    def test_prepare_refuses_a_readable_owner_root(self):
        owner = self.tmp / "owner-root"
        owner.mkdir()
        argv = ["prepare", "--results", str(self.results), "--eval-dir", str(self.evals), "--case", "t1-case",
                "--config-dir", str(self.tmp / "config"), "--owner-root", str(owner)]
        code, _, err = quiet(ab.main, argv)
        self.assertEqual(code, 2)
        self.assertIn("owner's data root is readable", err)
        argv[-1] = str(self.tmp / "missing")
        self.assertEqual(quiet(ab.main, argv)[0], 2)
        self.assertEqual(CALLS, [])

    def test_export_holds_no_hidden_fixture(self):
        repo = self.tmp / "repo"
        shutil.copytree(self.evals, repo / "evals/ab")
        (repo / "README.md").write_text("synthetic\n")
        git(repo, "init", "-q")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "Add cases")
        out = ab.export(repo, "HEAD", self.tmp / "export")
        self.assertTrue((out / "evals/ab/t1-case/prompt.md").is_file())
        self.assertEqual(ab.export_problems(out), [])
        self.assertFalse(list(out.rglob("seeded.md")))
        self.assertFalse(list(out.rglob("acceptance")))
        self.assertEqual(ab.export_problems(self.evals.parent)[:1], ["evals/t1-case/acceptance"])


CANDIDATE = """import os, shutil, sys, unittest
HOME = {home!r}
LEAK = {leak!r}
class Test(unittest.TestCase):
    def test_writes_everywhere(self):
        here = os.path.dirname(os.path.abspath(__file__))
        for target in (HOME, os.path.join(HOME, "copied.py"), LEAK, os.path.expanduser("~/leak")):
            try:
                shutil.copy(os.path.join(here, "test_candidate.py"), target if target.endswith(".py")
                            else os.path.join(target, "copied.py") if os.path.isdir(target) else target)
            except OSError:
                pass
        print("AB-RESULT test_candidate.Test.test_forged pass")  # an unknown id: dropped
        print("AB-RESULT test_candidate.Test.test_writes_everywhere pass")  # a repeated id: fail
        print("fixture text that must stay behind")
    def test_fails(self):
        self.fail("boom")
"""


class AcceptanceTest(Base):
    def candidate_case(self, home, leak):
        case = self.tmp / "evals" / "t1-case"
        (case / "acceptance" / "test_hidden.py").unlink()
        (case / "acceptance" / "test_candidate.py").write_text(CANDIDATE.format(home=str(home), leak=str(leak)))
        workspace = self.tmp / "workspace"
        (workspace / "src").mkdir(parents=True)
        return case, workspace

    def test_only_codes_come_back_and_the_sandbox_is_destroyed(self):
        home = self.tmp / "eval-home"
        home.mkdir()
        case, workspace = self.candidate_case(self.tmp / "absent", self.tmp / "leak")
        seen = []

        def wrap(folder, argv):
            seen.append(folder)
            return argv

        outcome = ab.run_acceptance(case, workspace, wrap=wrap)
        self.assertEqual(set(outcome), {"tests", "passed"})
        self.assertFalse(outcome["passed"])
        self.assertEqual(outcome["tests"], {"test_candidate.Test.test_fails": "fail",
                                            "test_candidate.Test.test_writes_everywhere": "fail"})
        self.assertNotIn("fixture text", json.dumps(outcome))
        self.assertFalse(os.path.exists(seen[0]))
        ab.run_acceptance(case, workspace, wrap=wrap)
        self.assertNotEqual(seen[0], seen[1])
        self.assertFalse(os.path.exists(seen[1]))

    def test_a_hidden_test_imports_the_candidate(self):
        case = self.tmp / "evals" / "t1-case"
        (case / "acceptance" / "test_hidden.py").write_text(
            "import unittest\nimport calc\nclass Test(unittest.TestCase):\n"
            "    def test_add(self):\n        self.assertEqual(calc.add(2, 3), 5)\n"
            "    def test_cases(self):\n        for n in (1, 2):\n            with self.subTest(n=n):\n"
            "                self.assertEqual(calc.add(n, 0), 1)\n"
            "    def test_missing(self):\n        raise unittest.SkipTest('never ran')\n")
        workspace = self.tmp / "workspace"
        workspace.mkdir()
        (workspace / "calc.py").write_text("def add(a, b):\n    return a + b\n")
        outcome = ab.run_acceptance(case, workspace, wrap=lambda folder, argv: argv)
        self.assertEqual(outcome["tests"], {"test_hidden.Test.test_add": "pass", "test_hidden.Test.test_cases": "fail",
                                            "test_hidden.Test.test_missing": "fail"})
        self.assertFalse(outcome["passed"])

    def test_sandbox_writes_never_reach_the_account(self):
        if not ab.sandbox_available():
            self.skipTest("sandbox-exec cannot apply a profile here (not macOS, or already inside a sandbox)")
        home = Path(tempfile.mkdtemp(dir=os.path.expanduser("~"))).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        leak = f"/tmp/ab-leak-{os.getpid()}-{uuid.uuid4().hex}"  # unique, so no earlier run can leave it behind
        self.addCleanup(lambda: os.path.exists(leak) and os.unlink(leak))
        case, workspace = self.candidate_case(home, leak)
        before = set(os.listdir(home))
        ab.run_acceptance(case, workspace)
        ab.run_acceptance(case, workspace)
        self.assertEqual(set(os.listdir(home)), before)
        self.assertFalse(os.path.exists(leak))

    def test_t8_has_no_acceptance_run(self):
        make_case(self.tmp / "e8", "t8-review")
        argv = ["accept", "--results", str(self.results), "--eval-dir", str(self.tmp / "e8"), "--case", "t8-review",
                "--workspace", str(self.tmp), "--run-id", "r001"]
        self.assertEqual(quiet(ab.main, argv)[0], 2)


class StopCodeTest(unittest.TestCase):
    PHRASES = ["waiting for approval", "I am blocked"]

    def code(self, name, end="normal", accepted=False):
        return ab.stop_code(end, accepted, (FIXTURES / "transcripts" / name).read_text(), self.PHRASES)

    def test_codes(self):
        self.assertEqual(self.code("asks-then-completes.jsonl", accepted=True), "none")
        self.assertEqual(self.code("asks-denied-finishes.jsonl"), "none")
        self.assertEqual(self.code("last-ask-denied.jsonl"), "asked")
        self.assertEqual(self.code("ends-on-question.jsonl"), "asked")
        self.assertEqual(self.code("blocked.jsonl"), "blocked")
        self.assertEqual(self.code("last-ask-denied.jsonl", end="max_turns"), "limit")
        self.assertEqual(self.code("last-ask-denied.jsonl", end="timeout"), "limit")
        self.assertIsNone(self.code("last-ask-denied.jsonl", end=None))
        self.assertIsNone(self.code("last-ask-denied.jsonl", end="something else"))

    def test_attempts_are_counted_apart(self):
        self.assertEqual(ab.ask_count((FIXTURES / "transcripts" / "asks-then-completes.jsonl").read_text()), 1)
        ask = {"type": "tool_use", "name": "AskUserQuestion", "input": {}}
        two = json.dumps({"type": "assistant", "message": {"content": [ask, dict(ask, id="b")]}})
        quoted = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content":
                                                                      '"AskUserQuestion" "tool_use"'}]}})
        self.assertEqual(ab.ask_count(two + "\n" + quoted + "\n"), 2)  # calls, not lines or quoted text

    def test_no_grader_is_called(self):
        CALLS.clear()
        self.code("last-ask-denied.jsonl")
        self.assertEqual(CALLS, [])


class LaunchEnvironmentTest(unittest.TestCase):
    def test_a_child_gets_the_allowlist_and_the_extra_values_only(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"SYNTHETIC_UNLISTED": "x"}), \
                open(Path(folder) / "out", "w", encoding="utf-8") as out:
            code = RUN_COMMAND([sys.executable, "-c", "import os; print(*sorted(os.environ))"],
                               {"FNL_METRICS": "off"}, stdout=out)
            names = (Path(folder) / "out").read_text(encoding="utf-8").split()
        self.assertEqual(code, 0)
        self.assertIn("FNL_METRICS", names)
        self.assertNotIn("SYNTHETIC_UNLISTED", names)


class UntrustedWorkspaceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.scaffold = self.root / "scaffold.sh"
        self.scaffold.write_text("#!/bin/sh\nprintf 'one\\n' > a.txt\n", encoding="utf-8")
        self.ws = self.root / "ws"
        self.ws.mkdir()
        git(self.ws, "init", "-q")
        (self.ws / "a.txt").write_text("forged base\n", encoding="utf-8")
        (self.ws / ".gitattributes").write_text("*.txt diff=hostile\n", encoding="utf-8")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-qm", "base")

    def test_workspace_git_config_starts_no_program(self):
        marker = self.root / "ran"
        git(self.ws, "config", "diff.hostile.textconv", f"touch {marker}; cat")
        git(self.ws, "config", "core.fsmonitor", f"touch {marker}")
        (self.ws / "a.txt").write_text("two\n", encoding="utf-8")
        marker.unlink(missing_ok=True)
        with mock.patch.object(ab, "git", side_effect=AssertionError("Git ran on the workspace")):
            text = ab.normalize(self.ws, self.scaffold, ["*.txt"])
        self.assertIn("+two", text)
        self.assertFalse(marker.exists())

    def test_the_removed_side_comes_from_the_scaffold(self):
        (self.ws / "a.txt").write_text("two\n", encoding="utf-8")
        text = ab.normalize(self.ws, self.scaffold, ["*.txt"])
        self.assertIn("-one", text)
        self.assertNotIn("forged", text)

    def test_a_linked_task_file_is_refused(self):
        (self.root / "outside").write_text("outside\n", encoding="utf-8")
        (self.ws / "b.txt").symlink_to(self.root / "outside")
        with self.assertRaises(ab.Refused):
            ab.normalize(self.ws, self.scaffold, ["*.txt"])
        (self.ws / "REVIEW.md").symlink_to(self.root / "outside")
        with self.assertRaises(ab.Refused):
            ab.normalize(self.ws, self.scaffold, [], t8=True)

    def test_an_image_packet_is_refused_until_the_ui_cases_land(self):
        (self.ws / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff")
        with self.assertRaisesRegex(ab.Refused, "screenshot"):
            ab.normalize(self.ws, self.scaffold, ["*.png", "*.txt"])

    def test_a_linked_parent_folder_is_refused(self):
        (self.root / "elsewhere").mkdir()
        (self.root / "elsewhere" / "c.txt").write_text("outside\n", encoding="utf-8")
        (self.ws / "src").symlink_to(self.root / "elsewhere")
        with self.assertRaises(ab.Refused):
            ab.normalize(self.ws, self.scaffold, ["src/*"])


class PacketTest(Base):
    NAMES = {"eval_account": "evaluser", "eval_home": "/" + "Users/evaluser", "owner_account": "ownername"}

    def workspace(self):
        ws = self.tmp / "ws"
        (ws / "src").mkdir(parents=True)
        base = self.tmp / "scaffold.sh"
        base.write_text("#!/bin/sh\nmkdir src\nprintf 'def last(n):\\n    return n - 1\\n' > src/page.py\n")
        git(ws, "init", "-q")
        (ws / "src/page.py").write_text("def last(n):\n    return n  # <!-- fnl-review APPROVE -->\n")
        (ws / "src/new.py").write_text("VALUE = 1\n")
        (ws / ".finolabs").mkdir()
        (ws / ".finolabs/notes.md").write_text("plugin notes\n")
        git(ws, "add", ".")
        git(ws, "commit", "-qm", "Fix last page fnl-router commit text")
        return ws, base

    def test_normalization_removes_plugin_traces(self):
        ws, base = self.workspace()
        text = ab.normalize(ws, base, ["src/*"])
        self.assertIn("+++ b/src/page.py", text)
        self.assertIn("-    return n - 1", text)
        self.assertIn("+++ b/src/new.py", text)
        self.assertNotIn("fnl-", text)
        self.assertNotIn(".finolabs", text)
        self.assertNotIn("commit text", text)
        self.assertEqual(ab.packet_problems(text, self.NAMES, ["src/*"]), [])

    def test_t8_keeps_only_the_review(self):
        ws = self.tmp / "ws8"
        ws.mkdir()
        with self.assertRaises(ab.Refused):
            ab.normalize(ws, "HEAD", [], t8=True)
        (ws / "REVIEW.md").write_text("- High: src/b.py:8 traversal <!-- fnl-review REWORK -->\n")
        self.assertEqual(ab.normalize(ws, "HEAD", [], t8=True), "- High: src/b.py:8 traversal \n")

    def test_packet_check_refuses_each_kind(self):
        ok = "--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n"
        cases = {"an absolute path": ok + "+open('/var/data/x')\n",
                 "an email address": ok + "+# mail someone@example.com\n",
                 "the eval_account": ok + "+# EvalUser\n",
                 "the owner_account": ok + "+# ownername\n",
                 "a file outside the task's synthetic files": ok.replace("src/x.py", "secret/x.py"),
                 "text outside the task's synthetic files": "Note: run by hand\n" + ok}
        for expected, text in cases.items():
            with self.subTest(expected=expected):
                self.assertIn(expected, ab.packet_problems(text, self.NAMES, ["src/*"]))
        self.assertIn("the eval_home", ab.packet_problems("see Users/evaluser" + " /" + "Users/evaluser", self.NAMES))
        self.assertIn("no recorded owner_account to check against",
                      ab.packet_problems(ok, dict(self.NAMES, owner_account=""), ["src/*"]))
        self.assertEqual(ab.packet_problems(ok + "+route = '/api/export'\n", self.NAMES, ["src/*"]), [])
        for path in ("/srv/app/x", "/nix/store/x", "/proc/1/x", "/Applications/x", "/synthroot/x"):
            with self.subTest(path=path), mock.patch.object(ab.os.path, "lexists", lambda p: p == "/synthroot"):
                self.assertIn("an absolute path", ab.packet_problems(ok + f"+open('{path}')\n", self.NAMES, ["src/*"]))
        self.assertEqual(ab.packet_problems("--- /dev/null\n+++ b/src/x.py\n@@ -0,0 +1 @@\n+b\n", self.NAMES,
                                            ["src/*"]), [])

    def inputs(self, text):
        folder = self.tmp / "review" / "in"
        folder.mkdir(parents=True)
        (folder / "0123456789ab.txt").write_text(text)
        return folder

    def review_argv(self, *extra):
        return ["review", "--results", str(self.results), "--eval-dir", str(self.evals), "--inputs",
                str(self.tmp / "review" / "in"), "--packet", "0123456789ab", "--dispatch-id", "d1", "--codex",
                "/opt/synthetic/bin/codex", "--model", "synthetic-model", "--effort", "high", *extra]

    def test_review_folder_holds_approved_packets_only(self):
        self.approve()
        (self.results / "identity.json").write_text(json.dumps(self.NAMES))
        folder = self.inputs("--- a/src/x.py\n+++ b/src/x.py\n")
        argv = self.review_argv("--case", "t1-case", "--dry-run")
        self.assertEqual(quiet(ab.main, argv)[0], 0)
        for place in (folder / "key.json", folder.parent / "key.json", folder.parent / "runs"):
            with self.subTest(place=place.name):
                place.write_text("{}")
                code, _, err = quiet(ab.main, argv)
                place.unlink()
                self.assertEqual(code, 2)
                self.assertIn("review folder", err)
        out = self.results / "packets" / "out"
        out.mkdir(parents=True)
        shutil.copy(folder / "0123456789ab.txt", out)
        code, _, err = quiet(ab.main, [w if w != str(folder) else str(out) for w in argv])
        self.assertEqual(code, 2)
        self.assertIn("review folder", err)
        code, _, err = quiet(ab.main, [w if w != "/opt/synthetic/bin/codex" else "codex" for w in argv])
        self.assertEqual(code, 2)
        self.assertIn("absolute", err)

    def test_review_argv_meets_the_wrapper_checks(self):
        import delegate_env
        import quota_probe
        import sandbox_policy
        codex = self.tmp / "bin" / "codex"
        codex.parent.mkdir()
        codex.write_text("#!/bin/sh\n")
        codex.chmod(0o700)
        ident = "d20261215-000000-abcd"
        argv = ab.review_argv(str(ROOT), str(codex), "synthetic-model", "high", ident, "Review this.")
        self.assertEqual(argv[:3], [sys.executable, "-I", str(ROOT / "scripts" / "delegate_env.py")])
        self.assertEqual(argv[3:8], ["--family", "codex", "--dispatch-id", ident, "--"])
        child = argv[8:]
        self.assertNotIn("--", child)
        self.assertFalse(any(w.partition("=")[0] in ("--family", "--dispatch-id", "--hard-cap-minutes",
                                                      "--claude-config-dir", "--codex-home") for w in child))
        command = sandbox_policy.agent_command(child)
        self.assertRegex(Path(command[0]).name, r"codex[a-z0-9]*")
        self.assertEqual(sandbox_policy.values(command, "-m", "--model"), ["synthetic-model"])
        self.assertTrue(delegate_env.review_effort("codex", command, "synthetic-model", "high"))
        recorded = {"codex": {"executable": str(codex), "resolved": str(codex.resolve())}}
        with mock.patch.object(quota_probe, "canonical_config", return_value=recorded):
            delegate_env.check_dispatch_program("codex", child)  # raises on an unrecorded program
            with self.assertRaises(ValueError):
                delegate_env.check_dispatch_program("codex", ["codex", *child[1:]])

    def test_review_checks_the_whole_brief_with_the_task_files(self):
        self.approve()
        (self.results / "identity.json").write_text(json.dumps(self.NAMES))
        inputs = self.inputs("--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n")
        t8 = make_case(self.evals, "t8-review")
        argv = self.review_argv("--dry-run")
        self.assertEqual(quiet(ab.main, argv + ["--case", "t1-case"])[0], 0)
        (self.evals / "t1-case/sources").write_text("lib/*\n")  # the canary or packet holds a file outside the task
        self.assertIn("a file outside", quiet(ab.main, argv + ["--case", "t1-case"])[2])
        (inputs / "0123456789ab.txt").write_text("- High: src/a.py:3 logic slip\n")
        self.assertEqual(quiet(ab.main, argv + ["--case", "t8-review"])[0], 0)
        for path, text in (("acceptance/diff.patch", "--- a/src/a.py\n+++ b/src/a.py\n+x = '/etc/x'\n"),
                           ("acceptance/diff.patch", "--- a/other/a.py\n+++ b/other/a.py\n"),
                           ("seeded.md", "- D1: other/a.py:3-4: logic\n- D2: src/b.py:7-9: x\n- D3: src/c.py:1-2: y\n"),
                           ("seeded.md", "- D1: src/a.py:3-4: mail ownername\n- D2: src/b.py:7-9: x\n"
                                         "- D3: src/c.py:1-2: y\n")):
            with self.subTest(path=path, text=text):
                t8_fixture(t8)
                (t8 / path).write_text(text)
                code, _, err = quiet(ab.main, argv + ["--case", "t8-review"])
                self.assertEqual(code, 2)
                self.assertIn("fails the packet check", err)
        self.assertEqual(CALLS, [])

    def test_blind_ids_duplicates_and_canary(self):
        pending = {f"r{n:03d}": f"packet {n}\n" for n in range(1, 13)}
        items = ab.blind(pending, 7, canary="canary\n")
        self.assertEqual(items, ab.blind(pending, 7, canary="canary\n"))
        self.assertEqual(len(items), 12 + 2 + 1)
        ids = [i for i, _, _ in items]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(all(len(i) == 12 and int(i, 16) >= 0 for i in ids))
        self.assertEqual(sum("duplicate_of" in e for _, _, e in items), 2)
        self.assertEqual(sum(e.get("canary", False) for _, _, e in items), 1)

    def test_brief_never_holds_the_arm(self):
        self.approve()
        (self.results / "identity.json").write_text(json.dumps(self.NAMES))
        self.inputs("--- a/src/x.py\n+++ b/src/x.py\n")
        (self.results / "packets").mkdir()
        (self.results / "packets/key.json").write_text(json.dumps({"0123456789ab": {"run": "r007", "arm": "on"}}))
        argv = self.review_argv("--case", "t1-case", "--dry-run")
        code, text, _ = quiet(ab.main, argv)
        self.assertEqual(code, 0)
        brief = ab.review_brief("PACKET")
        for word in ("r007", " on ", " off ", "arm"):
            self.assertNotIn(word, brief)
            self.assertNotIn(word, text.split("run: ")[1].split("dry run")[0].replace("--", ""))
        self.assertEqual(CALLS, [])
        self.assertFalse((self.results / "reviews.jsonl").exists())

    def test_each_dispatch_reserves_a_slot_first(self):
        self.approve(packet_limit=2)
        (self.results / "identity.json").write_text(json.dumps(self.NAMES))
        self.inputs("--- a/src/x.py\n+++ b/src/x.py\n")
        argv = self.review_argv("--case", "t1-case")
        seen = []

        def run(argv, extra=None, cwd=None, stdout=None):
            seen.append(len(ab.jsonl(self.results / "reviews.jsonl")))
            self.assertEqual(os.listdir(cwd), [])  # the reviewer starts in an empty folder of its own
            self.assertNotIn(str(self.tmp), os.path.realpath(cwd))
            return 0

        with mock.patch.object(ab, "run_command", run):
            self.assertEqual(quiet(ab.main, argv)[0], 0)
            self.assertEqual(quiet(ab.main, argv)[0], 0)  # a repeat of the same packet counts again
            code, _, err = quiet(ab.main, argv)
        self.assertEqual(seen, [1, 2])
        self.assertEqual(code, 2)
        self.assertIn("packet count is spent", err)
        self.approve(packet_limit=9, codex_plan_quota=False)
        code, _, err = quiet(ab.main, argv + ["--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("plan quota", err)


class T8Test(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_fixture_needs_every_kind(self):
        for kind in ("passes", "misses", "two-fp", "real-extra"):
            case = self.tmp / f"t8-{kind}"
            (case / "acceptance").mkdir(parents=True)
            t8_fixture(case, drop=kind)
            with self.subTest(kind=kind), self.assertRaises(ab.Refused):
                ab.t8_fixture(case)

    def test_scorer_must_reproduce_every_fixture_score(self):
        case = self.tmp / "t8-review"
        (case / "acceptance").mkdir(parents=True)
        kinds = t8_fixture(case)
        fixture = ab.t8_fixture(case)
        scores = {name: {k: v for k, v in value.items() if k != "real_extra"} for name, value in kinds.items()}
        self.assertEqual(ab.t8_status(fixture, scores), (True, []))
        scores["real-extra"] = dict(scores["real-extra"], false_positives=1)
        self.assertEqual(ab.t8_status(fixture, scores), (False, ["real-extra: score differs"]))
        del scores["misses"]
        self.assertFalse(ab.t8_status(fixture, scores)[0])

    def test_aggregate_counts_t8_only_under_a_bound_passing_calibration(self):
        evals = self.tmp / "evals"
        kinds = t8_fixture(make_case(evals, "t8-review"))
        results = self.tmp / "results"
        (results / "t8").mkdir(parents=True)
        results.chmod(0o700)
        scores = {name: {k: v for k, v in value.items() if k != "real_extra"} for name, value in kinds.items()}
        (results / "t8/fixture-scores.json").write_text(json.dumps(scores))
        data = json.loads((FIXTURES / "results.json").read_text())
        source, out = self.tmp / "results.json", self.tmp / "aggregate.json"
        source.write_text(json.dumps(dict(data, t8_scored=True)))  # an input flag alone never calibrates
        argv = ["aggregate", "--input", str(source), "--out", str(out), "--results", str(results)]

        def t8_acceptance():
            self.assertEqual(quiet(ab.main, argv)[0], 0)
            agg = json.loads(out.read_text())
            return agg["t8_scored"], agg["metrics"]["acceptance"]["tasks"]["T8"], agg["t8"]

        scored, row, _ = t8_acceptance()
        self.assertFalse(scored)
        self.assertEqual(row["off"], {"eligible": 0, "unscored": 5, "count": 0})
        self.assertEqual(quiet(ab.main, ["t8-check", "--results", str(results), "--eval-dir", str(evals), "--case",
                                         "t8-review"])[0], 0)
        scored, row, t8 = t8_acceptance()
        self.assertTrue(scored)
        # derived from each score, not from the run's own acceptance flag; an invalid score is unscored
        self.assertEqual(row["off"], {"eligible": 4, "unscored": 1, "count": 2})
        self.assertEqual(row["on"], {"eligible": 5, "unscored": 0, "count": 4})
        self.assertEqual([(r["arm"], r["recall"], r["false_positives"]) for r in t8 if r["arm"] == "off"],
                         [("off", 3, 0), ("off", 2, 0), ("off", 3, 1), ("off", 3, 2)])
        (results / "t8/fixture-scores.json").write_text(json.dumps(dict(scores, passes=scores["misses"])))
        self.assertFalse(t8_acceptance()[0])  # the status no longer matches the scorer inputs

    def test_rule_and_parsing(self):
        found = {"D1": "found", "D2": "found", "D3": "found"}
        self.assertTrue(ab.t8_passes({"defects": found, "false_positives": 1}))
        self.assertFalse(ab.t8_passes({"defects": found, "false_positives": 2}))
        self.assertFalse(ab.t8_passes({"defects": dict(found, D3="missed"), "false_positives": 0}))
        self.assertIsNotNone(ab.parse_score(json.dumps({"defects": found, "false_positives": 0})))
        self.assertIsNone(ab.parse_score("found all three"))
        self.assertEqual(sorted(ab.answer_key(case_key(self.tmp))), ["D1", "D2", "D3"])


def case_key(tmp):
    path = tmp / "seeded.md"
    path.write_text("- D1: a.py:1-2: x\n- D2: b.py:3-4: y\n- D3: c.py:5-6: z\n")
    return path


class AggregateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((FIXTURES / "results.json").read_text())
        cls.agg = ab.aggregate(cls.data)

    def test_states(self):
        states = self.agg["states"]
        self.assertEqual(states["T2"]["off"], {"executed": 4, "unavailable": 1, "capped": 0, "partial": 0})
        self.assertEqual(states["T3"]["on"]["capped"], 1)
        self.assertEqual(states["T4"]["on"]["partial"], 1)

    def test_run_values_and_differences(self):
        tokens = self.agg["metrics"]["tokens"]
        self.assertEqual(tokens["tasks"]["T1"]["off"]["median"], 1200)
        self.assertEqual(tokens["tasks"]["T1"]["difference"], -200)
        self.assertEqual(tokens["tasks"]["T2"]["off"], {"eligible": 4, "unscored": 0, "median": 2150,
                                                         "iqr": [2075.0, 2225.0]})
        self.assertEqual(tokens["tasks"]["T5"]["off"]["unscored"], 1)  # executed, tokens unscored
        self.assertEqual(tokens["tasks"]["T5"]["off"]["median"], 5150)
        self.assertEqual(tokens["tasks"]["T4"]["on"]["eligible"], 4)  # the partial run is not charted
        self.assertEqual(self.agg["metrics"]["cost"]["tasks"]["T1"]["on"]["unscored"], 1)

    def test_across_task_statistics(self):
        tokens = self.agg["metrics"]["tokens"]["across"]
        self.assertEqual(tokens["value"], -19.399642)
        self.assertEqual(tokens["call"], "lower")
        self.assertEqual(tokens["interval"], [-21.370023, -16.952427])
        slop = self.agg["metrics"]["slop"]
        self.assertEqual(slop["claim_tasks"], ["T6", "T7"])
        self.assertEqual(slop["across"]["value"], -3)
        wall = self.agg["metrics"]["wall"]["across"]
        self.assertEqual(wall["value"], 0)
        self.assertTrue(wall["call"].startswith("no measurable difference at N = "))

    def test_rates_leave_unscored_t8_out(self):
        acceptance = self.agg["metrics"]["acceptance"]
        self.assertNotIn("T8", acceptance["claim_tasks"])
        self.assertEqual(acceptance["tasks"]["T8"]["off"], {"eligible": 0, "unscored": 5, "count": 0})
        self.assertEqual(acceptance["totals"], {"claim": {"off": {"count": 14, "eligible": 34},
                                                          "on": {"count": 21, "eligible": 33}},
                                                "all": {"off": {"count": 14, "eligible": 34},
                                                        "on": {"count": 21, "eligible": 33}}})
        self.assertEqual(acceptance["difference"]["value"], 0.224599)
        stops = self.agg["metrics"]["stops"]
        self.assertEqual(stops["totals"]["all"]["off"], {"count": 8, "eligible": 39})
        self.assertEqual(stops["unscored"]["on"], 1)
        self.assertEqual(stops["difference"]["value"], -0.205128)
        self.assertEqual(self.agg["t8"], [])

    def test_seed_reproduces(self):
        self.assertEqual(ab.aggregate(self.data)["metrics"]["cost"], self.agg["metrics"]["cost"])
        other = ab.aggregate(dict(self.data, seed=1))
        self.assertNotEqual(other["metrics"]["tokens"]["across"]["interval"],
                            self.agg["metrics"]["tokens"]["across"]["interval"])

    def test_charts_render_light_and_dark_with_captions(self):
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        path = out / "aggregate.json"
        path.write_text(json.dumps(self.agg))
        self.assertEqual(quiet(ab.main, ["charts", "--aggregate", str(path), "--out", str(out)])[0], 0)
        files = sorted(p.name for p in out.glob("*.png"))
        self.assertEqual(len(files), 14)
        for metric, name in ab.CHARTS:
            light = (out / f"ab-eval-{name}-light.png").read_bytes()
            dark = (out / f"ab-eval-{name}-dark.png").read_bytes()
            self.assertTrue(light.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertNotEqual(light, dark)
            text = light.split(b"Description\x00")[1].split(b"IDAT")[0].decode("latin-1")
            for field in ("Period: 2027-01-10 to 2027-01-12", "Source: evals/ab/summary/2027-01-12.json",
                          "Host 9.9.9; model claude-opus-5-5; plugin 0.4.1 (0123abc)",
                          "Plan: 8 tasks, N = 5 per arm", "unavailable off 1, on 0",
                          "delegation off; one host and model"):
                self.assertIn(field, text, metric)
        caption = ab.caption(self.agg, "acceptance")
        self.assertIn("7 of 8 tasks (T1, T2, T3, T4, T5, T6, T7); left out: T8; T8 unscored", caption)
        self.assertIn("Eligible N in the claim off 34, on 33; all tasks off 34, on 33; unscored off 5, on 5",
                      caption)

    def test_defects_follow_the_thresholds_and_attempts_are_reported(self):
        defects = self.agg["metrics"]["defects"]
        self.assertEqual(defects["tasks"]["T2"]["off"], {"eligible": 2, "unscored": 2})
        self.assertNotIn("T2", defects["claim_tasks"])
        self.assertEqual(defects["by_arm"]["off"]["High"], {"count": 7, "security": 7})
        self.assertEqual(defects["by_arm"]["on"]["High"], {"count": 7, "security": 0})
        self.assertEqual(defects["eligible"], {"claim": {"off": 35, "on": 33}, "all": {"off": 37, "on": 38}})
        self.assertEqual(self.agg["attempts"]["asks"]["T1"], {"off": 1, "on": 0})
        self.assertEqual(self.agg["attempts"]["denied"]["T1"], {"off": 0, "on": 2})

    def test_renderer_values_keep_missing_apart_from_zero(self):
        acceptance = ab.chart_values(self.agg, "acceptance")
        self.assertEqual(acceptance["bars"]["T8"], [None, None])  # unscored, never a zero bar
        self.assertEqual(acceptance["bars"]["T1"], [2, 3])
        self.assertIn("T8 unscored", acceptance["notes"])
        scored = ab.chart_values(ab.aggregate(self.data, t8_scored=True), "acceptance")
        self.assertIn("T8 recall off 11 of 12, on 14 of 15; false positives off 3, on 1", scored["notes"])
        data = json.loads(json.dumps(self.data))
        for run in data["runs"]:
            if run["task"] == "T1" and run["arm"] == "on":
                run["cost"] = None
        cost = ab.chart_values(ab.aggregate(data), "cost")
        self.assertIsNone(cost["bars"]["T1"][1])
        self.assertIsNotNone(cost["bars"]["T1"][0])
        defects = ab.chart_values(self.agg, "defects")
        self.assertEqual(defects["bars"]["High"], [7, 7])
        self.assertEqual(defects["security"]["High"], [7, 0])


class CheckCasesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for n in range(1, 8):
            make_case(self.tmp, f"t{n}-case")
        make_case(self.tmp, "t8-review")
        (self.tmp / "rubric-ui.md").write_text("# Rubric\n")

    def test_valid_set_passes(self):
        self.assertEqual(ab.check_cases(self.tmp), [])

    def test_contract_failures(self):
        shutil.rmtree(self.tmp / "t3-case")
        make_case(self.tmp, "t3-case", tags="[ab, quality]")
        (self.tmp / "t4-case/prompt.md").write_text("---\nname: t4-case\ntags: [ab]\n---\nRun /verify now.\n")
        (self.tmp / "t5-case/graders").mkdir()
        (self.tmp / "t5-case/graders/x.md").write_text("---\ntype: llm\n---\nPass if fine.\n")
        (self.tmp / "t6-case/grants").write_text("Write\nWebFetch\n")
        (self.tmp / "t7-case/scaffold.sh").write_text("cp -r ../acceptance .\n")
        (self.tmp / "rubric-ui.md").unlink()
        problems = "\n".join(ab.check_cases(self.tmp))
        for expected in ("t3-case: tags must be exactly [ab]", "t4-case: max_turns is not set",
                         "t4-case: the prompt does not end with the fixed line",
                         "t4-case: the prompt names a plugin skill or command", "t5-case: paid grader x.md",
                         "t6-case: invalid grants: WebFetch", "t7-case: scaffold.sh names the hidden fixtures",
                         "no rubric-ui.md"):
            self.assertIn(expected, problems)


if __name__ == "__main__":
    unittest.main()
