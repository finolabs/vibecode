"""docs/specs/ledger-evidence.md: why a run failed or was accepted without a receipt, the model that ran, old runs."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/delegate/scripts"
LEDGER = SCRIPTS / "ledger.py"
START = ["start", "--project", "demo", "--task", "add parser", "--kind", "implement", "--grade", "medium",
         "--level", "2", "--budget", "40"]
UNVERIFIED = ("nothing-to-test", "checks-elsewhere", "cannot-run-here", "receipt-refused")
CAUSES = ("login", "sandbox", "permission", "launch", "brief", "wrong-result", "tests-failed", "out-of-scope",
          "environment", "other")
FAILED = ("blocked", "error", "rejected", "needs-permission")
ACCEPT = ("--outcome", "accepted", "--accept-unverified", "--reason", "Synthetic fixture", "--unverified-cause",
          "nothing-to-test")
OLD_TAG = "v0.4.3"


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = account(self, self.base / "home")
        self.path = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.path.parent.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "FNL_WORKTREE_CLEAN": "manual", "PATH": os.defpath}
        self.now = datetime.now(timezone.utc)

    def run_ledger(self, *args, check=True, script=LEDGER):
        done = subprocess.run([sys.executable, "-I", str(script), *args], capture_output=True, text=True,
                              env=self.env, cwd=self.base)
        if check:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def start(self, agent="codex", model="m1"):
        return self.run_ledger(*START, "--agent", agent, "--model", model).stdout.strip()

    def records(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def write(self, rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        self.path.chmod(0o600)

    def run_rows(self, ident, *, begun=None, minutes=20, ended=True, outcome="accepted", exit=0, **fields):
        """The start, `ended` and `finish` lines of one synthetic run; `finish` takes the fields named finish_*."""
        begun = begun or self.now - timedelta(days=2)
        finish = {key[7:]: fields.pop(key) for key in list(fields) if key.startswith("finish_")}
        rows = [{"event": "start", "id": ident, "ts": stamp(begun), "project": "demo", "task": "synthetic",
                 "kind": "implement", "grade": "medium", "level": 2, "agent": "codex", "model": "m1",
                 "reason": "routing", "budget_min": 40, **fields}]
        if ended:
            rows.append({"event": "ended", "id": ident, "ts": stamp(begun + timedelta(minutes=minutes)), "exit": exit})
        if outcome:
            rows.append({"event": "finish", "id": ident, "ts": stamp(begun + timedelta(minutes=minutes + 5)),
                         "outcome": outcome, "rework_rounds": 0, "tests": "passed", "note": "", **finish})
        return rows


class CauseTest(Fixture):
    def refused(self, words, *args):
        before = self.path.read_bytes()
        done = self.run_ledger("finish", *args, check=False)
        self.assertNotEqual(done.returncode, 0)
        for word in words:
            self.assertIn(word, done.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        return done.stderr

    def test_an_acceptance_without_a_receipt_needs_a_listed_word(self):
        ident = self.start()
        base = (ident, "--outcome", "accepted", "--accept-unverified", "--reason", "Synthetic fixture")
        self.refused(UNVERIFIED, *base)
        self.refused(UNVERIFIED, *base, "--unverified-cause", "forgot")
        self.refused(("--accept-unverified",), ident, "--outcome", "rejected", "--cause", "brief",
                     "--unverified-cause", "nothing-to-test")
        for word in UNVERIFIED:
            with self.subTest(word=word):
                self.run_ledger("finish", ident, *base[1:], "--unverified-cause", word)
                self.assertEqual(self.records()[-1]["unverified_cause"], word)
                self.assertNotIn("Synthetic fixture", self.path.read_text())
                ident = self.start()

    def test_a_failed_run_needs_a_listed_cause(self):
        ident = self.start()
        for outcome in FAILED:
            with self.subTest(outcome=outcome):
                self.refused(CAUSES, ident, "--outcome", outcome)
                self.refused(CAUSES, ident, "--outcome", outcome, "--cause", "bad luck")
        for outcome in ("quota", "timeout", "stalled", "cancelled", "deferred"):
            with self.subTest(outcome=outcome):
                self.refused(("--cause",), ident, "--outcome", outcome, "--cause", "other")
        for index, word in enumerate(CAUSES):
            with self.subTest(word=word):
                self.run_ledger("finish", ident, "--outcome", FAILED[index % 4], "--cause", word)
                self.assertEqual(self.records()[-1]["cause"], word)
                ident = self.start()
        self.run_ledger("finish", ident, "--outcome", "timeout")
        self.assertNotIn("cause", self.records()[-1])

    def test_blocked_by_fills_the_cause_and_only_its_two_words_reach_routing(self):
        for args, cause, routed in ((("--blocked-by", "login"), "login", "login"),
                                    (("--cause", "sandbox"), "sandbox", "sandbox"),
                                    (("--blocked-by", "login", "--cause", "login"), "login", "login"),
                                    (("--cause", "environment"), "environment", None)):
            with self.subTest(args=args):
                self.run_ledger("finish", self.start(), "--outcome", "blocked", *args)
                self.assertEqual((self.records()[-1]["cause"], self.records()[-1].get("blocked_by")), (cause, routed))
        self.run_ledger("finish", self.start(), "--outcome", "error", "--cause", "login")
        self.assertNotIn("blocked_by", self.records()[-1])
        self.refused(("--blocked-by",), self.start(), "--outcome", "blocked", "--blocked-by", "login", "--cause", "sandbox")

    def test_the_wrappers_word_is_used_unless_the_coordinator_gives_another(self):
        for args, cause in (((), "sandbox"), (("--cause", "environment"), "environment")):
            with self.subTest(args=args):
                ident = self.start()
                with self.path.open("a") as stream:
                    stream.write(json.dumps({"event": "ended", "id": ident, "ts": stamp(self.now), "exit": 125,
                                             "cause": "sandbox"}) + "\n")
                self.run_ledger("finish", ident, "--outcome", "blocked", *args)
                self.assertEqual(self.records()[-1]["cause"], cause)
        ident = self.start()
        with self.path.open("a") as stream:
            stream.write(json.dumps({"event": "ended", "id": ident, "ts": stamp(self.now), "exit": 125,
                                     "cause": "free text"}) + "\n")
        self.refused(CAUSES, ident, "--outcome", "blocked")

    def test_summary_names_each_projects_share_and_its_most_common_cause(self):
        rows = []
        for index, fields in enumerate((dict(finish_accept_unverified=True, finish_unverified_cause="checks-elsewhere"),
                                        dict(finish_accept_unverified=True, finish_unverified_cause="checks-elsewhere"),
                                        dict(finish_accept_unverified=True), dict(finish_accept_unverified=False),
                                        dict(project="other", finish_accept_unverified=True),
                                        dict(project="clean", finish_accept_unverified=False),
                                        dict(kind="review", finish_accept_unverified=True))):
            rows += self.run_rows(f"d{index}", **fields)
        self.write(rows)
        text = self.run_ledger("summary").stdout
        self.assertIn("accepted without a receipt in demo: 3 of 4 implementations (75%), most often checks-elsewhere\n", text)
        self.assertIn("accepted without a receipt in other: 1 of 1 implementations (100%), most often unknown\n", text)
        self.assertNotIn("in clean", text)
        self.assertNotIn("in other", self.run_ledger("summary", "--project", "demo").stdout)


class OlderReaderTest(Fixture):
    """Criterion 2: the readers of 0.4.3 give the same answers with and without the new fields."""

    PROBE = """
import datetime, json, sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import data_root, decision_matrix as dm, handover_survey, ledger, parallel_slots, review_route
raw = data_root.read_data("ledger.jsonl", 1 << 24)
now = datetime.datetime.fromisoformat(sys.argv[2])
latest = {}
ended = {}
starts, finishes = ledger.load(ended)
unreadable = ledger.reader_load()[2]
records = review_route.ledger_records()
print(repr((sorted(starts), {k: v["outcome"] for k, v in finishes.items()}, {k: v["exit"] for k, v in ended.items()},
            unreadable, len(records), sorted(dm.quota_outcomes(raw, now, latest).items()), sorted(latest.items()),
            sorted(dm.with_recorded_quota([])), parallel_slots.open_counts(raw, now), handover_survey.ledger_snapshot())))
"""

    def old_scripts(self):
        env = {"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "HOME": str(self.home)}
        git = lambda *args: subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, env=env)
        prefix = "skills/delegate/scripts/"
        listed = git("ls-tree", "--name-only", OLD_TAG, prefix)
        if listed.returncode or not listed.stdout:
            self.skipTest(f"tag {OLD_TAG} is not in this clone; fetch tags to run the older readers")
        folder = self.base / "old-scripts"
        folder.mkdir()
        for name in listed.stdout.decode().splitlines():
            if name.endswith((".py", ".json")):
                shown = git("show", f"{OLD_TAG}:{name}")
                self.assertEqual(shown.returncode, 0, name)
                (folder / Path(name).name).write_bytes(shown.stdout)
        return folder

    def test_the_0_4_3_readers_ignore_the_new_fields(self):
        old = self.old_scripts()
        recent = self.now - timedelta(minutes=30)
        rows = [*self.run_rows("d20261201-100000-0001", finish_accept_unverified=True,
                               finish_unverified_cause="checks-elsewhere"),
                *self.run_rows("d20261201-100000-0002", outcome="rejected", finish_cause="tests-failed"),
                *self.run_rows("d20261201-100000-0003", agent="claude", begun=recent, minutes=1, exit=125,
                               outcome="blocked", finish_blocked_by="login", finish_cause="login"),
                *self.run_rows("d20261201-100000-0004", begun=recent, minutes=1, outcome="blocked",
                               finish_cause="environment"),
                *self.run_rows("d20261201-100000-0005", begun=recent, minutes=1, exit=125, outcome=None)]
        for row in rows:
            if row["event"] == "ended" and row["exit"] == 125:
                row["cause"] = "login"
        plain = [{key: value for key, value in row.items() if key not in ("cause", "unverified_cause")} for row in rows]
        self.assertNotEqual(rows, plain)
        probe = self.base / "probe.py"
        probe.write_text(self.PROBE)
        answers = []
        for content in (rows, plain):
            self.write(content)
            answers.append([self.run_ledger(str(old), self.now.isoformat(), script=probe),
                            *(self.run_ledger(*args, script=old / "ledger.py")
                              for args in (("summary", "--json"), ("summary",), ("open",)))])
        for with_fields, without in zip(*answers):
            self.assertEqual((with_fields.stdout, with_fields.stderr), (without.stdout, without.stderr))
        self.assertIn("'login'", answers[0][0].stdout)
        self.assertNotIn("malformed", answers[0][1].stderr)


class ModelFromLogTest(Fixture):
    OPUS, HAIKU = "claude-opus-5-5", "claude-haiku-5-5"

    def claude_log(self, *models, **fields):
        return json.dumps({"type": "result", "result": "text that names claude-sonnet-5-5",
                           **({"modelUsage": {key: {"outputTokens": 1, "canonicalModel": name}
                                              for key, name in models}} if models else {}), **fields})

    def finish(self, text, *args, agent="claude", model="claude-sonnet-5-5", check=True):
        ident = self.start(agent, model)
        logs = self.base / ".finolabs/logs"
        logs.mkdir(parents=True, mode=0o700, exist_ok=True)
        log = logs / (ident + ".json")
        log.write_text(text)
        log.chmod(0o600)
        done = self.run_ledger("finish", ident, "--outcome", "rejected", "--cause", "brief", "--log-path", str(log),
                               *args, check=check)
        return done, self.records()[-1]

    def test_a_claude_log_with_one_model_gives_the_observed_model(self):
        for models in (((self.OPUS, self.OPUS),), ((self.OPUS + "[1m]", self.OPUS),),
                       ((self.OPUS, self.OPUS), (self.OPUS + "[1m]", self.OPUS))):
            with self.subTest(models=models):
                _, record = self.finish(self.claude_log(*models))
                self.assertEqual((record["actual_model"], record["evidence_model"], record["evidence_family"]),
                                 (self.OPUS, self.OPUS, "claude"))

    def test_no_model_two_models_or_another_form_stay_unknown(self):
        one = ((self.OPUS, self.OPUS),)
        for text in (self.claude_log(), self.claude_log(*one, (self.HAIKU, self.HAIKU)), self.claude_log(modelUsage={}),
                     self.claude_log(modelUsage=[self.OPUS]), self.claude_log(modelUsage={self.OPUS: 1}),
                     self.claude_log(modelUsage={self.OPUS + "[1m]": {}}), self.claude_log(modelUsage={"a b": {}}),
                     "model: " + self.OPUS + "\n", self.claude_log(*one) + "\n" + self.claude_log(*one),
                     json.dumps([{"modelUsage": {self.OPUS: {}}}]),
                     '{"modelUsage": {}, "modelUsage": {"%s": {}}}' % self.OPUS):
            with self.subTest(text=text[:60]):
                _, record = self.finish(text)
                self.assertNotIn("actual_model", record)
                self.assertEqual(record["evidence_model"], "unknown")

    def test_codex_and_antigravity_logs_stay_unknown(self):
        codex = ('{"type":"thread.started","thread_id":"00000000-0000-4000-8000-000000000001"}\n'
                 '{"type":"turn.completed","usage":{"output_tokens":3}}\n')
        agy = json.dumps({"status": "SUCCESS", "response": "text", "usage": {"output_tokens": 3}})
        for agent, texts in (("codex", (codex, self.claude_log((self.OPUS, self.OPUS)))),
                             ("antigravity", (agy, self.claude_log((self.OPUS, self.OPUS))))):
            for text in texts:
                with self.subTest(agent=agent, text=text[:40]):
                    _, record = self.finish(text, agent=agent, model="m1")
                    self.assertNotIn("actual_model", record)
                    self.assertEqual(record["evidence_model"], "unknown")

    def test_a_given_model_that_differs_from_the_log_is_refused(self):
        one, two = ((self.OPUS, self.OPUS),), ((self.OPUS, self.OPUS), (self.HAIKU, self.HAIKU))
        for models in (one, two):
            with self.subTest(models=len(models)):
                done, last = self.finish(self.claude_log(*models), "--actual-model", "claude-sonnet-5-5", check=False)
                self.assertEqual(done.returncode, 1)
                self.assertIn("--actual-model differs from the model the log reports", done.stderr)
                self.assertEqual(last["event"], "start")
                _, record = self.finish(self.claude_log(*models), "--actual-model", self.OPUS)
                self.assertEqual(record["actual_model"], self.OPUS)
        _, record = self.finish(self.claude_log(), "--actual-model", self.OPUS)
        self.assertEqual(record["actual_model"], self.OPUS)


class UsualTimeTest(Fixture):
    def history(self, count, minutes=lambda index: index + 1, **fields):
        return [row for index in range(count) for row in self.run_rows(f"h{index}", minutes=minutes(index), **fields)]

    def line(self, budget="40"):
        done = self.run_ledger(*START[:-1], budget, "--agent", "codex", "--model", "m1")
        self.assertRegex(done.stdout, r"\Ad[0-9]{8}-[0-9]{6}-[0-9a-f]{4}\n\Z")
        return next((line for line in done.stderr.splitlines() if line.startswith("usual time")), None)

    def test_the_line_needs_twenty_accepted_measured_recent_runs_of_the_same_kind_and_level(self):
        self.write(self.history(19))
        self.assertIsNone(self.line())
        for fields in (dict(outcome="rejected"), dict(ended=False), dict(level=3), dict(kind="advise"),
                       dict(begun=self.now - timedelta(days=31))):
            with self.subTest(fields=fields):
                self.write(self.history(19) + self.run_rows("extra", **fields))
                self.assertIsNone(self.line())
        self.write(self.history(20))
        self.assertEqual(self.line("20"), "usual time for implement level 2: median 10 min, 90% within 18 min "
                                          "(20 accepted runs, 30 days)")

    def test_the_line_says_when_the_budget_is_far_from_the_usual_time_and_keeps_it(self):
        self.write(self.history(21, minutes=lambda index: 10 + index))  # median 20, 90th percentile 28
        for budget, tail in (("19", "; the budget is below the median"), ("20", ")"), ("56", ")"),
                             ("57", "; the budget is more than twice the 90% time")):
            with self.subTest(budget=budget):
                self.assertTrue(self.line(budget).endswith(tail))
                self.assertEqual(self.records()[-1]["budget_min"], int(budget))

    def test_the_reading_is_fast_on_a_long_ledger(self):
        spec = importlib.util.spec_from_file_location("evidence_ledger", LEDGER)
        ledger = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
            spec.loader.exec_module(ledger)
        self.write(self.history(7000, minutes=lambda index: index % 60 + 1))
        self.assertEqual(len(self.path.read_text().splitlines()), 21000)
        ended = {}
        starts, finishes = ledger.load(ended)
        begun = time.process_time()
        self.assertIsNotNone(ledger.usual_time(starts, finishes, ended, "implement", 2, 40))
        self.assertLess(time.process_time() - begun, 0.3)


if __name__ == "__main__":
    unittest.main()
