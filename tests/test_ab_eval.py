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

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/ab_eval"
sys.path.insert(0, str(ROOT / "scripts"))
import ab_eval as ab  # noqa: E402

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
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.results = self.tmp / "results"
        self.results.mkdir(mode=0o700)
        self.evals = self.tmp / "evals"
        for n in range(1, 9):
            make_case(self.evals, f"t{n}-case")


class ResultsFolderTest(Base):
    def test_unset_destinations_refused(self):
        with self.assertRaises(ab.Refused):
            ab.results_folder("")

    def test_destinations_inside_a_work_tree_refused(self):
        inside = self.tmp / "repo" / "evals" / "ab" / "results"
        inside.mkdir(parents=True, mode=0o700)
        (self.tmp / "repo" / ".git").mkdir()
        with self.assertRaisesRegex(ab.Refused, "git work tree"):
            ab.results_folder(str(inside))

    def test_open_folder_refused(self):
        os.chmod(self.results, 0o755)
        with self.assertRaises(ab.Refused):
            ab.results_folder(str(self.results))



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
        # no command here writes the record; a passing one bound to the scorer inputs is written by hand
        (results / "t8/status.json").write_text(json.dumps({"scored": True, "reasons": [],
                                                           "fixture_scores_sha256": ab.scorer_digest(results)}))
        scored, row, t8 = t8_acceptance()
        self.assertTrue(scored)
        # derived from each score, not from the run's own acceptance flag; an invalid score is unscored
        self.assertEqual(row["off"], {"eligible": 4, "unscored": 1, "count": 2})
        self.assertEqual(row["on"], {"eligible": 5, "unscored": 0, "count": 4})
        self.assertEqual([(r["arm"], r["recall"], r["false_positives"]) for r in t8 if r["arm"] == "off"],
                         [("off", 3, 0), ("off", 2, 0), ("off", 3, 1), ("off", 3, 2)])
        (results / "t8/fixture-scores.json").write_text(json.dumps(dict(scores, passes=scores["misses"])))
        self.assertFalse(t8_acceptance()[0])  # the status no longer matches the scorer inputs

    def test_rule_and_key(self):
        found = {"D1": "found", "D2": "found", "D3": "found"}
        self.assertTrue(ab.t8_passes({"defects": found, "false_positives": 1}))
        self.assertFalse(ab.t8_passes({"defects": found, "false_positives": 2}))
        self.assertFalse(ab.t8_passes({"defects": dict(found, D3="missed"), "false_positives": 0}))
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

    def test_a_malformed_defect_list_unscores_its_observation(self):
        data = json.loads(json.dumps(self.data))
        run = next(r for r in data["runs"] if r["task"] == "T1" and r["arm"] == "off" and r.get("defects"))
        run["defects"].append({"severity": "Severe", "security": False})
        defects = ab.aggregate(data)["metrics"]["defects"]
        self.assertEqual(defects["unscored"]["off"], self.agg["metrics"]["defects"]["unscored"]["off"] + 1)
        self.assertLess(defects["by_arm"]["off"]["High"]["count"], 7)  # its valid entries are not counted either

    def test_low_canary_recall_unscores_the_defect_metric(self):
        defects = ab.aggregate(dict(self.data, canary_recall=1))["metrics"]["defects"]
        self.assertFalse(defects["reliable"])
        self.assertEqual(defects["eligible"]["all"], {"off": 0, "on": 0})
        self.assertEqual(defects["claim_tasks"], [])

    def test_captions_wrap_and_never_cut(self):
        drawn = []
        agg = dict(self.agg, model="m" * 150)
        with mock.patch.object(ab.Canvas, "text", lambda canvas, x, y, value, *rest: drawn.append(value)):
            ab.render(agg, "acceptance", "light")
        self.assertTrue(all(len(line) <= ab.TEXT_WIDTH for line in drawn))
        self.assertIn("m" * 150, "".join(drawn))
        with self.assertRaises(ab.Refused):
            ab.render(dict(self.agg, model="m" * 1000), "acceptance", "light")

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
