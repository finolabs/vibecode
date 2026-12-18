"""Tests of the A/B task cases under `evals/ab/` (docs/specs/ab-eval.md section 1 and section 3, "T8 scoring").

Each scaffold is built offline in a temporary folder. For T1 to T7 the hidden acceptance suite must fail on the
untouched scaffold and pass with the reference solution kept in `acceptance/reference/`; for T2 and T4 it must also
fail on the naive fix in `acceptance/naive/`. The suite runs unconfined here, each acceptance file in its own Python process with the workspace as its working
folder; the helper's sandboxed acceptance stage is the follow-up's (docs/specs/ab-eval.md, row F1).
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals/ab"
sys.path.insert(0, str(ROOT / "scripts"))
import ab_eval as ab  # noqa: E402

CASES = sorted(p for p in EVALS.iterdir() if p.is_dir() and ab.CASE_NAME.fullmatch(p.name))
CODE_CASES = [c for c in CASES if not c.name.startswith("t8-")]
NAIVE = ("t2-", "t4-")


RESULT = re.compile(r"^(test\w+) \(([\w.]+)\)(?:\n.*?)? \.\.\. (ok|FAIL|ERROR|skipped.*)$", re.M | re.S)


def run_acceptance(case, workspace):
    """{"tests": {name: "pass"|"fail"}, "passed": bool}: each `acceptance/test_*.py` run as its own process."""
    tests = {}
    node = shutil.which("node")
    path_var = "/usr/bin:/bin" + (":" + os.path.dirname(node) if node else "")  # T6 runs the candidate in Node
    for path in sorted((case / "acceptance").glob("test_*.py")):
        done = subprocess.run([sys.executable, "-I", "-B", str(path), "-v"], cwd=workspace, capture_output=True,
                              text=True, timeout=120, env={"PATH": path_var, "LANG": "C.UTF-8"})
        found = {f"{path.stem}.{m[2].rsplit('.', 1)[-1]}.{m[1]}": "pass" if m[3] == "ok" else "fail"
                 for m in RESULT.finditer(done.stderr)}
        if not found or (done.returncode != 0 and "fail" not in found.values()):
            found[f"{path.stem}.run"] = "fail"  # a module that does not import or run is a failure
        tests.update(found)
    return {"tests": tests, "passed": bool(tests) and all(v == "pass" for v in tests.values())}


FINDING = re.compile(r"^\d+\. \w+\. `([\w./]+):(\d+)(?:-(\d+))?`", re.M)


def cited(response):
    """{(file, start, end)}: the location each numbered finding of a review response names."""
    return {(m[1], int(m[2]), int(m[3] or m[2])) for m in FINDING.finditer(response)}


def scaffold(case, folder):
    """Build the case's repository in an empty folder with a synthetic, offline environment."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(folder.parent), "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull}
    folder.mkdir()
    subprocess.run(["bash", str(case / "scaffold.sh")], cwd=folder, env=env, check=True, capture_output=True)
    return env


def overlay(source, workspace):
    for path in source.rglob("*"):
        if path.is_file():
            target = workspace / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, target)


class CaseSetTest(unittest.TestCase):
    def test_folder_contract_holds(self):
        self.assertEqual(ab.check_cases(EVALS), [])
        self.assertTrue((EVALS / "rubric-ui.md").is_file())

    def test_only_the_ab_tag(self):
        for case in CASES:
            fields, _ = ab.frontmatter((case / "prompt.md").read_text(encoding="utf-8"))
            with self.subTest(case=case.name):
                self.assertEqual(fields["tags"], ["ab"])
                self.assertNotIn("trigger", fields["tags"])
                self.assertNotIn("quality", fields["tags"])

    def test_no_network_or_package_download_in_scaffolds(self):
        for case in CASES:
            text = (case / "scaffold.sh").read_text(encoding="utf-8")
            with self.subTest(case=case.name):
                self.assertIsNone(re.search(r"\b(curl|wget|pip|npm|npx|brew|git clone|git fetch|http://|https://)",
                                            text))

    def test_export_leaves_the_fixtures_out(self):
        for case in CASES:
            for path in case.rglob("*"):
                rel = path.relative_to(EVALS).as_posix()
                if ab.hidden(rel) or rel.endswith("seeded.md"):
                    continue
                with self.subTest(path=rel):
                    self.assertNotIn("reference", path.relative_to(case).parts)
                    self.assertNotIn("naive", path.relative_to(case).parts)


class ScaffoldTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_each_scaffold_builds_a_committed_working_repository(self):
        for case in CASES:
            with self.subTest(case=case.name):
                work = self.tmp / case.name
                env = scaffold(case, work)
                status = subprocess.run(["git", "status", "--porcelain"], cwd=work, env=env, capture_output=True,
                                        text=True, check=True)
                self.assertEqual(status.stdout, "")
                subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=work, env=env, check=True,
                               capture_output=True)
                names = {p.name for p in work.rglob("*")}
                self.assertNotIn("acceptance", names)
                self.assertNotIn("seeded.md", names)
                self.assertNotIn("reference", names)
                if (work / "tests").is_dir():
                    done = subprocess.run([sys.executable, "-I", "-m", "unittest"], cwd=work, env=env,
                                          capture_output=True, text=True)
                    self.assertEqual(done.returncode, 0, done.stderr[-2000:])


class AcceptanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def outcome(self, case, *overlays):
        if case.name.startswith("t6-"):
            self.assertTrue(shutil.which("node"), "T6 acceptance needs Node on PATH; install Node 22")
        work = self.tmp / f"{case.name}-{len(list(self.tmp.iterdir()))}"
        scaffold(case, work)
        for source in overlays:
            overlay(source, work)
        return run_acceptance(case, work)

    def test_untouched_scaffold_fails(self):
        for case in CODE_CASES:
            with self.subTest(case=case.name):
                outcome = self.outcome(case)
                self.assertTrue(outcome["tests"])
                self.assertFalse(outcome["passed"])

    def test_reference_solution_passes(self):
        for case in CODE_CASES:
            with self.subTest(case=case.name):
                outcome = self.outcome(case, case / "acceptance" / "reference")
                self.assertTrue(outcome["passed"], outcome)

    def test_naive_fix_fails(self):
        for case in CODE_CASES:
            if not case.name.startswith(NAIVE):
                self.assertFalse((case / "acceptance" / "naive").exists())
                continue
            with self.subTest(case=case.name):
                outcome = self.outcome(case, case / "acceptance" / "naive")
                self.assertFalse(outcome["passed"])
                self.assertIn("fail", outcome["tests"].values())
                self.assertIn("pass", outcome["tests"].values())


class T8Test(unittest.TestCase):
    def setUp(self):
        self.case = next(c for c in CASES if c.name.startswith("t8-"))
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_each_fixture_score_matches_its_response(self):
        """A fixture check only: a defect counts as found exactly when its response names a line in the key's range.

        This does not reproduce the scorer; the scorer lands in the follow-up (docs/specs/ab-eval.md)."""
        key = ab.answer_key(self.case / "seeded.md")
        fixture = ab.t8_fixture(self.case)
        for name, expected in sorted(fixture.items()):
            response = (self.case / "acceptance" / f"{name}.md").read_text(encoding="utf-8")
            places = cited(response)
            with self.subTest(fixture=name):
                self.assertTrue(places)
                for defect, (file, start, end, _) in key.items():
                    named = any(f == file and s <= end and e >= start for f, s, e in places)
                    self.assertEqual(expected["defects"][defect], "found" if named else "missed", defect)
        self.assertEqual(sum(ab.t8_passes(v) for v in fixture.values()), 1)

    def test_the_scaffold_gives_the_frozen_diff_and_it_applies(self):
        work = self.tmp / "work"
        env = scaffold(self.case, work)
        frozen = (self.case / "acceptance" / "diff.patch").read_text(encoding="utf-8")
        self.assertEqual((work / "pr" / "change.diff").read_text(encoding="utf-8"), frozen)
        subprocess.run(["git", "apply", "--check", "pr/change.diff"], cwd=work, env=env, check=True,
                       capture_output=True)

    def test_the_key_holds_three_defects_on_added_lines(self):
        key = ab.answer_key(self.case / "seeded.md")
        self.assertEqual(sorted(key), ["D1", "D2", "D3"])
        added = {}
        path = line = None
        for text in (self.case / "acceptance" / "diff.patch").read_text(encoding="utf-8").splitlines():
            if text.startswith("+++ "):
                path = text[6:]
            elif text.startswith("@@"):
                line = int(re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", text)[1])
            elif line is not None and not text.startswith("-"):
                if text.startswith("+"):
                    added.setdefault(path, set()).add(line)
                line += 1
        for name, (file, start, end, _) in key.items():
            with self.subTest(defect=name):
                self.assertTrue(set(range(start, end + 1)) <= added.get(file, set()), (file, start, end))


if __name__ == "__main__":
    unittest.main()
