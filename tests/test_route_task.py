"""Tests for scripts/route_task.py and its copy in delegate."""

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/route_task.py"
COPY = ROOT / "skills/delegate/scripts/route_task.py"

# Budget and run form written out from `delegate` "Decision matrix" and "Budget and liveness", independently of the
# script's tables. Tier and effort are the resolved line's, passed in (docs/specs/decision-matrix.md part G2).
RUN_FORM = {"easy": "budget-min=20 runs-as=headless", "medium": "budget-min=30-45 runs-as=headless",
            "hard": "budget-min=60-90 runs-as=headless", "very-hard": "budget-min=90-per-sub-run runs-as=session",
            "ultra-hard": "budget-min=90-per-sub-run runs-as=session"}
BUDGET = {"review": "30", "advise": "15-30", "committee": "30-45"}
GRADES = tuple(RUN_FORM)
EXPECTED = {}
for _grade, _form in RUN_FORM.items():
    EXPECTED[("implement", _grade)] = _form
    for _kind, _budget in BUDGET.items():
        EXPECTED[(_kind, _grade)] = f"budget-min={_budget} runs-as=fresh-context agent-rule=not-the-implementer"


def run(*args, script=SCRIPT):
    return subprocess.run([sys.executable, "-I", str(script), *args], capture_output=True, text=True, timeout=30)


class RouteTaskTest(unittest.TestCase):
    def test_every_kind_and_grade_prints_its_budget_and_run_form(self):
        self.assertEqual(len(EXPECTED), 20)
        for (kind, grade), fields in EXPECTED.items():
            with self.subTest(kind=kind, grade=grade):
                result = run("--kind", kind, "--grade", grade, "--tier", "strong", "--effort", "medium")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f"route kind={kind} grade={grade} tier=strong effort=medium {fields}"
                                                " model=coordinator\n")

    def test_tier_and_effort_are_the_resolved_lines(self):
        for tier, effort, reason in (("fast", "medium", False), ("frontier", "medium", True), ("strong", "high", True),
                                     ("strong", "low", True)):
            with self.subTest(tier=tier, effort=effort):
                out = run("--kind", "implement", "--grade", "easy", "--tier", tier, "--effort", effort).stdout
                self.assertIn(f" tier={tier} effort={effort} ", out)
                self.assertEqual(" reason=required " in out, reason)
                self.assertNotIn("agents=", out)
                self.assertNotIn("retry-effort", out)

    def test_a_resolved_candidate_supplies_tier_and_effort_to_the_budget_command(self):
        from tests.decision_matrix_fixture import dm, machine, reach

        text = machine() + reach()
        source = dm.source_state(text, None)
        resolved = dm.resolve_lines(dm.Context(text, None, source.state), source, "implement.fix", 3)
        line = next(line for line in resolved if " effort=" in line)
        install, model, effort, *_ = line.split()
        tier = dm.tier_of(dm.family_of(install), model)
        out = run("--kind", "implement", "--grade", "hard", "--tier", tier,
                  "--effort", effort.removeprefix("effort="))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout, f"route kind=implement grade=hard tier={tier} {effort} budget-min=60-90 "
                                     "runs-as=headless model=coordinator\n")

    def test_invalid_arguments_exit_2(self):
        good = ["--tier", "strong", "--effort", "medium"]
        for args in ([], ["--kind", "implement"], ["--grade", "easy"], ["--kind", "implement", "--grade", "easy"],
                     ["--kind", "build", "--grade", "easy", *good], ["--kind", "implement", "--grade", "trivial", *good],
                     ["--kin", "implement", "--grade", "easy", *good],
                     ["--kind", "implement", "--grade", "easy", "--tier", "top", "--effort", "medium"],
                     ["--kind", "implement", "--grade", "easy", "--tier", "strong", "--effort", "ultra"]):
            with self.subTest(args=args):
                result = run(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_the_copy_in_fnl_delegate_is_identical(self):
        self.assertEqual(SCRIPT.read_bytes(), COPY.read_bytes())
        args = ("--kind", "review", "--grade", "hard", "--tier", "frontier", "--effort", "medium")
        self.assertEqual(run(*args, script=COPY).stdout, run(*args).stdout)

    def test_it_imports_nothing_that_runs_a_model_a_process_or_the_network(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertLessEqual(imported, {"argparse", "sys"})
        self.assertFalse(any(isinstance(node, ast.Name) and node.id == "open" for node in ast.walk(tree)))


if __name__ == "__main__":
    unittest.main()
